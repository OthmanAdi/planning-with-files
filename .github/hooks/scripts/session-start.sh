#!/bin/bash
# planning-with-files: Session start hook for GitHub Copilot
# With a plan: injects the selected plan and recent progress, like the other hosts.
# Without a plan: injects SKILL.md so Copilot knows the planning workflow.
# Always exits 0 — outputs JSON to stdout.

# Read stdin (required — Copilot pipes JSON to stdin)
INPUT=$(cat)

[ "${PLANNING_DISABLED:-}" = "1" ] && { echo '{}'; exit 0; }

PLAN_FILE="task_plan.md"
SKILL_DIR=".github/skills/planning-with-files"
PYTHON=""
for _p in /usr/bin/python3 /usr/local/bin/python3 /opt/homebrew/bin/python3; do
    [ -x "$_p" ] && { PYTHON="$_p"; break; }
done
[ -z "$PYTHON" ] && PYTHON=$(command -v python3 2>/dev/null || command -v python 2>/dev/null)

# The shared injector selects the plan (PLAN_ID, a named plan or the root file).
# When it refuses, do not show the root plan in its place.
CONTEXT=""
INJECT_PLAN="$SKILL_DIR/scripts/inject-plan.py"
if [ -n "$PYTHON" ] && [ -f "$INJECT_PLAN" ] &&
    CONTEXT=$($PYTHON -I -X utf8 -B "$INJECT_PLAN" --context=userprompt 2>/dev/null); then
    # A plan exists, but the injector refused it without a message.
    if [ -z "$CONTEXT" ] && [ -n "$(ls "$PLAN_FILE" .planning/*/task_plan.md 2>/dev/null)" ]; then
        CONTEXT="[planning-with-files] Resolve the selected task and read its task_plan.md, progress.md and findings.md before proceeding."
    fi
elif [ -f "$PLAN_FILE" ]; then
    # Older skill copy: read the plan header.
    CONTEXT=$(head -5 "$PLAN_FILE" 2>/dev/null || echo "")
fi

# No plan yet — inject SKILL.md so Copilot knows the planning workflow and templates
if [ -z "$CONTEXT" ] && [ ! -f "$PLAN_FILE" ] && [ -f "$SKILL_DIR/SKILL.md" ]; then
    CONTEXT=$(cat "$SKILL_DIR/SKILL.md" 2>/dev/null || echo "")
fi

if [ -z "$CONTEXT" ]; then
    echo '{}'
    exit 0
fi

# Escape context for JSON
ESCAPED=$(echo "$CONTEXT" | $PYTHON -I -X utf8 -c "import sys,json; print(json.dumps(sys.stdin.read(), ensure_ascii=False))" 2>/dev/null || echo "\"\"")

# Copilot reads sessionStart context from the top-level additionalContext field.
printf '%s\n' "{\"additionalContext\":$ESCAPED}"
exit 0
