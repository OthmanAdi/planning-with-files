---
description: Start planning-with-files (task_plan.md, findings.md, progress.md); flags --gated, --autonomous, --template analytics, then an optional plan name
---
Start the planning-with-files workflow for this project.

Arguments given: "$ARGUMENTS"

1. For a resume, call `pwf_status` and reuse the assigned plan. For new work, call `pwf_init`. Map `--gated` to mode "gated", `--autonomous` to mode "autonomous" and `--template analytics` to template "analytics". The remaining words form the plan name. A named plan updates the shared pointer. An unnamed plan uses the project root.
2. Initialization leaves any session selection in place. If `pwf_select` is available, pass the intended plan's `selector` as `plan_id` (the named ID or `.` for the project root). Call `pwf_status` and confirm `plan_dir` matches the task before any project file access. If the selection is missing, ambiguous or different, stop and resolve it. Report any required missing digest or attestation mismatch before relying on the plan.
3. Read `task_plan.md`, `findings.md` and `progress.md` in that directory. Shell helpers do not inherit an OpenCode selection. Use explicit paths or confirm the helper resolves the same directory first.
4. Follow the planning-with-files skill. Preserve existing progress. Record the current goal, latest result and next step. Check each item after verifying its result. Mark a phase complete only once its work is verified and no open items remain.
