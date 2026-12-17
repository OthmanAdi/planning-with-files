export const PKG_NAME = "planning-with-files";
export const CUSTOM_TYPE = "planning-with-files";

export const PLAN_DATA_BEGIN = "===BEGIN PLAN DATA===";
export const PLAN_DATA_END = "===END PLAN DATA===";

// Keep this reminder stable in cache-safe mode.
export const CACHE_SAFE_REMINDER =
	"[planning-with-files] Read task_plan.md for current phase and status. " +
	"Read findings.md for research context. Read progress.md for recent changes. " +
	"Continue from the current phase.";

// Keep this reminder stable in cache-safe mode.
export const PRE_TOOL_CACHE_SAFE_REMINDER =
	"[planning-with-files] Before tool use, read task_plan.md for the active phase and constraints.";

export const POST_WRITE_REMINDER =
	"[planning-with-files] Update progress.md with what you just did. Check off verified items in task_plan.md before marking the phase complete.";

export const TAMPERED_PREFIX = "[planning-with-files] [PLAN TAMPERED — injection blocked]";

export const AUTO_CONTINUE_LIMIT = 3;

export const DEFAULT_LOOP_INTERVAL_MS = 10 * 60 * 1000;
export const DEFAULT_LOOP_PROMPT =
	"Pass the selected plan's absolute path to the installed planning-with-files completion helper " +
	"(scripts/check-complete.sh or scripts/check-complete.ps1 -PlanFile). Stop if the selection is uncertain. " +
	"Continue only authorized work. Check off verified tasks and record new progress or blockers. " +
	"Leave files unchanged on an idle tick.";

export const DEFAULT_GOAL_CONDITION =
	"all phases in the selected task_plan.md are complete and the skill's completion helper reports ALL PHASES COMPLETE for that plan";
