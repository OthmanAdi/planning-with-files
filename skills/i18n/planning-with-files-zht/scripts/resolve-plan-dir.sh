#!/bin/sh
# planning-with-files: resolve active plan directory.
#
# Resolution order:
#   1. $PLAN_ID env var → ./.planning/$PLAN_ID/ if exists
#   2. ./.planning/.active_plan content → matching dir if exists
#   3. Newest ./.planning/<dir>/ by mtime
#   4. Otherwise empty stdout (caller falls back to legacy ./task_plan.md)
#
# Always exits 0. Never errors out the agent loop.
#
# Usage:
#   PLAN_DIR="$(sh scripts/resolve-plan-dir.sh)"
#   PLAN_FILE="${PLAN_DIR:+$PLAN_DIR/}task_plan.md"

set -u

# Optional probe distinguishes ambiguity from the empty legacy-root result.
# Both modes keep stdout data-only and always exit zero.
CHECK_AMBIGUITY=0
if [ "${1:-}" = "--check-ambiguity" ]; then
    CHECK_AMBIGUITY=1
    shift
fi
# Checkers need to distinguish a validated project pin with a legacy
# plan from a rejected pin. Preserve the empty legacy result by default.
INCLUDE_PINNED_ROOT=0
if [ "${1:-}" = "--include-pinned-root" ]; then
    INCLUDE_PINNED_ROOT=1
    shift
fi
# Writers need an affirmative result even for a legacy root. A broken
# pointer or a failed named selection must never select a different plan.
WRITER=""
case "${1:-}" in
    --writer=ledger-append|--writer=phase-status)
        WRITER="${1#--writer=}"
        [ "${PLANNING_DISABLED:-}" != 1 ] || exit 0
        shift
        [ "$#" -eq 0 ] || exit 0
        ;;
    --writer=*) exit 0 ;;
esac
PLAN_ROOT="${1:-${PWD}/.planning}"

