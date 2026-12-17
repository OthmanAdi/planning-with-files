#!/bin/bash
# Gemini AfterTool emits a reminder only for an accessible plan.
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
    echo '{"hookSpecificOutput":{"additionalContext":"[planning-with-files] Update the selected progress.md with what you just did. Check off verified items in task_plan.md before marking the phase complete."}}'
    exit 0
done
echo '{}'
