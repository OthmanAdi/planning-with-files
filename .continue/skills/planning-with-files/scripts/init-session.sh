#!/usr/bin/env bash
# Initialize planning files for a new session.
#
# Usage:
#   ./init-session.sh                              # legacy: root-level task_plan.md, findings.md, progress.md
#   ./init-session.sh --quick "Review"            # one phase for one verifiable outcome
#   ./init-session.sh [--template TYPE]            # legacy with template choice
#   ./init-session.sh "Backend Refactor"           # slug mode: .planning/<date>-backend-refactor/
#   ./init-session.sh --plan-dir                   # slug mode with auto-generated untitled-<short> name
#   ./init-session.sh --plan-dir "Quick Spike"     # slug mode, explicit slug
#   ./init-session.sh --plan-root /workspace "API" # named plan in a shared workspace
#   ./init-session.sh --autonomous "Long Run"      # v3 autonomous mode (opt-in): .mode + nonce + auto-attest
#   ./init-session.sh --gated "Gated Run"          # v3 gated mode (opt-in, implies autonomous): adds Stop-gate marker
#   ./init-session.sh --autonomous                 # v3 flags also work in legacy root mode (dotfiles at root)
#
# Legacy mode (zero positional args, no --plan-dir) preserves v1.x behavior so
# upgrades stay non-breaking. Slug mode addresses parallel multi-task isolation
# (issue #148) by writing each plan under .planning/<date>-<slug>/ and pinning
# .planning/.active_plan so resolve-plan-dir.sh can find it.
#
# v3 modes (opt-in): --autonomous / --gated write a .mode marker next to the
# plan, reset the .stop_blocks gate counter, clear stale gate markers, write
# a fresh nonce for delimiter framing, and auto-attest the plan. With NO v3 flag
# and no .mode file, behavior is byte-equivalent to v2.43.0 (no .mode, no nonce,
# no attestation change).

set -e
umask 077 # private planning artifacts by default

usage() {
    cat << 'EOF'
Usage: init-session.sh [OPTIONS] [PROJECT NAME]

Initialize task_plan.md, findings.md, and progress.md for a planning session.

Options:
  -t, --template TYPE  Use the default, quick or analytics template.
      --quick          Plan and verify one outcome in one phase.
      --plan-dir       Create an isolated plan directory without a name.
      --plan-root DIR  Create a named or --plan-dir plan in an existing absolute project directory.
      --autonomous     Enable autonomous mode and plan attestation.
      --gated          Enable autonomous mode with the completion gate.
  -h, --help           Print this help and exit without changing files.
EOF
}

TEMPLATE="default"
QUICK=0
PROJECT_NAME=""
USE_PLAN_DIR=0
EXPLICIT_ROOT=""
MODE=""

while [ $# -gt 0 ]; do
    case "$1" in
        --template|-t)
            TEMPLATE="$2"
            shift 2
            ;;
        --quick)
            QUICK=1
            shift
            ;;
        --plan-dir)
            USE_PLAN_DIR=1
            shift
            ;;
        --plan-root)
            if [ -n "$EXPLICIT_ROOT" ] || [ -z "${2:-}" ]; then
                echo "Specify --plan-root once with an absolute project directory." >&2
                exit 1
            fi
            EXPLICIT_ROOT="$2"
            shift 2
            ;;
        --autonomous)
            # autonomous wins only if --gated hasn't already been set (gated
            # implies autonomous and is the stronger marker).
            if [ "$MODE" != "gated" ]; then
                MODE="autonomous"
            fi
            shift
            ;;
        --gated)
            MODE="gated"
            shift
            ;;
        --help|-h|-Help)
            usage
            exit 0
            ;;
        -*)
            echo "Unknown option: $1" >&2
            usage >&2
            exit 1
            ;;
        *)
            if [ -z "$PROJECT_NAME" ]; then
                PROJECT_NAME="$1"
            else
                PROJECT_NAME="$PROJECT_NAME $1"
            fi
            shift
            ;;
    esac
done

DATE=$(date +%Y-%m-%d)

# CDPATH must not redirect the cd that locates the sibling scripts.
SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
SKILL_ROOT="$(dirname "$SCRIPT_DIR")"
TEMPLATE_DIR="$SKILL_ROOT/templates"

if [ "$QUICK" -eq 1 ]; then
    if [ "$TEMPLATE" != "default" ] && [ "$TEMPLATE" != "quick" ]; then
        echo "Cannot combine --quick with --template $TEMPLATE." >&2
        exit 1
    fi
    TEMPLATE="quick"
elif [ "$TEMPLATE" != "default" ] && [ "$TEMPLATE" != "analytics" ] && [ "$TEMPLATE" != "quick" ]; then
    echo "Unknown template: $TEMPLATE (available: default, quick, analytics). Using default."
    TEMPLATE="default"