# --- PWF_PLAN_ROOT: absolute plan-root binding (issue #212). ---
# A thread whose cwd is a shared PARENT of the real project (e.g. /workspace
# holding /workspace/project with its own .planning) resolves the parent's
# plan on every call and never sees the nested one. PWF_PLAN_ROOT names the
# project root whose .planning must be used. It is the highest-precedence
# binding: it overrides both the ${PWD} default and the positional argument,
# because an adapter passing ".planning" is spelling out the cwd default, not
# overriding a user's deliberate pin. A pin that is not a directory fails
# CLOSED: the resolver emits nothing, so no caller can be handed the
# ambiguous cwd plan the pin was escaping (the injection routes own the
# user-facing notice; stdout here is the data channel and must stay clean).
# With the variable unset, behavior is byte-identical to the legacy shape.
PWF_ROOT_PIN=""
if [ -n "${PWF_PLAN_ROOT:-}" ]; then
    case "${PWF_PLAN_ROOT}" in
        \\\\*|//*|[A-Za-z]:[!\\/]*) _pwf_pin_absolute=0 ;;
        /*|[A-Za-z]:[\\/]*) _pwf_pin_absolute=1 ;;
        *) _pwf_pin_absolute=0 ;;
    esac
    if [ "$_pwf_pin_absolute" = "1" ] && [ -d "${PWF_PLAN_ROOT}" ]; then
        PWF_ROOT_PIN="${PWF_PLAN_ROOT}"
        PLAN_ROOT="${PWF_PLAN_ROOT}/.planning"
    else
        exit 0
    fi
fi

ACTIVE_FILE="${PLAN_ROOT}/.active_plan"
if [ -n "$WRITER" ]; then
    # The project root may itself be an alias, but never follow a link
    # inside it, even if a link redirects to another directory in this repo.
    [ ! -L "$PLAN_ROOT" ] || exit 0
    if [ -e "$PLAN_ROOT" ]; then
        [ -d "$PLAN_ROOT" ] && [ -r "$PLAN_ROOT" ] && [ -x "$PLAN_ROOT" ] || exit 0
    fi
fi

# Plan-id safe-identifier check. Rejects whitespace, path separators, leading
# dots, and empty strings; accepts the YYYY-MM-DD-<slug> shape from
# init-session.sh as well as legacy hand-created names like "alpha" or
# "feature-foo". The intent is to filter garbage content (e.g. a corrupt
# .active_plan file containing only whitespace or random text) without
# enforcing a date prefix that would break backward compatibility.
# Pure-sh case patterns; semantics match the previous
# grep -E '^[A-Za-z0-9_][A-Za-z0-9._-]*$' exactly, without a grep fork per
# candidate (the newest-mtime scan calls this once per plan dir).
slug_is_valid() {
    case "$1" in
        '') return 1 ;;
        *[!A-Za-z0-9._-]*) return 1 ;;
        [A-Za-z0-9_]*) return 0 ;;
    esac
    return 1
}

# Pure-sh backslash-to-forward-slash normalizer; result lands in $NORM_OUT.
# Windows-native coreutils builds (e.g. C:\Program Files\coreutils on PATH
# ahead of Git's usr/bin) canonicalize MSYS-style /c/... input to C:\-style
# backslash output. The containment prefix match below is written with forward
# slashes, so without this normalization every canonical pair mismatches and
# resolution silently fails. On POSIX systems paths contain no backslash and
# this is the identity. A literal backslash in a Unix filename normalizes to
# "/" and at worst fails containment — the safe direction. No subshell, no
# fork: plain parameter expansion in a loop.
norm_slashes() {
    NORM_OUT=""
    _ns_rest="$1"
    while :; do
        case "${_ns_rest}" in
            *\\*)
                NORM_OUT="${NORM_OUT}${_ns_rest%%\\*}/"
                _ns_rest="${_ns_rest#*\\}"
                ;;
            *)
                NORM_OUT="${NORM_OUT}${_ns_rest}"
                break
                ;;
        esac
    done
}

# Return true when a candidate path names the Microsoft Store WindowsApps
# directory. Store app aliases are not stable interpreter binaries and may
# present as executable while refusing script execution. Matching is
# case-insensitive and works before or after Windows slash normalization.
is_windowsapps_path() {
    norm_slashes "$1"
    case "${NORM_OUT}" in
        [Ww][Ii][Nn][Dd][Oo][Ww][Ss][Aa][Pp][Pp][Ss]|\
        [Ww][Ii][Nn][Dd][Oo][Ww][Ss][Aa][Pp][Pp][Ss]/*|\
        */[Ww][Ii][Nn][Dd][Oo][Ww][Ss][Aa][Pp][Pp][Ss]|\
        */[Ww][Ii][Nn][Dd][Oo][Ww][Ss][Aa][Pp][Pp][Ss]/*) return 0 ;;
    esac
    return 1
}

# Select only an interpreter path the caller explicitly trusted.
# PWF_TRUSTED_PYTHON is preferred; PYTHON_BIN remains a compatibility alias.
# PATH discovery is intentionally forbidden because resolver hooks can run in
# repositories that control PATH. Windows-native absolute paths are converted
# with Git Bash's fixed system cygpath, never a PATH-selected shim.
trusted_python() {
    for _tp_candidate in "${PWF_TRUSTED_PYTHON:-}" "${PYTHON_BIN:-}"; do
        [ -n "${_tp_candidate}" ] || continue
        case "${_tp_candidate}" in
            \\\\*|//*) continue ;;
            [A-Za-z]:[\\/]*)
                is_windowsapps_path "${_tp_candidate}" && continue
                _tp_cygpath="/usr/bin/cygpath.exe"
                [ -f "${_tp_cygpath}" ] && [ -x "${_tp_cygpath}" ] || continue
                _tp_candidate="$("${_tp_cygpath}" -u "${_tp_candidate}" 2>/dev/null)" \
                    || continue
                ;;
            /*) ;;
            *) continue ;;
        esac
        is_windowsapps_path "${_tp_candidate}" && continue
        [ -f "${_tp_candidate}" ] || continue
        [ -x "${_tp_candidate}" ] || continue
        printf "%s\n" "${_tp_candidate}"
        return 0
    done
    return 1
}

# Portable path canonicalizer. realpath first (Linux, modern coreutils),
# then readlink -f (older GNU), then an explicitly trusted Python interpreter.
# Prints the canonical absolute path on success; prints nothing and returns 1
# on a full miss so containment fails closed. No Python spawn on the happy
# path: realpath/readlink cover Linux, WSL, Git-Bash, and modern macOS.
canonicalize() {
    target="$1"
    if command -v realpath >/dev/null 2>&1; then
        out="$(realpath "${target}" 2>/dev/null)" && [ -n "${out}" ] && {
            printf "%s\n" "${out}"; return 0; }
    fi
    if command -v readlink >/dev/null 2>&1; then
        out="$(readlink -f "${target}" 2>/dev/null)" && [ -n "${out}" ] && {
            printf "%s\n" "${out}"; return 0; }
    fi
    _canonical_python="$(trusted_python)" || _canonical_python=""
    if [ -n "${_canonical_python}" ]; then
        out="$("${_canonical_python}" -I -c "import os,sys;print(os.path.realpath(sys.argv[1]))" "${target}" 2>/dev/null)" \
            && [ -n "${out}" ] && { printf "%s\n" "${out}"; return 0; }
    fi
    return 1
}

# Containment guard (security A1.3): a resolved plan dir must canonicalize to a
# path under the project root (the CWD the script runs from). A symlink inside
# a valid slug dir pointing at /etc or outside the workspace would otherwise let
# the hooks hash and inject an arbitrary file. On any violation we return 1 so
# the caller treats the candidate as unresolved and falls back safely.
#
# The root canonicalizes via the relative token "." rather than the $PWD
# string. On some Windows/MSYS setups (8.3 short names, the /tmp mount alias)
# realpath("$PWD") and realpath(relative-candidate) resolve through different
# code paths and land on differently-spelled-but-equal targets, so the prefix
# match below fails and resolution silently goes dark. "." resolves through
# the same physical-cwd path candidates already use (same fix inject-plan.sh
# received earlier; the resolver kept the $PWD form until now). Both sides are
# backslash-normalized before comparison for Windows-native canonicalizers.
# The root is computed once per run: the newest-mtime scan calls this guard
# per plan dir, and each canonicalize costs a process spawn on Windows.
#
# With a PWF_PLAN_ROOT pin (issue #212) containment is checked against THAT
# root instead of the cwd: candidates arrive ${PWF_PLAN_ROOT}/-prefixed, so
# both sides canonicalize through the same path spelling. Unpinned keeps the
# relative "." root — byte-identical to the legacy check.
ROOT_REAL=""
ROOT_REAL_SET=0
is_within_root() {
    candidate="$1"
    if [ "${ROOT_REAL_SET}" = "0" ]; then
        ROOT_REAL="$(canonicalize "${PWF_ROOT_PIN:-.}")" || ROOT_REAL=""
        norm_slashes "${ROOT_REAL}"
        ROOT_REAL="${NORM_OUT}"
        ROOT_REAL_SET=1
    fi
    # Canonicalize the candidate through its cwd-RELATIVE form whenever it
    # lives under ${PWD}. The candidate string is built from ${PWD} (an MSYS
    # long-form spelling), while the root canonicalizes from "." (the process
    # cwd, which a caller may have set with an 8.3 short-form string). A
    # Windows-native realpath does not unify those spellings, so canonicalizing
    # both sides from the same cwd base is the only spelling-stable comparison.
    # The emitted result keeps the original absolute candidate — only the
    # containment check uses the relative form.
    # Pinned resolution skips the rewrite: candidate and root then share the
    # ${PWF_PLAN_ROOT} spelling, so both canonicalize directly from it.
    if [ -n "${PWF_ROOT_PIN}" ]; then
        check_target="${candidate}"
    else
        case "${candidate}" in
            "${PWD}"/*) check_target=".${candidate#"${PWD}"}" ;;
            *) check_target="${candidate}" ;;
        esac
    fi
    cand_real="$(canonicalize "${check_target}")" || cand_real=""
    norm_slashes "${cand_real}"
    cand_real="${NORM_OUT}"
    if [ -z "${ROOT_REAL}" ] || [ -z "${cand_real}" ]; then
        # Slug validation blocks textual traversal, but only successful
        # canonicalization can rule out a symlink/junction escape.
        return 1
    fi
    case "${cand_real}" in
        "${ROOT_REAL}"|"${ROOT_REAL}"/*) return 0 ;;
        *) return 1 ;;
    esac
}

# Portable mtime resolver. Tries GNU stat, BSD stat, BSD/macOS date -r,
# then an explicitly trusted Python interpreter. Returns "0" on a full miss
# so newest-plan selection fails closed instead of executing from PATH.
mtime_of() {
    target="$1"
    out="$(stat -c '%Y' "${target}" 2>/dev/null)"
    if [ -n "${out}" ]; then printf "%s\n" "${out}"; return 0; fi
    out="$(stat -f '%m' "${target}" 2>/dev/null)"
    if [ -n "${out}" ]; then printf "%s\n" "${out}"; return 0; fi
    out="$(date -r "${target}" +%s 2>/dev/null)"
    if [ -n "${out}" ]; then printf "%s\n" "${out}"; return 0; fi
    _mtime_python="$(trusted_python)" || _mtime_python=""
    if [ -n "${_mtime_python}" ]; then
        out="$("${_mtime_python}" -I -c "import os,sys;print(int(os.stat(sys.argv[1]).st_mtime))" "${target}" 2>/dev/null)"
        if [ -n "${out}" ]; then printf "%s\n" "${out}"; return 0; fi
    fi
    printf "0\n"
}

# GNU/BSD stat give the link count under different flags. A hard-linked
# pointer or plan cannot establish a private write target.
writer_regular_file() {
    [ ! -L "$1" ] && [ -f "$1" ] || return 1
    links="$(/usr/bin/stat -c '%h' "$1" 2>/dev/null || /usr/bin/stat -f '%l' "$1" 2>/dev/null ||
        stat -c '%h' "$1" 2>/dev/null || stat -f '%l' "$1" 2>/dev/null)" || return 1
    [ "$links" = 1 ]
}

# Validate the selected directory before emitting anything. Silent refusal
# preserves the resolver's data-only, always-zero exit status.
emit_plan() {
    if [ -n "$WRITER" ]; then
        if [ "$1" != "${PWF_ROOT_PIN:-$PWD}" ]; then
            # Reject filesystem aliases (case folding and trailing dots).
            exact=0
            for entry in "$PLAN_ROOT"/*; do
                if [ "$entry" = "$1" ]; then exact=1; break; fi
            done
            [ "$exact" = 1 ] || exit 0
        fi
        [ ! -L "$1/task_plan.md" ] || exit 0
        if [ -f "$1/task_plan.md" ]; then
            writer_regular_file "$1/task_plan.md" || exit 0
        else
            # Ledger-only operation predates task_plan.md. It is supported
            # at cwd or in an existing explicitly named directory only.
            [ "$WRITER" = ledger-append ] && [ ! -e "$1/task_plan.md" ] || exit 0
            [ -n "${PLAN_ID:-}" ] || { [ "$1" = "$PWD" ] && [ -z "$PWF_ROOT_PIN" ]; } || exit 0
        fi
    fi
    printf '%s\n' "$1"
}

# A linked plan directory (symlink or junction; `-L` sees both under Git
# Bash) is never selectable: not by PLAN_ID, not by the pointer, not by the
# newest-mtime scan, and it never counts below (#270). Containment alone let
# a link that stays inside the root be selected while the counter skipped
# it, so one real plan plus a newer linked one became an mtime guess again.
resolve_from_env() {
    plan_id="${PLAN_ID:-}"
    slug_is_valid "${plan_id}" || return 1
    candidate="${PLAN_ROOT}/${plan_id}"
    [ -L "${candidate}" ] && return 1
    if [ -d "${candidate}" ] && is_within_root "${candidate}"; then
        emit_plan "${candidate}"
        return 0
    fi
    return 1
}

resolve_from_active_file() {
    [ -f "${ACTIVE_FILE}" ] || return 1
    if [ -n "$WRITER" ]; then
        writer_regular_file "$ACTIVE_FILE" || return 1
        # Readers tolerate stale hints. A writer must never turn two lines
        # or a slug containing spaces into a different, valid directory.
        plan_id="$(LC_ALL=C sed 's/^[[:space:]]*//;s/[[:space:]]*$//' < "$ACTIVE_FILE")" || return 1
    else
        plan_id="$(tr -d '\r\n[:space:]' < "${ACTIVE_FILE}")"
    fi
    # UTF-8 BOM is not part of the plan id. POSIX printf octal escapes keep
    # this portable across GNU/BSD sed variants and Git-for-Windows sh.
    utf8_bom="$(printf '\357\273\277')"
    case "${plan_id}" in
        "${utf8_bom}"*) plan_id="${plan_id#"${utf8_bom}"}" ;;
    esac
    slug_is_valid "${plan_id}" || return 1
    candidate="${PLAN_ROOT}/${plan_id}"
    [ -L "${candidate}" ] && return 1
    if [ -d "${candidate}" ] && is_within_root "${candidate}"; then
        emit_plan "${candidate}"
        return 0
    fi
    return 1
}

