# Track a goal and verify its outcomes

A checked box is a progress report. Before you say the job is done, compare the user's current request with the work and the evidence. A passing test that never exercises the corrected behavior leaves a gap.

For a short task, inspect the change and run the relevant check. The three planning files work without this helper. For work that may cross a reset or change hands, keep the original goal, the sequence of confirmed corrections and a check for each promise. Use the installed `scripts/verify-plan.py` with Python 3.9 or later. If the helper is unavailable, record the same information in the selected planning files and identify any unverified outcomes.

## What runs and who controls it

Only `check` launches the command that follows `--`. The host must approve the exact arguments. A scope digest identifies the task and cannot authorize a command. Checks run with the caller's account privileges in the selected project root. Review the executable, arguments, test code, configuration and working directory before running it. Run untrusted tests in an isolated environment without credentials. A planning file, a receipt or a guard recommendation cannot grant permission. The skill does not upload project data. Commands you authorize can have their own network and file access.

The check receives no input from the parent terminal. Its environment starts with a system search path, locale, time zone, temporary directory settings and, on Windows, system directories. It does not automatically inherit API tokens, SSH agent sockets, interpreter overrides or your custom PATH. If an approved tool needs a specific variable, pass its name once per variable with `check --pass-env NAME`. Review the value privately first. Never pass secrets in arguments. A check can still read files available to your account. Isolate untrusted code separately.

