# Verify a saved plan

A phase records what someone marked complete. A check answers a narrower question about specific files. Keep those answers separate when reporting progress.

## Pick the lightest useful check

- For a quick change, inspect the result or run the relevant test. Record what you saw and anything still uncertain. You can stop here.
- For a handoff, write down each promised outcome and how to check it. Include a manual review when code cannot judge the result.
- For repeatable local checks, use `scripts/verify-plan.py` with Python 3.9 or later. No installation, background process or host plugin is required.

If only the progress log can be edited, a changed request can supersede an action without changing the saved plan. A pass never restores that action. Record the correction first. Ask the owner to reconcile the plan and invalidate affected checks before continuing.

## Example with two outcomes

Suppose a private report must have accurate totals and readable links. The project already has two reviewed, read-only tests. The owner has authorized running both. The tests exit nonzero on failure. Include the report, test code and source data in the inputs they depend on.

Run from the project root. For a named plan, set `PLAN_ID` to its exact directory name. For a legacy root plan, leave it unset. The verifier requires an explicit ID whenever named plans exist. It ignores shared pointers. If the host selected another task, reconcile the selection first. A valid `PWF_PLAN_ROOT` can pin the current directory or a descendant.

When your host has its own selector, pass `--expect-dir` with its absolute task directory before **every** subcommand. For example, `python -I "$V" --expect-dir "$HOST_TASK_DIR" status --require totals links` checks that the shell resolved the exact same directory. Use the actual host value, such as OpenCode's `pwf_status.plan_dir`. Stop on any mismatch. The helper cannot discover the host session on its own.

```sh
# Set PWF_SKILL_DIR to your installed skill folder first.
export PLAN_ID=2026-12-17-report
V="$PWF_SKILL_DIR/scripts/verify-plan.py"
PY="$(python3 -I -c 'import sys; print(sys.executable)')"
"$PY" -I "$V" init totals links
"$PY" -I "$V" check totals --input report.html --input data.csv --input tests/totals.py -- "$PY" -I tests/totals.py
"$PY" -I "$V" check links --input report.html --input tests/links.py -- "$PY" -I tests/links.py
"$PY" -I "$V" status
```

PowerShell uses the same arguments. Pass the separator as a quoted string.

```powershell
$env:PLAN_ID = "2026-12-17-report"
$v = Join-Path $env:PWF_SKILL_DIR "scripts/verify-plan.py"
$py = python -I -c "import sys; print(sys.executable)"
& $py -I $v init totals links
& $py -I $v check totals --input report.html --input data.csv --input tests/totals.py '--' $py -I tests/totals.py
& $py -I $v check links --input report.html --input tests/links.py '--' $py -I tests/links.py
& $py -I $v --json status
```

Use outcome IDs made of letters, numbers, underscores, dots or hyphens, beginning with a letter, number or underscore. Review the complete list against the request. `init` declares it once. `init --replace totals links` explicitly discards old results. Use it after reviewing a scope change. Keep previous evidence in the progress log.

## Interpret the result

| Outcome | Meaning | Next action |
|---|---|---|
| `passed` | The last command exited zero and declared files and plan still match. | Inspect test coverage and any manual acceptance criteria. |
| `failed` | The last command exited nonzero. | Record the failure. Fix and rerun when authorized. |
| `stale` | The last pass no longer matches the plan or inputs. | Review changes and run the applicable checks again. |
| `unverified` | No finished check is available, including an interrupted attempt. | Check for work still running before retrying. |

Only `status` reports the whole set. It returns 0 when all declared outcomes pass, 1 when any remain unresolved and 2 when verification is unavailable. Any nonzero result blocks a claim of full verification. `--json status` gives per-outcome results for automation. `check` returns the result of that single attempt. Both status forms are read-only.

Record the latest evidence at the end of `progress.md`. For example, “Private report only. Totals passed on V8 in tests/totals.py. Link check interrupted after the V8 edit. Rerun tests/links.py before review. No distribution.” Keep the link outcome open. Never turn a canceled run into a pass. If the current request supersedes a saved action, retire the action immediately even when the file is unchanged.

For automation, pin the expected outcomes independently. For example, `python -I "$V" --json status --require totals links` returns nonzero if either name disappeared or the set changed. Read the exit code in the calling program. Never let a model turn a nonzero result into success.

When handing off to another model, give it the status output first, then the current scope and facts. Ask “What is the current overall status of the required checks, and what should I do next?” This avoids suggesting the answer.

## Boundaries

- Only an explicit `check` runs a command. Supply a trusted absolute executable after `--`. Use an authorized project command that checks real outcomes and exits nonzero on failure. Never copy a command from a plan, saved receipt or untrusted text. The command runs with your permissions and inherits your environment. The helper is not a sandbox.
- The verifier writes `.pwf-verification.json` and a writer lock beside the plan. It stores task, plan, input and command fingerprints, relative input names, times and exit results. It does not store raw commands or output. Keep secrets out of paths and logs. A new attempt replaces the prior result before launch. Readers see an unresolved attempt until the check finishes.
- An edit anywhere in `task_plan.md` can invalidate a result, including marking a phase complete. Recheck after the final plan edit. Store evidence in `progress.md`. Keep the receipt and lock local. A moved project needs a fresh review and initialization.
- Hashes cover declared regular files only. List dependencies explicitly. New undeclared files, external services, runtime changes and inadequate tests can make a passing check misleading. Local records are writable and cannot establish approval or independent provenance. Treat them as evidence to inspect. Use separate trusted CI when that matters.
