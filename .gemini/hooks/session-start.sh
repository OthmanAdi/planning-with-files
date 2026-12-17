#!/bin/bash
# Gemini expects exactly one JSON object. The bundled isolated reader enforces
# task selection, session isolation and attestation before exposing plan data.
cat >/dev/null
[ "${PLANNING_DISABLED:-}" = "1" ] && { echo '{}'; exit 0; }

HOOK_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)" || { echo '{}'; exit 0; }
# python3 may be a Windows Store alias. Use the first working interpreter.
for PYTHON in python3 python; do
    PLAN=$($PYTHON -I -X utf8 "$HOOK_DIR/inject-plan.py" --context=plan 2>/dev/null) || continue
    case "$PLAN" in
        "[planning-with-files] DATA ONLY."*) ;;
        *"PLAN TAMPERED"*|*"requires attested plan"*)
            echo '{"hookSpecificOutput":{"additionalContext":"[planning-with-files] Plan attestation failed. Verify the selected plan with its owner before continuing."}}'
            exit 0 ;;
        *) echo '{}'; exit 0 ;;
    esac
    # The next BeforeAgent supplies the framed preview. Do not duplicate it
    # or consult agent history at startup.
    SCRIPT_DIR="${GEMINI_PROJECT_DIR:-.}/.gemini/skills/planning-with-files/scripts"
    CONTEXT=""
    if [ -f "$SCRIPT_DIR/session-catchup.py" ]; then
        CONTEXT=$($PYTHON -I -X utf8 "$SCRIPT_DIR/session-catchup.py" --no-history "$(pwd)" 2>/dev/null) || CONTEXT=""
    fi
    if [ -z "$CONTEXT" ]; then
        CONTEXT="[planning-with-files] Resolve the selected task and read its task_plan.md, progress.md and findings.md before proceeding."
    fi

    printf '%s' "$CONTEXT" | $PYTHON -I -X utf8 -c '
import json, sys
print(json.dumps({"hookSpecificOutput": {"additionalContext": sys.stdin.read()}}))
' 2>/dev/null && exit 0
    break
done
echo '{}'
