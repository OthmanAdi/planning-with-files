#!/bin/sh
# planning-with-files: set the status of one phase in task_plan.md (v3).
#
# This is the ONLY sanctioned concurrent-safe writer of task_plan.md status
# lines. The orchestrator owns task_plan.md; workers NEVER edit it directly.
# All status edits go through this read-modify-write under the portable
# <plan-dir>/.pwf-locks/phase-status.lock namespace. Lock ownership is the
# atomic no-clobber creation of its .owner file; the directory's mkdir exit
# status is only provisional because some Windows-native implementations can
# report success to two simultaneous creators. The plan rewrite still uses an
# atomic temp-file + mv swap so a torn write can never leave a half-rewritten
# plan on disk (architecture C4).
#
# Note: editing task_plan.md changes its SHA, so the orchestrator must
# re-attest at phase boundaries (see attest-plan.sh).
#
# Plan-dir resolution (via resolve-plan-dir.sh):
#   1. $PLAN_ID env var -> ./.planning/$PLAN_ID/
#   2. ./.planning/.active_plan
#   3. Newest ./.planning/<dir>/ by mtime
#   4. Legacy: project root ./task_plan.md
#
# Usage:
#   sh scripts/phase-status.sh <phase-number> <pending|in_progress|complete>
#
# <phase-number> is a number with an optional single letter suffix (1, 1b).
# The suffix is case-sensitive.
#
# Exits 1 with a message if the phase does not exist or the status is invalid.

set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
RESOLVER="${SCRIPT_DIR}/resolve-plan-dir.sh"

usage() {
    printf "Usage: %s <phase-number> <pending|in_progress|complete>\n" "$0" >&2
}

PHASE_NUM="${1:-}"
NEW_STATUS="${2:-}"

if [ -z "${PHASE_NUM}" ] || [ -z "${NEW_STATUS}" ]; then
    usage
    exit 1
fi

# Validate the phase number: digits with an optional single letter suffix.
# List the letters: in some locales the range A-Z also matches accented ones.
case "${PHASE_NUM%[ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz]}" in
    ''|*[!0-9]*)
        printf "[phase-status] phase must be a number with an optional letter suffix (1, 1b), got '%s'.\n" "${PHASE_NUM}" >&2
        exit 1
        ;;
esac

# Validate status value against the allowlist.
case "${NEW_STATUS}" in
    pending|in_progress|complete) : ;;
    *)
        printf "[phase-status] invalid status '%s' (allowed: pending, in_progress, complete).\n" "${NEW_STATUS}" >&2
        exit 1
        ;;
esac

PLAN_DIR="$(sh "$RESOLVER" --writer=phase-status)" || PLAN_DIR=""
if [ -z "$PLAN_DIR" ]; then
    printf '[phase-status] No safe, unambiguous task_plan.md. Check PLAN_ID and PWF_PLAN_ROOT. Nothing was written.\n' >&2
    exit 1
fi
PLAN_FILE="${PLAN_DIR}/task_plan.md"
LOCK_ROOT="${PLAN_DIR}/.pwf-locks"
LOCK_DIR="${LOCK_ROOT}/phase-status.lock"
LOCK_TOKEN=""
LOCK_ACQUIRED=0

release_lock() {
    if [ "${LOCK_ACQUIRED}" -ne 1 ] || [ -z "${LOCK_TOKEN}" ]; then
        return 0
    fi
    owner_file="${LOCK_DIR}/.owner"
    [ ! -L "$LOCK_ROOT" ] && [ ! -L "$LOCK_DIR" ] && [ ! -L "$owner_file" ] && [ -f "$owner_file" ] || return 0
    owner_value="$(cat "${owner_file}" 2>/dev/null || true)"
    if [ "${owner_value}" = "${LOCK_TOKEN}" ]; then
        rm -f "${owner_file}" 2>/dev/null || true
        rmdir "${LOCK_DIR}" 2>/dev/null || true
    fi
    LOCK_ACQUIRED=0
}

