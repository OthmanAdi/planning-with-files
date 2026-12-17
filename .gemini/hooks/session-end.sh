#!/bin/bash
# Gemini SessionEnd reports counts only. Never invoke the completion gate.
cat >/dev/null
[ "${PLANNING_DISABLED:-}" = "1" ] && { echo '{}'; exit 0; }

# Apply the same selection, session and attestation rules as BeforeAgent.
# Only the fixed reminder or the advisory count leaves this hook.
HOOK_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)" || { echo '{}'; exit 0; }
for PYTHON in python3 python; do
    PLAN=$($PYTHON -I -X utf8 "$HOOK_DIR/inject-plan.py" --context=plan 2>/dev/null) || continue
    case "$PLAN" in
        "[planning-with-files] DATA ONLY."*) ;;
        *) break ;;
    esac
    SCRIPT_DIR="${GEMINI_PROJECT_DIR:-.}/.gemini/skills/planning-with-files/scripts"
    [ -f "$SCRIPT_DIR/check-complete.sh" ] || break
    # Pass a pinned task explicitly, even on a partial installation without
    # the shell resolver. Without a pin, let the installed resolver select.
    ROOT="${PWF_PLAN_ROOT:-.}"
    if [ -n "${PLAN_ID:-}" ]; then
        set -- "$ROOT/.planning/$PLAN_ID/task_plan.md"
    elif [ -f "$SCRIPT_DIR/resolve-plan-dir.sh" ]; then
        set --
    elif [ ! -d "$ROOT/.planning" ]; then
        set -- "$ROOT/task_plan.md"
    else
        break
    fi
    RESULT=$(sh "$SCRIPT_DIR/check-complete.sh" "$@" 2>/dev/null) || break
    [ -n "$RESULT" ] || break
    printf '%s' "$RESULT" | $PYTHON -I -X utf8 -c '
import json, sys
print(json.dumps({"systemMessage": sys.stdin.read()}))
' 2>/dev/null && exit 0
    break
done
echo '{}'
