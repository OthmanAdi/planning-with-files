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
- Claude needs an absolute `PWF_TRUSTED_PYTHON` or `PYTHON_BIN` for this check. Codex reuses the interpreter running its hook. Both use the installed verifier. Keep the plugin and interpreter outside untrusted project control.
- An unset or empty guard variable leaves the existing Stop behavior in place, including any opted-in phase gate. `PLANNING_DISABLED=1` disables the hooks. When session isolation is active, only attached native sessions receive the check.

## Interpret the result

The adapter calls `guard --stop` with the three host values. It allows up to five seconds for the verifier to check the selected plan, scope, outcome set and current input hashes. A current pass stays quiet. Missing, failed or stale evidence, an ambiguous selection, or an unavailable verifier produces one fixed advisory.

> [planning-with-files] Tracked goal unverified. Review the current scope and check results before claiming completion.

For details, run the installed helper directly with the retained values. In the guide's shell example, `V` points to the installed `verify-plan.py`.

```sh
"$PY" -I -B "$V" --json --expect-dir "$PWF_GUARD_DIR" guard \
  --scope "$PWF_GUARD_SCOPE" --require totals privacy --stop
```

With `--stop`, the action is always `handoff`. Check the exit code and `verified` separately. A pass covers the declared checks and inputs only. Silence alone proves nothing because the host may skip a hook or suppress its output. This advisory cannot filter model prose or authenticate a locally writable record.
