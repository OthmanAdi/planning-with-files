#!/bin/bash
# planning-with-files: Post-tool-use hook for Codex

# issue #195: per-invocation opt-out for one-shot/CI sessions.
[ "${PLANNING_DISABLED:-}" = "1" ] && exit 0

HOOK_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd)" || exit 0
# A refused session may get an explanation at prompt time. Never relay that
# output here. Only the explicit decision for an admitted plan emits a nudge.
decision=$(sh "$HOOK_DIR/user-prompt-submit.sh" --claim-turn-marker 2>/dev/null) || exit 0
[ "$decision" = PWF_EMIT_NUDGE_V1 ] || exit 0

echo "[planning-with-files] Update progress.md with what you just did. Check off verified items in task_plan.md before marking the phase complete."
exit 0