fi

# Slug mode triggers when a project name was given OR --plan-dir was passed.
SLUG_MODE=0
if [ -n "$PROJECT_NAME" ] || [ "$USE_PLAN_DIR" -eq 1 ]; then
    SLUG_MODE=1
fi

# Only an explicit argument may redirect creation. An inherited PWF_PLAN_ROOT
# belongs to the reader and can point at an entirely different project (#419).
explicit_project() (
    case "$1" in
        //*|*[[:cntrl:]]*|*[\\/]..|*[\\/]..[\\/]*) exit 1 ;;
        /*) ;;
        [A-Za-z]:[\\/]*) [ -x /usr/bin/cygpath.exe ] || exit 1 ;;
        *) exit 1 ;;
    esac
    CDPATH= cd -L -- "$1" || exit 1
    # Inspect the logical spelling before resolving it. Reject redirects
    # through an ancestor as well as a link at the destination itself.
    parent="$PWD"
    while [ -n "$parent" ]; do
        [ ! -L "$parent" ] || exit 1
        parent="${parent%/*}"
    done
    [ ! -L .planning ] && [ ! -L .mode ] || exit 1
    [ ! -e .mode ] || [ -f .mode ] || exit 1
    pwd -P
)

PROJECT_ROOT="$PWD"
if [ -n "$EXPLICIT_ROOT" ]; then
    if [ "$SLUG_MODE" -ne 1 ]; then
        echo "--plan-root requires a project name or --plan-dir." >&2
        exit 1
    fi
    if ! PROJECT_ROOT="$(explicit_project "$EXPLICIT_ROOT")"; then
        echo "Invalid --plan-root. Use an existing absolute local directory without links." >&2
        exit 1
    fi
fi

# Match the plugins: drop U+0300..U+036F after NFD and keep ASCII letters.
# Group the resulting letter mappings by UTF-8 prefix and final byte.
# Use octal bytes with LC_ALL=C because BSD sed has no \x escapes.
fold_accents() {
    printf 's/\314[\200-\277]//g;s/\315[\200-\257]//g;'
    printf 's/\303[\200-\205\240-\245]/a/g;s/\303[\207\247]/c/g;s/\303[\210-\213\250-\253]/e/g;'
    printf 's/\303[\214-\217\254-\257]/i/g;s/\303[\221\261]/n/g;s/\303[\222-\226\262-\266]/o/g;'
    printf 's/\303[\231-\234\271-\274]/u/g;s/\303[\235\275\277]/y/g;'
    printf 's/\304[\200-\205]/a/g;s/\304[\206-\215]/c/g;s/\304[\216\217]/d/g;s/\304[\222-\233]/e/g;'
    printf 's/\304[\234-\243]/g/g;s/\304[\244\245]/h/g;s/\304[\250-\260]/i/g;s/\304[\264\265]/j/g;'
    printf 's/\304[\266\267]/k/g;s/\304[\271-\276]/l/g;s/\305[\203-\210]/n/g;s/\305[\214-\221]/o/g;'
    printf 's/\305[\224-\231]/r/g;s/\305[\232-\241]/s/g;s/\305[\242-\245]/t/g;s/\305[\250-\263]/u/g;'
    printf 's/\305[\264\265]/w/g;s/\305[\266-\270]/y/g;s/\305[\271-\276]/z/g;'
    printf 's/\306[\240\241]/o/g;s/\306[\257\260]/u/g;s/\307[\215\216\236-\241\272\273]/a/g;'
    printf 's/\307[\217\220]/i/g;s/\307[\221\222\252-\255]/o/g;s/\307[\223-\234]/u/g;'
    printf 's/\307[\246\247\264\265]/g/g;s/\307[\250\251]/k/g;s/\307\260/j/g;s/\307[\270\271]/n/g;'
    printf 's/\310[\200-\203\246\247]/a/g;s/\310[\204-\207\250\251]/e/g;s/\310[\210-\213]/i/g;'
    printf 's/\310[\214-\217\252-\261]/o/g;s/\310[\220-\223]/r/g;s/\310[\224-\227]/u/g;s/\310[\230\231]/s/g;'
    printf 's/\310[\232\233]/t/g;s/\310[\236\237]/h/g;s/\310[\262\263]/y/g;s/\341\270[\200\201]/a/g;'
    printf 's/\341\270[\202-\207]/b/g;s/\341\270[\210\211]/c/g;s/\341\270[\212-\223]/d/g;'
    printf 's/\341\270[\224-\235]/e/g;s/\341\270[\236\237]/f/g;s/\341\270[\240\241]/g/g;'
    printf 's/\341\270[\242-\253]/h/g;s/\341\270[\254-\257]/i/g;s/\341\270[\260-\265]/k/g;'
    printf 's/\341\270[\266-\275]/l/g;s/\341\270[\276\277]/m/g;s/\341\271[\200-\203]/m/g;'
    printf 's/\341\271[\204-\213]/n/g;s/\341\271[\214-\223]/o/g;s/\341\271[\224-\227]/p/g;'
    printf 's/\341\271[\230-\237]/r/g;s/\341\271[\240-\251]/s/g;s/\341\271[\252-\261]/t/g;'
    printf 's/\341\271[\262-\273]/u/g;s/\341\271[\274-\277]/v/g;s/\341\272[\200-\211\230]/w/g;'
    printf 's/\341\272[\212-\215]/x/g;s/\341\272[\216\217\231]/y/g;s/\341\272[\220-\225]/z/g;'
    printf 's/\341\272\226/h/g;s/\341\272\227/t/g;s/\341\272[\240-\267]/a/g;s/\341\272[\270-\277]/e/g;'
    printf 's/\341\273[\200-\207]/e/g;s/\341\273[\210-\213]/i/g;s/\341\273[\214-\243]/o/g;'
    printf 's/\341\273[\244-\261]/u/g;s/\341\273[\262-\271]/y/g;s/\342\204\252/k/g;s/\342\204\253/a/g'
}

slugify() {
    # Lowercase, non-alphanumerics → '-', collapse repeats, trim leading/trailing '-'
    printf '%s' "$1" \
        | LC_ALL=C tr '[:upper:]' '[:lower:]' \
        | LC_ALL=C tr '\r\n' '--' \
        | LC_ALL=C sed -e 's/[^a-z0-9]/-/g' -e 's/-\{2,\}/-/g' -e 's/^-//' -e 's/-$//' \
        | cut -c1-40
}

short_uuid() {
    # Probe each candidate: command -v alone is not enough on Windows because
    # App Execution Aliases report presence but exit non-zero when run.
    _py="${PYTHON_BIN:-}"
    if [ -z "$_py" ]; then
        for _c in python3 python py; do
            if command -v "$_c" >/dev/null 2>&1 && "$_c" -I -B -c "import uuid" >/dev/null 2>&1; then
                _py="$_c"
                break
            fi
        done
    fi
    if [ -n "$_py" ]; then
        "$_py" -I -B -c "import uuid; print(uuid.uuid4().hex[:8])"
        return
    fi
    if command -v uuidgen >/dev/null 2>&1; then
        uuidgen | tr '[:upper:]' '[:lower:]' | tr -d '-' | cut -c1-8
        return
    fi
    # Last-ditch: seconds timestamp as 8 hex chars
    printf '%08x' "$(date +%s)" | cut -c1-8
}

gen_nonce() {
    # Never use the untitled-plan slug fallback for a framing nonce.
    # Git Bash's od understands its /dev/urandom even when native Windows
    # coreutils come first in PATH. Check the read status before formatting.
    if [ -r /dev/urandom ] && _bytes=$(PATH=/usr/bin:/bin od -An -N8 -tx1 /dev/urandom 2>/dev/null); then
        _hex=$(printf '%s' "$_bytes" | PATH=/usr/bin:/bin tr -d '[:space:]')
        case "$_hex" in
            *[!0-9a-f]*) ;;
            ????????????????) printf '%s\n' "$_hex"; return 0 ;;
        esac
    fi
    for _rng in "${PWF_TRUSTED_PYTHON:-}" "${PYTHON_BIN:-}" python3 python py; do
        [ -n "$_rng" ] || continue
        if _hex=$("$_rng" -I -B -c "import secrets; print(secrets.token_hex(8))" 2>/dev/null); then
            case "$_hex" in
                *[!0-9a-f]*) continue ;;
                ????????????????) printf '%s\n' "$_hex"; return 0 ;;
            esac
        fi
    done
    printf '%s\n' '[planning-with-files] Secure randomness unavailable for the mode marker.' >&2
    return 1
}

# Git Bash and other hosts without dir_fd support. Work inside the selected
# directory and replace entries by rename. Never truncate a prior marker.
reset_mode_files() (
    set -eC
    new_nonce=$(gen_nonce) || exit 1
    PATH=/usr/bin:/bin
    CDPATH= cd -P -- "$1"
    check_marker() {
        if [ ! -L "$1" ]; then
            [ -e "$1" ] || return 0
            if [ -f "$1" ] && [ -w "$1" ] && [ "$(stat -c %h -- "$1")" = 1 ]; then
                return 0
            fi
        fi
        printf 'Unsafe mode file: %s\n' "$1" >&2
        exit 1
    }
    for name in .stop_blocks .nonce .mode .gate_last_complete .gate_last_progress .gate_last_ledger; do
        check_marker "$name"
    done
    pending="$(mktemp -d .pwf-mode-XXXXXXXX)"
    trap 'rm -f -- "$pending/.stop_blocks" "$pending/.nonce" "$pending/.mode"; rmdir -- "$pending"' EXIT
    trap 'exit 1' HUP INT TERM
    printf '0\n' > "$pending/.stop_blocks"
    printf '%s\n' "$new_nonce" > "$pending/.nonce"
    if [ "$MODE" = "gated" ]; then
        printf 'autonomous gate\n' > "$pending/.mode"
    else
        printf 'autonomous\n' > "$pending/.mode"
    fi
    for name in .gate_last_complete .gate_last_progress .gate_last_ledger; do
        check_marker "$name"
        rm -f -- "$name"
    done
    for name in .stop_blocks .nonce .mode; do
        check_marker "$name"
        mv -f -- "$pending/$name" .
    done
)

# Apply v3 opt-in mode side effects to a plan directory.
#   $1 = plan dir; dotfiles live directly inside it.
#   $2 = plan file path (task_plan.md) used for auto-attestation resolution.
#   $3 = staging project root for named-plan attestation.
# No-op when MODE is empty (legacy path stays byte-equivalent to v2.43.0).
# Raise MODE to the project's committed floor before the side effects run
# (issue #238). A project that ships a root .mode has made that setting a
# reviewed part of the repo; a new slug plan must not start below it. Without
# this, `init-session.sh <name>` created a plan with no .mode at all, and the
# project's attestation requirement became a flag the agent chose at plan
# creation time.
#
# inject-plan.sh enforces the same floor at read time, so this is not the
# guard. It exists so the effective policy is VISIBLE in the plan directory
# rather than only inside the resolver, and so the new plan gets the nonce and
# the auto-attestation that autonomous mode needs to inject at all.
#
# An explicit --autonomous/--gated is never lowered: gated stays gated.
inherit_root_mode() {
    _root_mode="${PROJECT_ROOT}/.mode"
    [ -f "${_root_mode}" ] || return 0
    [ "$MODE" = "gated" ] && return 0
    # Match the completion checker's exact lowercase gate token, including
    # files with a leading UTF-8 BOM or CRLF line endings.
    if LC_ALL=C awk '
        NR == 1 { sub(/^\357\273\277/, "") }
        /(^|[[:space:]])gate([[:space:]]|$)/ { found = 1; exit }
        END { exit !found }
    ' 2>/dev/null < "$_root_mode"; then
        MODE='gated'
        return 0
    fi
    if grep -q 'autonomous' "${_root_mode}" 2>/dev/null; then
        MODE='autonomous'
    fi
    return 0
}

apply_v3_mode() {
    _mode_dir="$1"
    _mode_plan="$2"
    [ -z "$MODE" ] && return 0

    ATTESTATION_OK=0
    ATTESTATION_COMMAND="attest-plan.sh"
    ATTESTATION_REASON="task_plan.md was not available for attestation"

    # Replace Unix control files via a verified directory descriptor.
    case "$(/usr/bin/uname -s 2>/dev/null || /bin/uname -s 2>/dev/null || uname -s 2>/dev/null)" in
        Linux|Darwin|FreeBSD|OpenBSD|NetBSD)
            py=""
            for candidate in "${PWF_TRUSTED_PYTHON:-}" "${PYTHON_BIN:-}" /usr/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
                case "$candidate" in /*) ;; *) continue ;; esac
                if [ -f "$candidate" ] && [ -x "$candidate" ]; then py="$candidate"; break; fi
            done
            [ -n "$py" ] || { printf '[planning-with-files] Trusted Python 3 required.\n' >&2; exit 1; }
            "$py" -I -B - "$_mode_dir" "$MODE" "${3:-.}" <<'PWF_MODE_PY'
import errno
import os
import secrets
import stat
import sys
from contextlib import ExitStack

def run(stack):
    directory, mode, root = sys.argv[1:]
    relative = os.path.relpath(directory, root)
    if relative == ".." or relative.startswith("../"):
        raise ValueError("outside project")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    stack.callback(os.close, fd)
    for part in relative.split(os.sep):
        if part == ".":
            continue
        fd = os.open(part, flags, dir_fd=fd)
        stack.callback(os.close, fd)
    updates = {".stop_blocks": b"0\n", ".nonce": (secrets.token_hex(8) + "\n").encode("ascii"),
               ".mode": b"autonomous gate\n" if mode == "gated" else b"autonomous\n"}
    stale = (".gate_last_complete", ".gate_last_progress", ".gate_last_ledger")
    def validate(name):
        try:
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid()):
            raise ValueError("unsafe sidecar")
    for name in (*updates, *stale):
        validate(name)
    def replace(name):
        data = updates[name]
        tmp = ".pwf-mode-" + secrets.token_hex(16)
        created = False
        try:
            out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            created = True
            with os.fdopen(out, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            validate(name)
            os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            if created:
                try:
                    os.unlink(tmp, dir_fd=fd)
                except FileNotFoundError:
                    pass
    replace(".stop_blocks")
    for name in stale:
        try:
            validate(name)
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            pass
    replace(".nonce")
    replace(".mode")  # A hook that sees the new gate must see its fresh state.
    try:
        os.fsync(fd)
    except OSError as error:
        # Some filesystems allow file sync but do not implement directory sync.
        if error.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise

try:
    with ExitStack() as stack:
        run(stack)
except (OSError, ValueError):
    print("[planning-with-files] Unsafe or unavailable mode state; initialization refused.", file=sys.stderr)
    sys.exit(1)
PWF_MODE_PY
            ;;
        *)
            reset_mode_files "$_mode_dir"
            ;;
    esac

    # Named plans are attested in the private staging root before publication.
    # Root mode clears both inherited selectors for legacy ./task_plan.md.
    _attest="${SCRIPT_DIR}/${ATTESTATION_COMMAND}"
    if [ ! -f "${_attest}" ]; then
        ATTESTATION_REASON="${ATTESTATION_COMMAND} was not found beside init-session.sh"
        return 0
    fi
    if [ ! -f "${_mode_plan}" ]; then
        return 0
    fi

    if [ "$SLUG_MODE" -eq 1 ]; then
        if _attest_output="$(PWF_PLAN_ROOT="$3" PLAN_ID="${PLAN_ID}" sh "${_attest}" 2>&1)"; then
            ATTESTATION_OK=1
            ATTESTATION_REASON=""
            return 0
        else
            _attest_rc=$?
        fi
    else
        if _attest_output="$(PWF_PLAN_ROOT="" PLAN_ID="" sh "${_attest}" 2>&1)"; then
            ATTESTATION_OK=1
            ATTESTATION_REASON=""
            return 0
        else
            _attest_rc=$?
        fi
    fi

    _attest_reason="$(
        printf '%s\n' "${_attest_output}" |
            sed -n '/[^[:space:]]/ { s/[[:space:]][[:space:]]*/ /g; s/^ //; s/ $//; p; q; }' |
            cut -c1-300
    )"
    if [ -n "${_attest_reason}" ]; then
        ATTESTATION_REASON="${_attest_reason}"
    else
        ATTESTATION_REASON="${ATTESTATION_COMMAND} exited with code ${_attest_rc}"
    fi
    return 0
}