claim_lock_owner() {
    owner_file="${LOCK_DIR}/.owner"
    # POSIX noclobber makes this redirection an exclusive create. This is the
    # actual ownership decision: a Windows-native mkdir may report success
    # after another process won the directory-creation race (issue #281).
    if (
        umask 077
        set -C
        printf '%s\n' "${LOCK_TOKEN}" > "${owner_file}"
    ) 2>/dev/null; then
        LOCK_ACQUIRED=1
        return 0
    fi
    return 1
}

acquire_lock() {
    [ ! -L "$LOCK_ROOT" ] && mkdir -p "${LOCK_ROOT}" 2>/dev/null || {
        printf "[phase-status] Cannot create lock root %s.\n" "${LOCK_ROOT}" >&2
        return 1
    }
    LOCK_TOKEN="phase-status-$$-$(date +%s 2>/dev/null || printf 0)"
    started_at="$(date +%s 2>/dev/null || printf 0)"
    attempts=0
    while :; do
        # Directory creation is intentionally idempotent. The exclusive owner
        # file below, not this external utility's exit status, grants the lock.
        if [ -L "$LOCK_ROOT" ] || [ -L "$LOCK_DIR" ] || [ -L "$LOCK_DIR/.owner" ] ||
           { [ -e "$LOCK_DIR/.owner" ] && [ ! -f "$LOCK_DIR/.owner" ]; }; then
            printf '[phase-status] Unsafe phase lock path.\n' >&2
            return 1
        fi
        mkdir "${LOCK_DIR}" 2>/dev/null || true
        if [ -d "${LOCK_DIR}" ] && [ ! -L "$LOCK_DIR" ] && claim_lock_owner; then
            return 0
        fi
        attempts=$((attempts + 1))
        now="$(date +%s 2>/dev/null || printf 0)"
        if { [ "${started_at}" -gt 0 ] 2>/dev/null \
                && [ $((now - started_at)) -ge 5 ]; } \
            || [ "${attempts}" -ge 50 ]; then
            printf "[phase-status] Timed out waiting for lock %s. No plan changes were made.\n" "${LOCK_DIR}" >&2
            return 75
        fi
        sleep 0.1
    done
}

trap 'release_lock' EXIT
trap 'release_lock; exit 1' HUP INT TERM

acquire_lock
lock_rc=$?
if [ "${lock_rc}" -ne 0 ]; then
    exit "${lock_rc}"
fi

# Confirm the phase heading exists while holding the same lock as the rewrite.
if ! grep -qE "###[[:blank:]]+Phase[[:blank:]]+${PHASE_NUM}([^0-9A-Za-z_.-]|[.-]([^0-9]|$)|$)" "${PLAN_FILE}" 2>/dev/null; then
    printf "[phase-status] Phase %s not found in %s.\n" "${PHASE_NUM}" "${PLAN_FILE}" >&2
    exit 1
fi

