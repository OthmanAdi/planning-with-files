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
if [ -z "$PYTHON" ]; then
    # Git Bash may find a nonworking Windows Store python3 alias first.
    if python3 -I -X utf8 -c 'import json' >/dev/null 2>&1; then
        PYTHON=python3
    elif command -v python >/dev/null 2>&1; then
        PYTHON=python
    else
        echo '{}'
        exit 0
    fi
fi

# The shared injector selects the plan (PLAN_ID, a named plan or the root file).
# When it refuses, do not show the root plan in its place.
CONTEXT=""
INJECT_PLAN="$SKILL_DIR/scripts/inject-plan.py"
INJECTED=0
if [ -f "$INJECT_PLAN" ] &&
    CONTEXT=$("$PYTHON" -I -X utf8 -B "$INJECT_PLAN" --context=userprompt 2>/dev/null); then
    INJECTED=1
else
    CONTEXT=""
fi

has_named_plan() {
    for candidate in .planning/*/task_plan.md; do
        [ -f "$candidate" ] && return 0
    done
    return 1
}

if [ -z "$CONTEXT" ]; then
    # A missing reader or a silent refusal never cancels a task selection.
    if [ -n "${PLAN_ID:-}" ] || [ -n "${PWF_PLAN_ROOT:-}" ] ||
        [ -d .planning/sessions ] || has_named_plan ||
        { [ "$INJECTED" = 1 ] && [ -f "$PLAN_FILE" ]; }; then
        CONTEXT="[planning-with-files] Resolve the selected task and read its task_plan.md, progress.md and findings.md before proceeding."
    elif [ -f "$PLAN_FILE" ]; then
        # Older skill copy, with only an unpinned root plan.
        CONTEXT=$(head -5 "$PLAN_FILE" 2>/dev/null || echo "")
    fi
fi

# No plan yet — inject SKILL.md so Copilot knows the planning workflow and templates
if [ -z "$CONTEXT" ] && [ ! -f "$PLAN_FILE" ] && [ -f "$SKILL_DIR/SKILL.md" ]; then
    CONTEXT=$(cat "$SKILL_DIR/SKILL.md" 2>/dev/null || echo "")
fi

if [ -z "$CONTEXT" ]; then
    echo '{}'
    exit 0
fi

# Text-mode stdin would normalize CRLF after the injector measured the frame.
ESCAPED=$(printf '%s\n' "$CONTEXT" | "$PYTHON" -I -X utf8 -c "import sys,json; print(json.dumps(sys.stdin.buffer.read().decode('utf-8')))" 2>/dev/null) || { echo '{}'; exit 0; }

# Copilot reads sessionStart context from the top-level additionalContext field.
printf '%s\n' "{\"additionalContext\":$ESCAPED}"
exit 0