print_v3_mode_status() {
    _status_dir="$1"
    _marker="$(cat "${_status_dir}/.mode")"
    if [ "${ATTESTATION_OK:-0}" -eq 1 ]; then
        printf 'Mode: %s (attested, gate counter reset)\n' "${_marker}"
    else
        printf 'Mode: %s (NOT attested: %s; run %s before the first hook fire)\n' \
            "${_marker}" "${ATTESTATION_REASON:-attestation failed}" "${ATTESTATION_COMMAND:-attest-plan.sh}"
    fi
}

write_quick_task_plan() {
    cat > "$1" << 'EOF'
# Task Plan

## Goal
[Requested result and boundaries]

## Next Step
[One safe action]

## Current Phase
Phase 1

## Phases

### Phase 1: Deliver and verify
- [ ] [One measurable outcome]
- Expected evidence: [Check and required result]
- **Status:** in_progress

## Follow-up
[What remains, if anything]
EOF
}

write_default_task_plan() {
    cat > "$1" << 'EOF'
# Task Plan: [Brief Description]

## Goal
[One sentence describing the end state]

## Next Step
[The single next action. Update whenever phase status changes.]

## Current Phase
Phase 1

## Phases

### Phase 1: Requirements & Discovery
- [ ] Understand user intent
- [ ] Identify constraints
- [ ] Document in findings.md
- **Status:** in_progress

### Phase 2: Planning & Structure
- [ ] Define approach
- [ ] Create project structure
- **Status:** pending

### Phase 3: Implementation
- [ ] Execute the plan
- [ ] Write to files before executing
- **Status:** pending

### Phase 4: Testing & Verification
- [ ] Verify requirements met
- [ ] Document test results
- **Status:** pending

### Phase 5: Delivery
- [ ] Review outputs
- [ ] Deliver to user
- **Status:** pending

## Decisions Made
| Decision | Rationale |
|----------|-----------|

## Errors Encountered
| Error | Resolution |
|-------|------------|
EOF
}