# Rewrite only the FIRST "**Status:**" line that follows the "### Phase N"
# heading. Scan through the end of the phase, including tasks after its status.
# Publish the temporary result only if every required item permits the change.
rewrite() {
    src="$1"
    dst="$2"
    LC_ALL=C awk -v target="${PHASE_NUM}" -v newstatus="${NEW_STATUS}" '
        BEGIN {
            BINMODE = 3  # Preserve CRLF records on Windows awk.
            ORS = ""     # Emit separators between records, not after the last.
            # Match the requested phase exactly: 2 never matches 20, 2a or 2.1.
            target_heading = "^ ? ? ?###[ \t]+Phase[ \t]+" target "([^0-9A-Za-z_.-]|[.-]([^0-9]|$)|$)"
        }
        # Mask inline HTML comments while preserving offsets for the phase writer.
        function visible_text(line,    result, pos, rest, close_at, hidden, ticks, code, take, slash) {
            if (!html_comment && !index(line, "<!--")) return line
            pos = 1
            while (pos <= length(line)) {
                rest = substr(line, pos)
                if (html_comment || (!code && substr(rest, 1, 4) == "<!--")) {
                    close_at = index(rest, "-->")
                    hidden = close_at ? substr(rest, 1, close_at + 2) : rest
                    html_comment = !close_at
                    gsub(/./, " ", hidden)
                    result = result hidden; pos += length(hidden)
                } else if (!code && substr(rest, 1, 1) == sprintf("%c", 92)) {
                    result = result substr(rest, 1, 2); pos += 2
                } else if (match(rest, /^`+/)) {
                    ticks = substr(rest, 1, RLENGTH)
                    if (code == length(ticks)) code = 0
                    else if (!code && substr(rest, length(ticks) + 1) ~ ("(^|[^`])" ticks "([^`]|$)")) code = length(ticks)
                    result = result ticks; pos += length(ticks)
                } else {
                    # Copy ordinary text in one pass, even for long plan lines.
                    take = match(rest, /^[^<`]+/) ? RLENGTH : 1
                    slash = index(substr(rest, 1, take), sprintf("%c", 92))
                    if (slash) take = slash == 1 ? 1 : slash - 1
                    result = result substr(rest, 1, take); pos += take
                }
            }
            return result
        }
        function scan_plan_line(line) {
            visible_line = line
            if (html_comment) {
                visible_line = visible_text(line)
                return skip_example(visible_line)
            }
            if (skip_example(line)) return 1
            visible_line = visible_text(line)
            return visible_line ~ /^[ \t]*$/
        }
        # List content columns distinguish nested tasks and fences from indented code.
        function columns(whitespace, column,    i) {
            for (i = 1; i <= length(whitespace); i++)
                column += (substr(whitespace, i, 1) == "\t" ? 4 - column % 4 : 1)
            return column
        }
        function skip_example(line,    indent, body, base, marker, padding, start, run, tail) {
            open_task = 0
            match(line, /^[ \t]*/)
            indent = columns(substr(line, 1, RLENGTH), 0)
            body = substr(line, RLENGTH + 1)
            if (body == "") return 1
            if (fence != "" && indent >= fence_base) {
                if (indent <= fence_base + 3 && substr(body, 1, 1) == fence) {
                    for (run = 0; substr(body, run + 1, 1) == fence; run++) {}
                    if (run >= fence_length && substr(body, run + 1) ~ /^[ \t]*$/) fence = ""
                }
                return 1
            }
            fence = ""
            while (depth && list_column[depth] > indent) depth--
            base = depth ? list_column[depth] : 0
            if (indent > base + 3 || body ~ /^>/) return 1
            while (match(body, /^([-*+]|[0-9]+[.)])([ \t]+|$)/)) {
                marker = substr(body, 1, RLENGTH)
                sub(/[ \t].*$/, "", marker)
                if (length(marker) > 10) break
                body = substr(body, length(marker) + 1)
                match(body, /^[ \t]*/)
                padding = substr(body, 1, RLENGTH)
                body = substr(body, RLENGTH + 1)
                start = indent + length(marker)
                base = columns(padding, start)
                if (body == "" || base > start + 4) base = start + 1
                list_column[++depth] = base
                # Extra padding beyond four columns introduces indented code.
                if (columns(padding, start) > base + 3) return 1
                open_task = (body ~ /^\[ \]([ \t]|$)/)
                indent = base
            }
            if (body ~ /^>/) return 1
            if (body ~ /^(```|~~~)/) {
                marker = substr(body, 1, 1)
                for (run = 0; substr(body, run + 1, 1) == marker; run++) {}
                tail = substr(body, run + 1)
                if (marker == "~" || !index(tail, "`")) {
                    fence = marker; fence_length = run; fence_base = base
                    return 1
                }
            }
            return 0
        }
        {
            if (NR > 1) printf "\n"
            line = $0
            bom = (NR == 1 && sub(/^\357\273\277/, "", line)) ? 3 : 0
            sub(/\r$/, "", line)
            if (scan_plan_line(line)) { print; next }
            line = visible_line
            if (line ~ /^ ? ? ?(###|##|#)([ \t]|$)/) {
                in_block = (line ~ target_heading)
                if (in_block) targets++
            }
            if (in_block && newstatus == "complete" && open_task && !first_open_line) first_open_line = NR
            if (in_block && !done && match(line, /\*\*Status:\*\*/)) {
                # Replace only the value. A note or comment after it stays, and
                # the original record retains any BOM and original line ending.
                value_at = RSTART + RLENGTH
                old_value = tolower(substr(line, value_at))
                value_at += bom
                separator = " "
                if (match(old_value, /^[ \t]*(pending|in_progress|complete)([^a-z0-9_]|$)/)) {
                    # The leading spaces may mask a comment before the value.
                    match(old_value, /[a-z_]+/)
                    if (RSTART > 1) separator = ""
                    value_at += RSTART - 1
                    old_value = substr(old_value, RSTART, RLENGTH)
                } else sub(/[ \t]+$/, "", old_value)
                $0 = substr($0, 1, value_at - 1) separator newstatus substr($0, value_at + length(old_value))
                done = 1
            }
            print
        }
        END {
            if (targets > 1) {
                printf "[phase-status] Phase %s occurs more than once. No plan changes were made.\n", target > "/dev/stderr"
                exit 4
            }
            if (first_open_line) {
                printf "[phase-status] Phase %s has an unchecked checklist item at line %d. Verify it before marking the phase complete.\n", target, first_open_line > "/dev/stderr"
                exit 4
            }
            if (!done) exit 3
        }
    ' "${src}" > "${dst}" || return $?
    # POSIX awk does not say whether the last record ended with LF.
    last_byte="$(tail -c 1 < "${src}")" || return 1
    [ -n "$last_byte" ] || printf '\n' >> "${dst}"
}