resolve_latest_dir() {
    [ -d "${PLAN_ROOT}" ] || return 1
    # Portable newest-mtime selector. Skips hidden dirs, slug-invalid names,
    # and dirs without task_plan.md (e.g. sessions/).
    latest=""
    latest_mtime=0
    for entry in "${PLAN_ROOT}"/*/; do
        [ -d "${entry}" ] || continue
        clean="${entry%/}"
        name="${clean##*/}"
        case "${name}" in
            .*) continue ;;
        esac
        [ -L "${clean}" ] && continue
        slug_is_valid "${name}" || continue
        [ -f "${clean}/task_plan.md" ] || continue
        is_within_root "${clean}" || continue
        mtime="$(mtime_of "${clean}")"
        if [ "${mtime}" -gt "${latest_mtime}" ] 2>/dev/null; then
            latest_mtime="${mtime}"
            latest="${clean}"
        fi
    done
    if [ -n "${latest}" ]; then
        emit_plan "${latest}"
        return 0
    fi
    return 1
}

# A set PLAN_ID is a BINDING, not a hint (issue #237).
#
# resolve_from_env returns 1 both when no selector was set and when the
# selector was rejected, so continuing the chain after it turned a
# one-character typo into a silent switch: .active_plan or newest-by-mtime
# answered instead, attest-plan.sh locked THAT plan at rc=0, and injection
# followed the attestation onto it. commands/plan-attest.md already promised
# the opposite ("It never falls back to another plan").
#
# Any non-empty PLAN_ID therefore terminates resolution here, whether it was
# rejected for slug shape (traversal), for naming no directory, or for failing
# containment. The caller receives an empty result and takes its own
# fail-closed path rather than a different plan. PWF_PLAN_ROOT, the sibling
# selector, has failed closed on any bad value since #212; the two selectors
# now agree.
#
# An EMPTY PLAN_ID still means "unset": init-session.sh passes
# PLAN_ID="${PLAN_ID:-}" into attest-plan.sh on the legacy path and depends on
# that spelling resolving the root plan.
#
# Exit status stays 0 on the refusal (see the header contract). Emptiness is
# the fail-closed signal on this channel, exactly as the PWF_PLAN_ROOT guard
# above already does it; a non-zero status would kill callers running under
# set -e for a condition that is not an internal error.
# A shared pointer or mtime is not a per-session binding (issue #240).
# Count conservatively, just like injection: slug-valid live plan files.
# The legacy root joins the count only when session isolation is armed.
PLAN_AMBIGUOUS=0
HAS_NAMED_PLAN=0
if [ -z "${PLAN_ID:-}" ]; then
    PLAN_COUNT=0
    if [ -d "${PLAN_ROOT}/sessions" ] && [ -f "${PWF_ROOT_PIN:-.}/task_plan.md" ]; then
        PLAN_COUNT=1
    fi
    for plan_candidate in "${PLAN_ROOT}"/*/task_plan.md; do
        plan_candidate_dir="${plan_candidate%/task_plan.md}"
        [ -L "$plan_candidate_dir" ] && continue
        [ -f "$plan_candidate" ] || continue
        slug_is_valid "${plan_candidate_dir##*/}" || continue
        HAS_NAMED_PLAN=1
        PLAN_COUNT=$((PLAN_COUNT + 1))
        if [ "$PLAN_COUNT" -gt 1 ]; then PLAN_AMBIGUOUS=1; break; fi
    done