write_default_findings() {
    cat > "$1" << 'EOF'
# Findings & Decisions

## Requirements
-

## Research Findings
-

## Technical Decisions
| Decision | Rationale |
|----------|-----------|

## Issues Encountered
| Issue | Resolution |
|-------|------------|

## Resources
-
EOF
}

CHECKPOINT_GUIDANCE='After a correction, phase change, error, check or handoff, append one checkpoint line at the end. Include current scope, superseded actions, outcome, tested inputs, latest result, evidence source and next action.'

write_default_progress() {
    local date_value="$1"
    local target="$2"
    cat > "$target" << EOF
# Progress Log

## Session: $date_value

### Current Status
- **Phase:** 1 - Requirements & Discovery
- **Started:** $date_value

### Actions Taken
-

### Test Results
| Test | Expected | Actual | Status |
|------|----------|--------|--------|

### Errors
| Error | Resolution |
|-------|------------|

$CHECKPOINT_GUIDANCE
EOF
}

write_analytics_progress() {
    local date_value="$1"
    local target="$2"
    cat > "$target" << EOF
# Progress Log

## Session: $date_value

### Current Status
- **Phase:** 1 - Data Discovery
- **Started:** $date_value

### Actions Taken
-

### Query Log
| Query | Result Summary | Interpretation |
|-------|---------------|----------------|

### Errors
| Error | Resolution |
|-------|------------|

$CHECKPOINT_GUIDANCE
EOF
}

