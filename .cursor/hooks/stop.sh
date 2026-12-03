#!/bin/bash
# planning-with-files: Stop hook for Cursor
# Checks if all phases in task_plan.md are complete.
# Returns followup_message to auto-continue if phases are incomplete.
# Always exits 0 — uses JSON stdout for control.

# Issue #195 opt-out. The disabled branch reproduces this hook's own
# no-plan-file behaviour, so the Cursor protocol shape never changes.
[ "${PLANNING_DISABLED:-}" = "1" ] && exit 0

HOOK_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd)" || exit 0
[ -f "${HOOK_DIR}/resolve-plan-context.sh" ] || exit 0
. "${HOOK_DIR}/resolve-plan-context.sh"
cursor_resolve_plan_context "${HOOK_DIR}"
[ -n "${CURSOR_PLAN_DIR}" ] || exit 0
PLAN_FILE="${CURSOR_PLAN_DIR}/task_plan.md"

if [ ! -f "$PLAN_FILE" ]; then
    # No plan file = no planning session, allow stop
    exit 0
fi

CHECK_COMPLETE="${HOOK_DIR}/../skills/planning-with-files/scripts/check-complete.sh"
[ -f "$CHECK_COMPLETE" ] || exit 0
# Ignore unavailable or older helpers that do not return a numeric pair.
COUNTS=$(sh "$CHECK_COMPLETE" --phase-counts "$PLAN_FILE" 2>/dev/null |
    sed -n '/^[1-9][0-9]* [0-9][0-9]*$/ {
        p
        q
    }')
[ -n "$COUNTS" ] || exit 0
TOTAL=${COUNTS% *}
COMPLETE=${COUNTS#* }

if [ "$COMPLETE" = "$TOTAL" ]; then
    # All phases complete: stay silent. Cursor submits a followup_message as
    # the next user message, so a finished plan must not produce one.
    exit 0
else
    # Phases incomplete — auto-continue via followup_message
    echo "{\"followup_message\": \"[planning-with-files] Task incomplete ($COMPLETE/$TOTAL phases done). Update progress.md, then read task_plan.md and continue working on the remaining phases.\"}"
    exit 0
fi