# mktemp creates an exclusive sibling; never overwrite or remove a
# pre-existing PID-based temporary file.
TMP_FILE="$(mktemp "${PLAN_FILE}.tmp.XXXXXXXX")" || {
    printf '[phase-status] Could not create a private temporary file.\n' >&2
    exit 1
}

# mktemp creates the file 0600 and the rename would leave the plan that way.
# Copy only ordinary permissions. A new inode must not inherit special bits.
# If either stat fails, keep the replacement private.
copy_plan_mode() {
    plan_attrs="$(stat -c '%g %a' "${PLAN_FILE}" 2>/dev/null ||
        stat -f '%g %Lp' "${PLAN_FILE}" 2>/dev/null)" || return 0
    plan_group="${plan_attrs% *}"
    plan_mode=$((0${plan_attrs#* } & 0777))
    tmp_group="$(stat -c '%g' "${TMP_FILE}" 2>/dev/null ||
        stat -f '%g' "${TMP_FILE}" 2>/dev/null)" || return 0
    if [ "${tmp_group}" != "${plan_group}" ] &&
        ! chgrp "${plan_group}" "${TMP_FILE}" 2>/dev/null; then
        # Users may move between the group and other classes in either
        # direction. Grant both only the permissions they had in common.
        shared=$(( (plan_mode >> 3) & plan_mode & 07 ))
        plan_mode=$(( (plan_mode & 0700) | (shared << 3) | shared ))
    fi
    chmod "$(printf '%o' "${plan_mode}")" "${TMP_FILE}" 2>/dev/null || true
}

do_write() {
    rewrite "${PLAN_FILE}" "${TMP_FILE}" || {
        rewrite_status=$?
        if [ "$rewrite_status" -ne 4 ]; then
            printf "[phase-status] No **Status:** line found for Phase %s.\n" "${PHASE_NUM}" >&2
        fi
        return 1
    }
    copy_plan_mode
    mv -f "${TMP_FILE}" "${PLAN_FILE}"
}

rc=0
do_write || rc=$?

if [ "${rc}" -ne 0 ]; then
    rm -f "${TMP_FILE}" 2>/dev/null
    exit 1
fi

printf "[phase-status] Phase %s -> %s in %s\n" "${PHASE_NUM}" "${NEW_STATUS}" "${PLAN_FILE}"
exit 0
