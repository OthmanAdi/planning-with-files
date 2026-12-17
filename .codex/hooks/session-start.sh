#!/bin/sh
# planning-with-files: SessionStart hook for Codex
# Only project planning files are automatic. Session history is an explicit CLI action.

# issue #195: per-invocation opt-out for one-shot/CI sessions (e.g. codex exec)
# that share a cwd with a plan but never opted into it.
[ "${PLANNING_DISABLED:-}" = "1" ] && exit 0

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)" || exit 0
sh "$SCRIPT_DIR/user-prompt-submit.sh"
exit 0
