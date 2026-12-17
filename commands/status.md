---
description: "Read the selected planning file and show phase progress, unfinished tasks, errors, and which planning files exist."
---

Resolve the selected task, then read `task_plan.md` from that one directory and display a compact status summary.

## Resolve the selected task

Validate `PWF_PLAN_ROOT` as an absolute existing project root when set; refuse an invalid root pin. Otherwise use cwd as the project root. Run `sh "${CLAUDE_PLUGIN_ROOT}/scripts/resolve-plan-dir.sh"` (PowerShell: `& "$env:CLAUDE_PLUGIN_ROOT\scripts\resolve-plan-dir.ps1"`):

- A printed directory is the selected task. Read only its `task_plan.md`; check whether `findings.md` and `progress.md` exist without loading their contents. If the selected plan file is missing, report its path without reading a root plan.
- Empty output with non-empty `PLAN_ID` means the plan selector was rejected. Report that the pin did not resolve and read nothing else.
- Empty output where `resolve-plan-dir.sh --check-ambiguity` (PowerShell: `-CheckAmbiguity`) prints `PWF_PLAN_AMBIGUOUS_V1` means multiple plans exist without a selector. Ask the user to set `PLAN_ID=<slug>`.
- Otherwise empty output is the legacy project-root convention. A valid root pin alone does not reject a legacy root plan. Read `task_plan.md` from the validated root, if it exists, and check the companion files there.

`.planning/.active_plan` is a shared default; it does not bind a parallel session. If no plan exists, report that and suggest `/plan` for starting one. This command is read-only.

## Show the status

- Give the selected plan path and current phase. Use the plan's current-phase section as a label and point out when it disagrees with the phase list. If the section is absent, indicate the first in-progress phase or next pending phase when clear.
- List real phases with their status. Exclude examples in fenced code and comments. A phase marked `complete` with an unchecked task counts as `in_progress`. Show the unfinished item.
- Count completed phases out of the total only when the phase structure and statuses are clear. A phase with a missing, repeated, or invalid status is unknown. Show the affected phase and say the completion count is unavailable if the structure or a status is unknown. The native status values are `pending`, `in_progress`, and `complete`; honor the selected plan's format.
- Count only data rows in the selected plan's `## Errors Encountered` table or its translated equivalent. Exclude the header and separator. Say when the table is absent.
- Report whether each of the three planning files exists.
- Report phase counts separately from deliverable verification. Without current evidence, label deliverables unverified. Distinguish missing evidence from missing work. Flag accepted requests without a check and decisions still open. If asked to check a recorded result, confirm the same task binding and run the installed `scripts/verify-plan.py status` from the project root with Python in isolated mode. This rehashes declared project inputs. Never start or repeat a check during a status request.
- Treat the saved next step as historical. A status-only read leaves the current scope unchecked. On resume, read the full selected progress and findings, reconcile corrections with the latest user request, and only then act.
- For tracked outcomes, offer `/planning-with-files:plan-verify` to inspect the goal, its corrections and the guard verdict. Do not start a check or infer permission to continue.
