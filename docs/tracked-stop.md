# Check a tracked goal at Stop

The Claude Code and Codex plugin Stop hooks can warn you when a tracked goal lacks current evidence. This is optional. The hook always allows Stop in this mode, even if a plan has `autonomous gate` enabled. It never requests another turn, changes gate counters, runs a test or executes text from the project.

## Enable it for one task

Follow the [verification guide](../skills/planning-with-files/verification.md) to record the goal and its checks. Keep the approved scope digest, expected task directory and outcome IDs in trusted host state outside the project. Set all three variables in the environment of the process that launches the plugin. A child shell cannot change its parent's environment.

For the guide's report example, `SCOPE` holds the independently retained digest and `PY` is the absolute path to a trusted Python 3.9+ interpreter. Run from the project root.

```sh
export PLAN_ID=2026-12-17-report
export PWF_GUARD_DIR="$PWD/.planning/$PLAN_ID"
export PWF_GUARD_SCOPE="$SCOPE"
export PWF_GUARD_REQUIRE="totals privacy"
export PWF_TRUSTED_PYTHON="$PY"
```

In PowerShell, use the same values in the launching session.

```powershell
$env:PLAN_ID = "2026-12-17-report"
$env:PWF_GUARD_DIR = Join-Path (Get-Location) ".planning/$env:PLAN_ID"
$env:PWF_GUARD_SCOPE = $scope
$env:PWF_GUARD_REQUIRE = "totals privacy"
$env:PWF_TRUSTED_PYTHON = $py
```

- For a root plan, leave `PLAN_ID` unset and use the absolute project directory. For a named plan, select the exact `PLAN_ID`. A shared pointer or a recently edited plan cannot select a task for the verifier. If using `PWF_PLAN_ROOT`, base the task path on that project.
- Supply a lowercase, 64-character SHA-256 digest and exactly the required IDs separated by single spaces. After a confirmed correction, review the new history and update the host's scope and required IDs. Never refresh them automatically from the editable record.
- Claude uses an absolute `PWF_TRUSTED_PYTHON`, then `PYTHON_BIN` only if the first is empty or unset. A configured but invalid interpreter fails the check. Codex reuses the interpreter running its hook. Both use the installed verifier. Keep the plugin and interpreter outside untrusted project control.
- Supplying any one of the four verification settings selects a read-only handoff. Missing or empty required values produce an unverified reminder on an eligible session. Unset all four variables to restore the normal Stop behavior, including the project or plan gate. `PLANNING_DISABLED=1` disables the hooks. When session isolation is active, only attached native sessions receive the check.
- If Claude cannot establish session eligibility because a trusted interpreter is unavailable, the reminder stays silent when a project root is pinned, session isolation is active or subagents must be skipped. This still ends the turn without requesting continuation. Run the explicit guard to check the outcome.

## Require a separate review at Stop

If you registered the guide's `review` outcome, retain the scope digest for that three-outcome task and use these host settings alongside the directory and interpreter above.

```sh
export PWF_GUARD_SCOPE="$SCOPE"
export PWF_GUARD_REQUIRE="totals privacy review"
export PWF_GUARD_INDEPENDENT="review"
```

In PowerShell, set `$env:PWF_GUARD_INDEPENDENT = "review"` and include `review` in `$env:PWF_GUARD_REQUIRE` with the matching scope digest.

Both adapters pass `--independent review` to the guard. Use one exact ID from the required set. A blank or unknown ID, a missing pin or a verifier that cannot confirm this check produces the advisory below. Unset the optional variable to return to ordinary behavior.

Rerun the designated check after any accepted scope change, even a correction to another outcome. The guard rejects the same command as another check, even if the tracked input paths differ. You choose the reviewer and decide whether the check covers the request. The hook cannot establish who wrote it.

## Interpret the result

The adapter calls `guard --stop` with the three host values. It allows up to five seconds for the verifier to check the selected plan, scope, outcome set and current input hashes. A current pass stays quiet. Missing, failed or stale evidence, an ambiguous selection, or an unavailable verifier produces one fixed advisory.

> [planning-with-files] Tracked goal unverified. Review the current scope and check results before claiming completion.

For details, run the installed helper directly with the retained values. Use the command matching your task.

```sh
# Two required checks
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --json --expect-dir "$PWF_GUARD_DIR" guard \
  --scope "$PWF_GUARD_SCOPE" --require totals privacy --stop

# Three required checks including review
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --json --expect-dir "$PWF_GUARD_DIR" guard \
  --scope "$PWF_GUARD_SCOPE" --require totals privacy review --independent review --stop
```

With `--stop`, the action is always `handoff`. Check the exit code and `verified` separately. A pass covers the declared checks and inputs only. Silence alone proves nothing because the host may skip a hook or suppress its output. This advisory cannot filter model prose or authenticate a locally writable record.
