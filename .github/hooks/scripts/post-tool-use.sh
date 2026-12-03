#!/bin/bash
# planning-with-files: Post-tool-use hook for GitHub Copilot
# Reminds the agent to update task_plan.md after tool use.
# Always exits 0 — outputs JSON to stdout.

# Read stdin (required — Copilot pipes JSON to stdin)
INPUT=$(cat)

[ "${PLANNING_DISABLED:-}" = "1" ] && { echo '{}'; exit 0; }

# Copilot reads postToolUse context from the top-level additionalContext field.
echo '{"additionalContext":"[planning-with-files] Update progress.md with what you just did. Check off verified items in task_plan.md before marking the phase complete."}'
exit 0
