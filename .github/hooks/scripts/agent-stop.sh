#!/bin/bash
# planning-with-files: Agent stop hook for GitHub Copilot
# Checks if all phases in task_plan.md are complete.
# Injects continuation context if phases are incomplete.
# Always exits 0 — outputs JSON to stdout.

# Read stdin (required — Copilot pipes JSON to stdin)
INPUT=$(cat)

[ "${PLANNING_DISABLED:-}" = "1" ] && { echo '{}'; exit 0; }

PLAN_FILE="task_plan.md"

if [ ! -f "$PLAN_FILE" ]; then
    echo '{}'
    exit 0
fi

HOOK_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || { echo '{}'; exit 0; }
CHECK_COMPLETE="${HOOK_DIR}/../../skills/planning-with-files/scripts/check-complete.sh"
if [ ! -f "$CHECK_COMPLETE" ]; then
    # In the source checkout the canonical skill lives at the repository root.
    CHECK_COMPLETE="${HOOK_DIR}/../../../skills/planning-with-files/scripts/check-complete.sh"
fi
# Ignore unavailable or older helpers that do not return a numeric pair.
COUNTS=$(sh "$CHECK_COMPLETE" --phase-counts "$PLAN_FILE" 2>/dev/null |
    sed -n '/^[1-9][0-9]* [0-9][0-9]*$/ {
        p
        q
    }')
[ -n "$COUNTS" ] || { echo '{}'; exit 0; }
TOTAL=${COUNTS% *}
COMPLETE=${COUNTS#* }

if [ "$COMPLETE" = "$TOTAL" ]; then
    MSG="[planning-with-files] ALL PHASES COMPLETE ($COMPLETE/$TOTAL). If the user has additional work, add new phases to task_plan.md before starting."
    echo "{\"hookSpecificOutput\":{\"hookEventName\":\"AgentStop\",\"additionalContext\":\"$MSG\"}}"
    exit 0
fi

MSG="[planning-with-files] Task incomplete ($COMPLETE/$TOTAL phases done). Update progress.md, then read task_plan.md and continue working on the remaining phases."
echo "{\"hookSpecificOutput\":{\"hookEventName\":\"AgentStop\",\"additionalContext\":\"$MSG\"}}"
exit 0