copy_template() {
    # Keep noclobber on the final write. The sentinel preserves final newlines
    # when reading the complete template through shell command substitution.
    local contents
    contents="$(cat "$1" && printf .)" || return 1
    printf '%s' "${contents%.}" > "$2"
}

create_files_in() (
    set -C # create without clobbering existing files
    local target_dir="$1"
    local plan_path="$target_dir/task_plan.md"
    local findings_path="$target_dir/findings.md"
    local progress_path="$target_dir/progress.md"
    for path in "$plan_path" "$findings_path" "$progress_path"; do
        if [ -L "$path" ] || { [ -e "$path" ] && [ ! -f "$path" ]; }; then
            printf 'Unsafe planning file: %s\n' "$path" >&2
            exit 1
        fi
    done

    if [ ! -f "$plan_path" ]; then
        if [ "$TEMPLATE" = "quick" ]; then
            write_quick_task_plan "$plan_path"
        elif [ "$TEMPLATE" = "analytics" ] && [ -f "$TEMPLATE_DIR/analytics_task_plan.md" ]; then
            copy_template "$TEMPLATE_DIR/analytics_task_plan.md" "$plan_path"
        else
            write_default_task_plan "$plan_path"
        fi
        echo "Created $plan_path"
    else
        echo "$plan_path already exists, skipping"
    fi

    if [ ! -f "$findings_path" ]; then
        if [ "$TEMPLATE" = "quick" ]; then
            cat > "$findings_path" << 'EOF'
# Findings & Decisions

[Record constraints, decisions and sources.]
EOF
        elif [ "$TEMPLATE" = "analytics" ] && [ -f "$TEMPLATE_DIR/analytics_findings.md" ]; then
            copy_template "$TEMPLATE_DIR/analytics_findings.md" "$findings_path"
        else
            write_default_findings "$findings_path"
        fi
        echo "Created $findings_path"
    else
        echo "$findings_path already exists, skipping"
    fi

    if [ ! -f "$progress_path" ]; then
        if [ "$TEMPLATE" = "quick" ]; then
            cat > "$progress_path" << EOF
# Progress Log

## Session: $DATE

$CHECKPOINT_GUIDANCE
EOF
        elif [ "$TEMPLATE" = "analytics" ]; then
            write_analytics_progress "$DATE" "$progress_path"
        else
            write_default_progress "$DATE" "$progress_path"
        fi
        echo "Created $progress_path"
    else
        echo "$progress_path already exists, skipping"
    fi
)