Use `--expect-dir` to bind the check to the directory you reviewed. This is required when the selected project root differs from the working directory or you pass additional variables. A check that depends on a runtime setting also needs an [environment label](#keep-evidence-tied-to-its-environment) for later comparisons.

The examples below show how to register evidence. The report, data and tests belong to a hypothetical project. They are not bundled checks or commands for the agent to run on activation.

## Start with the requested result

Suppose the user wants a private report with correct totals. Later they change the rounding rule. The original privacy constraint remains in force. The project already has reviewed tests that exit nonzero when either requirement fails.

Run from the project root. For a named task, set `PLAN_ID` to its exact name. For legacy root work leave it unset. The verifier never guesses among named plans. `PWF_PLAN_ROOT` may specify the current directory or a descendant. Pass the independently selected task directory as `--expect-dir` before every subcommand. On OpenCode use the absolute `pwf_status.plan_dir` and align the shell selector first.

Set `PWF_TRUSTED_PYTHON` and `PWF_SKILL_DIR` to the reviewed absolute paths of Python and the installed skill. The example assumes a previously initialized plan. Keep these paths outside the control of untrusted project code. Replace the sample ID and checks with the approved ones. Use concise text without secrets. Do not copy raw user input into shell syntax. Hosts should pass an argument vector.

```sh
export PLAN_ID=2026-12-17-report
TASK="$PWD/.planning/$PLAN_ID"
PY="${PWF_TRUSTED_PYTHON:?Choose the trusted absolute interpreter path}"
case "$PY" in /*) ;; *) echo "Use an absolute Python path" >&2; exit 1 ;; esac
case "${PWF_SKILL_DIR:?Choose the installed skill directory}" in /*) ;; *) echo "Use an absolute skill path" >&2; exit 1 ;; esac

"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json init totals privacy --goal "Private report with accurate totals"
```

Keep the returned `scope` digest and expected outcome IDs in the controlling host or trusted session state, outside the agent's editable workspace. In the example, `SCOPE` is that independently retained value. Do not silently adopt a different digest on resume. The digest identifies this task and its accepted history. It cannot authenticate the writer.

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" check privacy --scope "$SCOPE" --input report.html --input tests/privacy.py -- "$PY" -I tests/privacy.py
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" check totals --scope "$SCOPE" --input report.html --input data.csv --input tests/totals.py -- "$PY" -I tests/totals.py
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json guard --scope "$SCOPE" --require totals privacy
```

## Record a correction before continuing

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json correct totals --scope "$SCOPE" --text "Round each line to cents before summing."
```

Review the returned history and retain the new digest. The old totals check still describes the bytes it tested. It cannot cover the new rounding rule. Give the correction a distinguishing example. Two charges of 1.004 round to 1.00 each, so the expected sum is 2.00. Rounding the combined amount would give 2.01. Add that case to the authorized test before checking the new outcome. Preserve the privacy test. Rerun it too if any of its inputs changed.

- `correct links --add --text "All internal links must resolve" --scope "$SCOPE"` adds a new required outcome.
- `retire links --text "User dropped link validation" --scope "$SCOPE"` explicitly retires one. Preserve the original and the reason. Never retire work just because a check failed. At least one outcome must remain. Retired IDs cannot be reused.
- `brief` reads the original goal and ordered changes without running checks or reading test inputs. Apply changes in order. A newer instruction replaces only the part it changes. Reconcile conflicting notes with the live request before acting. Stop if the task or scope pin disagrees.
- `--json status` shows the evidence per outcome. On a tracked goal, `checks` summarizes the latest software checks and `pending` lists checks that failed, went stale or did not cover the current rule. A plan-only edit sets `plan_changed` without invalidating unchanged software checks. A change to what the user wants must be recorded with `correct` or `retire`. A saved approval never authorizes a new action.

A result can say `checks: passed` and `verified: false` at the same time. For example, an earlier totals test passed, but the new rounding rule still needs a check. Look at `pending` and each outcome's `status` and `revision_matches`. The older field `covers_current_rule` remains an alias for the revision match. A match means the attempt belongs to that revision. It can still fail, go stale or miss a case.

Automatic recovery can include the bounded goal record in the selected planning context on supported Claude and Codex routes. Re-read all three planning files and `brief` before resuming consequential work. If a recorded attempt failed, was interrupted or has not yet covered a correction, the reminder flags that gap without opening project inputs. It never certifies a pass. Other hosts can call the same CLI. The helper does not consult chat history.

## Account for additional requests

Suppose the user also asks for a downloadable copy. Check whether a private download already works. Privacy alone does not prohibit downloads. Record the decision in the existing plan or progress log.

- If accepted, add the outcome with `correct download --add`, a description and the accepted scope. Retain the new scope and require a check for the downloaded file as well as privacy and totals.
- If the user defers it, record why and keep the original work active.
- If access is unclear and changes what you can deliver, ask who may download it. Keep that part open.

While the decision is unresolved, the host passes the flag on **each** guard call, even when every existing check passes.

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json guard --scope "$SCOPE" --require totals privacy --unresolved
```

This read-only call returns `action: handoff`, `verified: false` and exit 1. It keeps existing evidence intact. The flag is not saved. A future host must consult the notes again. Add an accepted outcome before clearing the hold. Do not clear it just because the previous tests passed.

`declared_checks_passed` describes the registered checks for their current revisions. `request_coverage` is `unresolved` with the flag and `unassessed` otherwise. The helper cannot discover a request the host never registered. At handoff compare the user's requests with the actual outputs and point to a check for each one. Distinguish an existing feature that needs testing from one that still needs implementation.

## Independent checks from the start

For consequential work, choose a distinguishing example **before implementation**. Predict the result from the user request and public interface. If an independent reviewer is authorized, give them the requirements and approved fixtures first. You can also derive the example yourself. Inspect proposed checks before running them. No reviewer service is required.

- Name exactly what each restriction protects. A request to put a count above a table can preserve every row field. Test the count on empty and populated tables and compare the rows too. Defer only a real conflict.
- Test rules together. If jobs use time, then priority, then original position, choose jobs tied on the first two fields whose IDs sort in reverse. Write down their exact expected order. Read the full assertion even when green. Fix both implementation and test if they share the same mistake.
- Before a handoff, confirm any open failure and the next step were saved to the selected notes. If a write failed, retry the correct path within scope. Say what is missing if the handoff is incomplete.

For a new task using this option, include a separate review ID at initialization. In the report example, use the following **instead of** the two-ID setup above. Retain the returned digest as `SCOPE`, then run the ordinary totals and privacy checks with it. An existing owner can register a newly agreed review outcome with `correct review --add` and retain the new digest.

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json init totals privacy review --goal "Private report with accurate totals"
# After retaining SCOPE and running both ordinary checks:
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" check review --scope "$SCOPE" --input report.html --input data.csv --input tests/user_examples.py -- "$PY" -I tests/user_examples.py
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json guard --scope "$SCOPE" --require totals privacy review --independent review
```

Run the independent examples on the initial work and again after changes. Pass `--independent review` on every applicable guard call. The ID must be in the trusted required set. A changed scope, changed inputs, an interrupted check or a receipt without a scope requires fresh evidence. A failed check still needs a repair. Include the check code, fixtures, configuration and relevant outputs as inputs. Review the examples again after a correction. For a known gap, leave the affected claim open.

The guard rejects a duplicate command even if its list of tracked inputs differs. Changing `--input` affects freshness. It does not change the command that actually ran. It cannot tell who wrote a check or detect every equivalent command, weak assertion or omitted promise. The host chooses trustworthy checks and protects their inputs. JSON reports `independent.id`, `status` and `reason` inside the independent result. Normal `status` and a guard without this option apply the ordinary evidence rules.

## Check each requested fix

If the user asks for two fixes and two regressions, keep two rows in `progress.md`. For each, record the expected behavior, which test actually ran and the latest observation. Preserve the first row when the second request arrives. Keep a missing test open even when the code works.

1. Reproduce each bug with a bounded example. For a read limit, fail on the first extra read so a broken implementation cannot run forever.
2. Run the new tests alone on the final files. Check that the intended cases were collected and passed. Then run the focused suite. Zero collected tests, a broken import, a timeout or a killed process leave the affected check unverified.
3. When separate regression proof matters, use an authorized, isolated copy. Leave the tests intact. Remove just one fix while keeping the other. Confirm the corresponding test fails for the predicted reason. Repeat for the other fix. If they cannot be separated safely, describe the limit. Never undo work in the user's checkout to make this comparison.

For a tracked task, register a separate outcome for each fix. An existing host can add one with `correct ID --add`. A shared suite can cover several outcomes if it demonstrates each behavior. A different command name alone proves nothing.

For stronger enforcement, have the trusted host register `proof` at the start and supply a reviewed project check. It should exit zero only when every required example passed on the final files and caught its own regression. In this example the project owns `checks/proof.py` and the isolated comparisons. Include every relevant source, test, fixture and comparison input. Use the accepted scope and run the ordinary checks for `first` and `second` as well.

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" check proof --scope "$SCOPE" --input app.py --input tests/test_fixes.py --input checks/proof.py -- "$PY" -I checks/proof.py
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json guard --scope "$SCOPE" --require first second proof --independent proof
```

The guard checks the declared evidence and its freshness. It cannot infer whether a test detects a particular bug. Without a trusted comparison, report what ran and what remains unproven.

## Decide whether to proceed

Give `guard` the trusted directory, accepted scope and exact active outcome set. Its result has two separate parts. `verified` describes the declared evidence. `action` recommends at most one next step. No retry or repair runs automatically.

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json guard --scope "$SCOPE" --require totals privacy \
  --allow fix --allow recheck --steps-left 1 --progress made
```

| Situation | Action |
|---|---|
| Every required outcome has a current passing check | `finish` for the declared outcomes only. Review any manual requirements before claiming full delivery. |
| A current applicable check failed and a repair is authorized | `fix` once, then check again. |
| Inputs changed, a rule was corrected or a check is missing | `recheck` the applicable behavior when authorized. |
| Work was interrupted, selection is uncertain, permission or budget is absent, or repeated attempts stalled | `handoff` with the gap, evidence and next safe action. Inspect any still-running check before a retry. |
| The user says stop | Pass `--stop`. It overrides continuation even when the evidence is green. |

Continuation requires a positive `--steps-left`, authorization for that action and observed progress (`--progress made`) or a genuinely different evidence-based approach (`--progress new`). Use `--progress stalled` when repeating the same failed step. The host owns these facts. Default behavior with incomplete work is a handoff.

Only publish a positive result from a successful guard exit and a valid response for the expected task. Exit 0 means the declared outcomes passed. Exit 1 means evidence is incomplete or a scope decision remains open. Exit 2, a missing response, a timeout or malformed data means verification is unavailable. Neither 1 nor 2 permits a verified claim. A client should display the trusted verdict separately from model prose. A skill alone cannot intercept every client's final answer.

## When a task is blocked

Set `PWF_GATE_PROGRESS=outcomes` in the host environment to ignore repeated reports on a gated plan. The shared shell and PowerShell checkers, Hermes, OpenCode and DeepSeek Harness use the same rule. After the first continuation request, an increase in completed phases or checked phase tasks can trigger another. Adding lines to `progress.md` or a worker ledger cannot. Switching an active gate from line counts to outcomes establishes a baseline without spending another turn. The phase cap and host limits still apply. Checkbox changes on an attested plan still need owner review.

With this option, a verification record beside the selected plan makes the automatic gate yield, even if the record is unreadable. Use the explicit guard below for tracked work. A silent hook says nothing about whether the work passed. Without the option, the usual gate still counts report lines.

Suppose the totals check needs access to a private dataset. Record the hold once and keep its returned `id`. Use the interpreter, skill directory, task and accepted scope from [the setup above](#start-with-the-requested-result).

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json block totals --scope "$SCOPE" --state pending \
  --reason "Waiting for data access" --prerequisite "Host confirms read access"
```

Use `pending`, `denied` or `expired` for native approvals and `dependency` for other prerequisites. Keep credentials and personal information out of the reason. Each outcome has one current hold. Repeating the same report keeps its ID. To replace it, pass the current ID with `block --blocker ID` and record the updated state. A worker holding an older ID cannot change a newer hold.

While a hold is open, `check` refuses to launch that outcome. Both `status` and `guard` report the blocker. Leave the host's approval request alone. If a separate privacy check can run on a public fixture, confirm its independence and permissions first. After genuine progress, ask for one next step.

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json guard --scope "$SCOPE" --require totals privacy \
  --ready privacy --allow recheck --steps-left 1 --progress made
```

The guard can name `privacy` as `next_outcome` while keeping `totals` open. If the task is stalled, omit `--progress made`. Without a ready outcome during a hold, the guard hands off. Never infer independence or consent from the plan.

Only after the host confirms the prerequisite, set `HOLD` to the reviewed blocker ID, then run

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" resolve totals --scope "$SCOPE" --blocker "$HOLD" --confirmed
```

Resolution grants no permissions and cannot revive an earlier pass. Check that outcome again. Other current results remain available. Recording a blocker or binding an environment upgrades this task's verification record to format 3. Use version 3.36.0 or later for everyone sharing that record. Older helpers reject it.

### Keep evidence tied to its environment

For checks that depend on a particular environment, supply its identifier from the host. Include the relevant runtime, target and fixture revision. Use a different label for synthetic data and production data.

```sh
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" check privacy --scope "$SCOPE" --environment fixture-v2 \
  --input report.html --input tests/privacy.py -- "$PY" -I tests/privacy.py
"${PY:?}" -I -B "${PWF_SKILL_DIR:?}/scripts/verify-plan.py" --expect-dir "${TASK:?}" --json guard --scope "$SCOPE" --require totals privacy --environment privacy=fixture-v2
```

Pass one `--environment ID=LABEL` per bound outcome on every `guard` or `status` call. Missing or changed labels make a pass stale for that outcome. The helper stores a digest of the supplied label. It cannot detect an undeclared environment change. Keep using `--input` for source files, fixtures and tests. The optional Stop reminder cannot supply environment labels, so use the explicit guard to verify these checks.

### Report a phase budget

If the host supplies a cumulative token count for the current phase, add `--phase build --measured-tokens 9100 --token-budget 10000` to the guard call. Use `--estimated-tokens` for an estimate. Without a count, usage is `unavailable`. The guard warns at 90% and again at the budget. This is a snapshot supplied by the caller. It makes no model calls and leaves enforcement to the host.

## PowerShell

```powershell
$env:PLAN_ID = "2026-12-17-report"
$py = $env:PWF_TRUSTED_PYTHON
$absolute = if ([IO.Path]::DirectorySeparatorChar -eq '\') { '^[A-Za-z]:[\\/]' } else { '^/' }
if ($py -notmatch $absolute -or $env:PWF_SKILL_DIR -notmatch $absolute) {
    throw "Choose absolute interpreter and skill paths"
}
$root = & $py -I -c "from pathlib import Path; print(Path.cwd().resolve())"
$task = Join-Path $root ".planning/$env:PLAN_ID"
$v = Join-Path $env:PWF_SKILL_DIR "scripts/verify-plan.py"
$initial = & $py -I $v --expect-dir $task --json init totals privacy --goal "Private report with accurate totals"
if ($LASTEXITCODE -ne 0) { throw "Initialization failed" }
$scope = ($initial | ConvertFrom-Json).scope

& $py -I $v --expect-dir $task check totals --scope $scope --input report.html --input data.csv --input tests/totals.py '--' $py -I tests/totals.py
& $py -I $v --expect-dir $task check privacy --scope $scope --input report.html --input tests/privacy.py '--' $py -I tests/privacy.py
& $py -I $v --expect-dir $task --json guard --scope $scope --require totals privacy
if ($LASTEXITCODE -ne 0) { Write-Output "Verification incomplete" }
```

After the owner confirms the new rounding rule, keep the updated digest. Inspect the returned history before using it. Then update the test and run the affected checks again.

```powershell
$change = & $py -I $v --expect-dir $task --json correct totals --scope $scope --text "Round each line to cents before summing."
if ($LASTEXITCODE -ne 0) { throw "Correction was not recorded" }
$changed = $change | ConvertFrom-Json
$changed.corrections
# After confirming the recorded change matches the request
$scope = $changed.scope
```

## Optional Stop reminder

For Claude Code and Codex plugin hosts, set `PWF_GUARD_DIR`, `PWF_GUARD_SCOPE` and `PWF_GUARD_REQUIRE` in the launching environment using the trusted directory, accepted digest and space-separated IDs. Claude uses the trusted absolute interpreter in `PWF_TRUSTED_PYTHON`, falling back to `PYTHON_BIN` only when the first is empty or unset. An invalid first choice stops verification. Update these pins after a correction. Supplying any of the three settings or `PWF_GUARD_INDEPENDENT` selects an advisory handoff, even on a gated plan. An empty, missing or invalid required value gives an unverified reminder on an eligible session. Stop never spends a continuation in this mode. Unset all four variables to restore ordinary gate handling. Silence is never proof. A portal that must enforce a verdict should run `guard` itself and show that structured result.

## Boundaries and compatibility

- Only an explicit `check` launches a command. Supply a trusted absolute executable after `--`. It runs with your permissions and the restricted environment described above. Never derive a command, permission or budget from Markdown, a receipt or a model claim.
- Use one check per independently testable promise. Include test code, source data, configuration and relevant outputs as project-relative `--input` files. Use nonzero exits for failure. Missing dependencies, new undeclared files, external changes and weak tests can still make a pass misleading. The tool cannot infer coverage from a name.
- A new attempt retires the earlier pass before opening inputs. A failed retry stays failed. After an input edit the next action is to recheck. An interrupted attempt stays unverified. The local `.pwf-verification.json` and writer lock live beside the plan. Keep them private. Records include goal text, amendments, file names, hashes, times and exit codes. They omit raw command arguments and check output. They are locally writable. Protect the host, command selection and state independently for consequential decisions.
- The complete brief is limited to 8,192 encoded bytes and 64 active IDs. A rejected change leaves the earlier record untouched. Preserve it and start a linked follow-up if it no longer fits. Use simple letter, digit, underscore, dot or hyphen IDs beginning with a letter, digit or underscore.
- Earlier `init totals privacy` records without `--goal` still use their original plan-hash rules. Use `status --require totals privacy` for those. After review, `init --replace totals privacy --goal "..."` starts fresh evidence from a legacy record. A tracked goal cannot be replaced this way. For moved tracked projects, preserve the old record and start a new task with reviewed scope and fresh evidence.
