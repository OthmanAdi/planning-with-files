#!/bin/bash
# planning-with-files: Pre-tool-use hook for Codex

# issue #195: per-invocation opt-out for one-shot/CI sessions. Still emit the
# allow decision so the tool call proceeds; only the plan context is skipped.
if [ "${PLANNING_DISABLED:-}" = "1" ]; then
    echo '{"decision": "allow"}'
    exit 0
fi

HOOK_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd)" || exit 0
# Git Bash skips automatic argument conversion for some quoted paths.
if command -v cygpath >/dev/null 2>&1; then
    HOOK_DIR="$(cygpath -m -- "$HOOK_DIR")" || exit 0
fi
select_python() {
    PWF_PYTHON="${PWF_TRUSTED_PYTHON:-${PYTHON_BIN:-}}"
    case "$PWF_PYTHON" in
        //*) PWF_PYTHON="" ;;
        [A-Za-z]:[\\/]*)
            if command -v cygpath >/dev/null 2>&1; then
                PWF_PYTHON=$(cygpath -u -- "$PWF_PYTHON" 2>/dev/null) || PWF_PYTHON=""
            else
                PWF_PYTHON=""
            fi
            ;;
        /*) ;;
        *) PWF_PYTHON="" ;;
    esac
    [ -n "$PWF_PYTHON" ] && [ -f "$PWF_PYTHON" ]
}

# Direct shell calls can start in a parent workspace. Apply the same pin and
# session checks as pre_tool_use.py before resolving a named or legacy plan.
PLAN_PREFIX=""
if [ -n "${PWF_PLAN_ROOT:-}" ]; then
    select_python && PLAN_PREFIX=$("$PWF_PYTHON" -I -X utf8 -B -c '
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import codex_hook_adapter as adapter
root = adapter.effective_plan_root(Path.cwd())
if root is not None and adapter.is_session_attached(root, adapter.session_id_from_payload({})):
    sys.stdout.write(root.as_posix() + "/")
' "$HOOK_DIR" 2>/dev/null) || PLAN_PREFIX=""
    if [ -z "$PLAN_PREFIX" ]; then
        echo '{"decision": "allow"}'
        exit 0
    fi
    export PWF_PLAN_ROOT="${PLAN_PREFIX%/}"
fi

PLAN_DIR="$(sh "${HOOK_DIR}/resolve-plan-dir.sh" 2>/dev/null)"
if [ -z "$PLAN_DIR" ] && [ "$(sh "${HOOK_DIR}/resolve-plan-dir.sh" --check-ambiguity 2>/dev/null)" = "PWF_PLAN_AMBIGUOUS_V1" ]; then
    exit 0
fi
# An explicit PLAN_ID is a binding, not a hint (issue #237). When the shared
# resolver rejected one it emits nothing, and the legacy-root fallback below
# would recite a plan the operator never named on every tool call. Stay silent
# instead; the once-per-turn user-prompt-submit hook carries the notice.
[ -z "$PLAN_DIR" ] && [ -n "${PLAN_ID:-}" ] && exit 0
PLAN_FILE="${PLAN_PREFIX}task_plan.md"
if [ -n "$PLAN_DIR" ]; then PLAN_FILE="${PLAN_DIR}/task_plan.md"; fi

if [ -f "$PLAN_FILE" ] && [ -f "${HOOK_DIR}/context_frame.py" ]; then
    if [ -n "$PLAN_PREFIX" ] || select_python; then
        if [ -n "$PLAN_DIR" ]; then
            ATTEST_FILE="${PLAN_DIR}/.attestation"
            MODE_FILE="${PLAN_DIR}/.mode"
            ROOT_MODE_FILE="${PLAN_PREFIX}.mode"
        else
            ATTEST_FILE="${PLAN_PREFIX}.plan-attestation"
            MODE_FILE="${PLAN_PREFIX}.mode"
            ROOT_MODE_FILE=""
        fi
        PWF_MODE=$("$PWF_PYTHON" -I -X utf8 -c 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import context_frame as c; mode = c.resolve_active_mode(Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None); print(mode or "legacy")' "$HOOK_DIR" "$MODE_FILE" "$ROOT_MODE_FILE" 2>/dev/null) || PWF_MODE="unsafe"
        case "$PWF_MODE" in
            autonomous|gated) echo '{"decision": "allow"}'; exit 0 ;;
            legacy)
                if [ -n "$ROOT_MODE_FILE" ]; then
                    "$PWF_PYTHON" -I -X utf8 "${HOOK_DIR}/context_frame.py" plan "$PLAN_FILE" --head 30 --attestation "$ATTEST_FILE" --mode "$MODE_FILE" --root-mode "$ROOT_MODE_FILE" >&2
                else
                    "$PWF_PYTHON" -I -X utf8 "${HOOK_DIR}/context_frame.py" plan "$PLAN_FILE" --head 30 --attestation "$ATTEST_FILE" --mode "$MODE_FILE" >&2
                fi
                ;;
            *) : ;;
        esac
    fi
fi

echo '{"decision": "allow"}'
exit 0
