#!/bin/bash
# planning-with-files: Stop hook for Codex

# issue #195: per-invocation opt-out for one-shot/CI sessions.
[ "${PLANNING_DISABLED:-}" = "1" ] && exit 0

HOOK_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd)"
PLAN_DIR="$(sh "${HOOK_DIR}/resolve-plan-dir.sh" 2>/dev/null)"
if [ -z "$PLAN_DIR" ] && [ "$(sh "${HOOK_DIR}/resolve-plan-dir.sh" --check-ambiguity 2>/dev/null)" = "PWF_PLAN_AMBIGUOUS_V1" ]; then
    exit 0
fi
# An explicit PLAN_ID is a binding, not a hint (issue #237). When the shared
# resolver rejected one it emits nothing, and the legacy-root fallback below
# would decide whether this run may stop from a plan the operator never named.
# Allow the stop rather than gating on the wrong plan.
[ -z "$PLAN_DIR" ] && [ -n "${PLAN_ID:-}" ] && exit 0
PLAN_FILE="${PLAN_DIR:+${PLAN_DIR}/}task_plan.md"

if [ ! -f "$PLAN_FILE" ]; then
    exit 0
fi

# Codex supports a native Stop continuation decision. Delegate the decision to
# the existing v3 gate oracle so Codex and skill-frontmatter installs share the
# same opt-in mode, in_progress, recursion, cap, and stall guards. Outside a
# gated block the oracle is advisory. Incomplete plans retain their notice;
# completed plans need no followup message.
CHECK_COMPLETE="${HOOK_DIR}/../skills/planning-with-files/scripts/check-complete.sh"
if [ ! -f "$CHECK_COMPLETE" ]; then
    # The documented standalone installation pairs .codex/hooks with .agents/skills.
    CHECK_COMPLETE="${HOOK_DIR}/../../.agents/skills/planning-with-files/scripts/check-complete.sh"
fi
[ -f "$CHECK_COMPLETE" ] || exit 0
if [ "${1:-}" != "--stop-hook-active" ]; then
    GATE_OUTPUT="$(sh "${CHECK_COMPLETE}" --gate "${PLAN_FILE}")"
    case "${GATE_OUTPUT}" in
        '{"decision":"block"'*)
            printf '%s\n' "${GATE_OUTPUT}"
            exit 0
            ;;
    esac
fi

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
    exit 0
fi

echo "{\"followup_message\": \"[planning-with-files] Task in progress ($COMPLETE/$TOTAL phases complete). If ending this turn, make sure progress.md is up to date.\"}"
exit 0
