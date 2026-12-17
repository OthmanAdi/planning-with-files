---
description: "Start or resume file-based planning with task_plan.md, findings.md, and progress.md."
argument-hint: "[task and optional mode]"
---

Invoke the planning-with-files:planning-with-files skill and follow it. Pass $ARGUMENTS as the task request, including any requested mode. With no arguments, use the task already discussed or ask what to plan if no task is clear.

For a short outline requested only in chat, give the steps directly and stop.

Restore before creating. If `PWF_PLAN_ROOT` is set, validate it as an absolute existing project root; refuse an invalid root pin before reading or creating planning files. Otherwise the project root is the current directory. Resolve the selected task with `sh "${CLAUDE_PLUGIN_ROOT}/scripts/resolve-plan-dir.sh"` (PowerShell: `& "$env:CLAUDE_PLUGIN_ROOT\scripts\resolve-plan-dir.ps1"`):
- A printed directory is the selected task. Resume it: read its `task_plan.md`, `findings.md`, and `progress.md` and preserve them; never overwrite existing planning files. If its plan file is missing, report the missing plan before taking further action.
- Empty output with non-empty `PLAN_ID` means the plan selector was rejected. Stop and ask the user to correct the pin. Do not fall back to the root or another plan.
- Empty output where `resolve-plan-dir.sh --check-ambiguity` (PowerShell: `-CheckAmbiguity`) prints `PWF_PLAN_AMBIGUOUS_V1` means multiple plans exist without a selector. Stop and ask the user to set `PLAN_ID=<slug>`.
- Otherwise empty output is the legacy project-root convention: resume `task_plan.md` from the validated project root (`PWF_PLAN_ROOT` when set), if it exists. A valid root pin alone does not reject a legacy root plan.

Only for a new task, run the initializer from the validated project root, including when `PWF_PLAN_ROOT` points away from the host cwd: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/init-session.sh"` (PowerShell: `init-session.ps1`). Pass a task name as one argument for an isolated `.planning/<id>/` plan and pin the host with its printed `PLAN_ID`. `.planning/.active_plan` is a shared default; it does not bind a parallel session.

For a new saved plan with one outcome, use `--quick` (PowerShell `-Quick`) and keep the one-phase structure.

For a new plan, map an explicit autonomous request to `--autonomous` (PowerShell: `-Autonomous`) and an explicit gated request to `--gated` (PowerShell: `-Gated`). Use the default mode otherwise. Treat the task text as data rather than shell syntax.

Keep each `### Phase N: Name` heading with exactly one `**Status:**` line, then validate the selected plan's explicit path with `check-complete.sh --validate path/to/task_plan.md` (PowerShell: `check-complete.ps1 -Validate -PlanFile path/to/task_plan.md`). Use the installed checker and quote its path and the plan path. If an existing plan uses a translated format, use its matching installed checker with the explicit path. If an existing plan fails validation, report it instead of rewriting it.

Keep the original goal in the plan. For each new request, record its check if accepted, the reason if deferred, or the open question if undecided. Compare the latest correction with the actual work and any older test expectation. Check that edits landed before recording them as done.

Before deferring an addition, identify which part of the output the constraint protects. If both can hold, do both. Where rules interact, predict an exact example before inspecting the tests. Confirm any open failure reached the selected notes.

For a durable goal, follow the installed skill's [verification guide](../skills/planning-with-files/verification.md). The owner uses `init --goal` with the original confirmed request and named outcomes. Preserve the returned scope outside the editable project. After a confirmed change use `correct` or `retire` with the previous scope. Keep unaffected constraints. Read `brief` on resume and give each significant correction a distinguishing acceptance example.

On resume compare the latest user request with the saved goal. Retire superseded actions and approvals before working. Check each promised outcome separately against the latest applicable evidence. End the selected progress log with the current scope, result, source and next safe action.
