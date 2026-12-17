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
    CONTEXT="$PLAN"

    printf '%s' "$CONTEXT" | $PYTHON -I -X utf8 -c '
import json, sys
print(json.dumps({"hookSpecificOutput": {"additionalContext": sys.stdin.read()}}))
' 2>/dev/null && exit 0
    break
done
echo '{}'