publish_named_plan() (
    set -e  # Bash clears errexit in command substitutions by default.
    # Keep system tools first and allow absolute external tool profiles (e.g.
    # Nix). Relative entries change meaning after cd; project directories and
    # symlinks into them must never supply publication or cleanup utilities.
    if [ -n "$EXPLICIT_ROOT" ]; then
        physical_project="$PROJECT_ROOT"  # already resolved by explicit_project
    else
        physical_project="$(pwd -P)"
    fi
    remaining="${PATH:-}:"
    PATH=/usr/bin:/bin
    have_publication_tools() {
        for utility in mktemp cp mkdir mv rmdir rm sleep; do
            command -v "$utility" >/dev/null 2>&1 || return 1
        done
        return 0
    }
    while [ -n "$remaining" ] && ! have_publication_tools; do
        entry="${remaining%%:*}"
        remaining="${remaining#*:}"
        case "$entry" in /*) ;; *) continue ;; esac
        case ":$PATH:" in *":$entry:"*) continue ;; esac
        physical_entry="$(CDPATH= cd -P -- "$entry" 2>/dev/null && pwd -P)" || continue
        case "$physical_entry" in
            ""|*:*|"$physical_project"|"${physical_project%/}"/*) continue ;;
        esac
        case ":$PATH:" in
            *":$physical_entry:"*) ;;
            *) PATH="$PATH:$physical_entry" ;;
        esac
    done
    export PATH
    # cd retains the kernel's directory reference across child commands. Check
    # the physical directory after entering it, including contained symlink
    # targets. All destination writes and cleanup below are relative to it.
    CDPATH= cd -P -- "$PLAN_ROOT"
    physical_plans="$(pwd -P)"
    case "$physical_plans" in
        "$physical_project"|"${physical_project%/}"/*) ;;
        *) echo "Error: planning directory is outside the project." >&2; exit 1 ;;
    esac
    check_pointer() {
        if [ -L .active_plan ] || { [ -e .active_plan ] && [ ! -f .active_plan ]; }; then
            echo "Error: active plan pointer is not a safe file inside the project." >&2
            exit 1
        fi
    }
    check_pointer
    reserved=""
    owned_claim=""
    pointer_claim=""
    pointer_stage="$(mktemp -d .init.XXXXXXXX)"
    cleanup_publication() {
        rm -rf -- "$pointer_stage"
        if [ -n "$reserved" ]; then rmdir "$reserved" 2>/dev/null || true; fi
        if [ -n "$owned_claim" ]; then rm -f -- "$owned_claim"; fi
        if [ -n "$pointer_claim" ] && [ -f .active_plan.lock ] && [ ! -L .active_plan.lock ] &&
            IFS= read -r owner < .active_plan.lock && [ "$owner" = "$pointer_claim" ]; then
            rm -f -- .active_plan.lock
        fi
    }
    trap cleanup_publication EXIT
    trap 'exit 1' HUP INT TERM
    # Share the selector's lock before publishing any plan files. A busy
    # lock must not leave a newly selectable plan with no pointer update.
    attempts=0
    until [ ! -e .active_plan.lock ] && [ ! -L .active_plan.lock ] &&
        (umask 077; set -C; printf '%s\n' "init-$$" > .active_plan.lock) 2>/dev/null; do
        attempts=$((attempts + 1))
        if [ "$attempts" -ge 40 ]; then
            echo 'Error: Cannot claim .planning/.active_plan.lock. Check for an active writer before recovering a stale lock.' >&2
            exit 1
        fi
        sleep 0.05
    done
    pointer_claim="init-$$"
    counter=2
    retry_missing=1
    while :; do
        claim=".init-claim-$PLAN_ID"
        # Some mkdir implementations report success to two simultaneous
        # callers. Take a shell noclobber claim before creating this name.
        if [ ! -d "$PLAN_ID" ] && [ ! -e "$claim" ] && [ ! -L "$claim" ]; then
            if (set -C; : > "$claim") 2>/dev/null; then
                owned_claim="$claim"
                # A writer could have finished between the first check and
                # acquisition. Only initialize a directory created by this run.
                if [ ! -d "$PLAN_ID" ]; then
                    mkdir "$PLAN_ID" || exit 1
                    reserved="$PLAN_ID"
                    break
                fi
                rm -f -- "$owned_claim"
                owned_claim=""
            elif [ ! -e "$claim" ] && [ ! -L "$claim" ] && [ ! -d "$PLAN_ID" ]; then
                # Retry once if a failed contender released the claim. A
                # persistent filesystem error must not consume unbounded IDs.
                if [ "$retry_missing" -eq 1 ]; then
                    retry_missing=0
                    continue
                fi
                echo "Error: could not reserve named plan ${PLAN_ID}." >&2
                exit 1
            fi
        fi
        PLAN_ID="${BASE_ID}-${counter}"
        counter=$((counter + 1))
        retry_missing=1
    done
    (
        CDPATH= cd -P -- "$PLAN_ID"
        [ "$(pwd -P)" = "${physical_plans%/}/$PLAN_ID" ] || exit 1
        pending="$(mktemp -d .init.XXXXXXXX)"
        published=""
        cleanup_files() {
            if [ ! -f task_plan.md ]; then
                for file in $published; do rm -f -- "$file"; done
            fi
            rm -rf -- "$pending"
        }
        trap cleanup_files EXIT
        trap 'exit 1' HUP INT TERM
        # The source can be on a different filesystem. Copy privately first,
        # then publish local files by rename. The resolver discovers the plan
        # only when the complete task_plan.md arrives last.
        # A plugin must not reuse a generated ID for a literal name like "Resume 2".
        if [ "$folded" != "$PROJECT_NAME" ] || [ "$PLAN_ID" != "$BASE_ID" ]; then
            : > "$staged_plan/.generated-id"
        fi
        cp -R "$staged_plan" "$pending/ready"
        for file in findings.md progress.md .generated-id .mode .nonce .stop_blocks .attestation task_plan.md; do
            source_file="$pending/ready/$file"
            [ -f "$source_file" ] || continue
            if ! mv -i "$source_file" . </dev/null || [ -e "$source_file" ]; then
                echo "Error: could not publish $file in named plan ${PLAN_ID}." >&2
                exit 1
            fi
            published="$published $file"
        done
        [ -f task_plan.md ] || exit 1
    )
    reserved=""
    check_pointer
    printf '%s\n' "$PLAN_ID" > "$pointer_stage/.active_plan"
    mv -f "$pointer_stage/.active_plan" .
    printf '%s\n' "$PLAN_ID"
)

if [ "$SLUG_MODE" -eq 1 ]; then
    # Keep trailing newlines through command substitution until slugify maps them.
    folded="$(printf '%s.' "$PROJECT_NAME" | LC_ALL=C sed -e "$(fold_accents)")"
    folded="${folded%.}"
    SLUG="$(slugify "$folded")"
    if [ -z "$SLUG" ]; then
        SLUG="untitled-$(short_uuid)"
    fi
    BASE_ID="${DATE}-${SLUG}"
    PLAN_ID="$BASE_ID"
    PLAN_ROOT="${PROJECT_ROOT}/.planning"
    PLAN_SELECTOR="${SCRIPT_DIR}/set-active-plan.sh"
    if [ ! -f "${PLAN_SELECTOR}" ]; then
        echo "Error: set-active-plan.sh is required to create a named plan safely." >&2
        exit 1
    fi
    # Verify the physical planning root and the existing pointer before
    # creating anything below it. A symlink or junction that escapes the
    # project must not redirect init writes, and a linked or non-regular
    # pointer must be refused before a plan directory exists on disk. The
    # selector's check is constant time; --list would parse every plan.
    if [ -n "$EXPLICIT_ROOT" ]; then
        # The selector verifies its cwd. Limit the directory change to this
        # check so relative PATH entries cannot load tools from the target.
        (CDPATH= cd -P -- "$PROJECT_ROOT" && [ "$(pwd -P)" = "$PROJECT_ROOT" ] &&
            PATH=/usr/bin:/bin && mkdir -p .planning && sh "$PLAN_SELECTOR" --verify-root)
    elif ! mkdir -p "$PLAN_ROOT" || ! sh "${PLAN_SELECTOR}" --verify-root; then
        exit 1
    fi
    # Prepare in the operating system's private temporary directory while
    # retaining the original cwd for tools resolved through a relative PATH.
    # In particular, .planning is never traversed for this staging or cleanup.
    stage_root="$(mktemp -d /tmp/pwf-init.XXXXXXXX)"
    trap 'rm -rf -- "$stage_root"' EXIT
    trap 'exit 1' HUP INT TERM
    staged_plan="$stage_root/.planning/$PLAN_ID"
    mkdir -p "$staged_plan"

    echo "Initializing planning files for: ${PROJECT_NAME:-untitled} (template: $TEMPLATE)"
    create_files_in "$staged_plan" >/dev/null
    inherit_root_mode
    apply_v3_mode "$staged_plan" "$staged_plan/task_plan.md" "$stage_root"
    PLAN_ID="$(publish_named_plan)"
    PLAN_DIR="$PLAN_ROOT/$PLAN_ID"
    echo "PLAN_ID=$PLAN_ID"
    for filename in task_plan.md findings.md progress.md; do
        echo "Created $PLAN_DIR/$filename"
    done
    echo ""
    echo "Active plan recorded: ${PLAN_ROOT}/.active_plan"
    echo "Pin this terminal to the plan for parallel sessions:"
    if [ -n "$EXPLICIT_ROOT" ]; then
        echo "  Set PWF_PLAN_ROOT to the same absolute project directory."
    fi
    echo "  export PLAN_ID=$PLAN_ID"
    if [ -n "$MODE" ]; then
        print_v3_mode_status "$staged_plan"
    fi
else
    # Quick mode must never attest an earlier task as the new outcome.
    if [ "$TEMPLATE" = "quick" ] && [ -n "$MODE" ] && [ -e task_plan.md ]; then
        echo "Existing task_plan.md. Review it before attesting, or name a new quick plan." >&2
        exit 1
    fi
    PROJECT_NAME="${PROJECT_NAME:-project}"
    echo "Initializing planning files for: $PROJECT_NAME (template: $TEMPLATE)"
    create_files_in "$(pwd)"
    apply_v3_mode "." "./task_plan.md"
    echo ""
    echo "Planning files initialized!"
    echo "Files: task_plan.md, findings.md, progress.md"
    if [ -n "$MODE" ]; then
        print_v3_mode_status "$(pwd)"
    fi
fi