fi
if [ "$CHECK_AMBIGUITY" = "1" ]; then
    [ "$PLAN_AMBIGUOUS" = "1" ] && printf '%s\n' 'PWF_PLAN_AMBIGUOUS_V1'
    exit 0
fi
[ "$PLAN_AMBIGUOUS" = "1" ] && exit 0

if [ -n "${PLAN_ID:-}" ]; then
    resolve_from_env && exit 0
    exit 0
fi
# As in resolve-plan-dir.ps1, a directory or link rejects selection. A
# regular stale hint may still fall through to a single live named plan.
if [ -L "$ACTIVE_FILE" ] || [ -d "$ACTIVE_FILE" ]; then exit 0; fi
if resolve_from_active_file; then exit 0; fi
if [ -n "$WRITER" ] && [ -e "$ACTIVE_FILE" ]; then exit 0; fi
if resolve_latest_dir; then exit 0; fi
if [ -n "$WRITER" ]; then
    [ "$HAS_NAMED_PLAN" = 0 ] || exit 0
    emit_plan "${PWF_ROOT_PIN:-$PWD}"
    exit 0
fi
# A failed named selection must never silently become a legacy one.
if [ "$INCLUDE_PINNED_ROOT" = "1" ] && [ -n "$PWF_ROOT_PIN" ] \
    && [ "$HAS_NAMED_PLAN" = "0" ] && [ ! -e "$ACTIVE_FILE" ] && [ ! -L "$ACTIVE_FILE" ] \
    && [ -f "$PWF_ROOT_PIN/task_plan.md" ]; then
    printf '%s\n' "$PWF_ROOT_PIN"
fi
exit 0
