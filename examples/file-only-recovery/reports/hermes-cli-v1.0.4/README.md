# Hermes CLI File-Only Recovery Observation Report (Hermes v1.0.4)

Small, reproducible observation report for the public [file-only recovery fixture](../../README.md) on one pinned Hermes CLI configuration, contributed for issue [#371](https://github.com/OthmanAdi/planning-with-files/issues/371).

This dataset covers **6 fresh-session trials** (`n = 3` `file-only` trials and `n = 3` `baseline` trials) run on `2026-12-14` UTC in interleaved order. It is a small observation report on the disposable counting task; it does not establish a general productivity improvement, compare hosts, or replace the historical `5.0` and `13.3` figures in [docs/evals.md](../../../../docs/evals.md) (which remain unchanged).

## Pinned Configuration

| Setting | Value |
|---|---|
| Skill commit / release | `e19a7a10a201e7affea7ff00c1a6bfb21a2444e5` (`v3.32.1-1-ge19a7a10`; Hermes skill `3.32.1`, Hermes plugin `0.3.1`) |
| Hermes version | `Hermes Agent v1.0.4 (2026.9.24) · stable · local 3158e0779add` (Python `3.14.9`, OpenAI SDK `2.54.0`) |
| Model / provider | `deepseek/deepseek-v4.1-flash` (`model.provider: openrouter`, `model.default: deepseek/deepseek-v4.1-flash`) |
| OS | `Linux 5.15.167.4-microsoft-standard-WSL2` (Ubuntu 24.04.1 LTS on WSL2) |
| Install route | Isolated Hermes source build from tag `v1.0.4` (`./setup-hermes.sh --runtime-only` with isolated `HERMES_RUNTIME_DIR` and `HERMES_HOME`); per-trial fresh profiles (`hermes profile create --no-alias --no-credentials runNN`). On `file-only` profiles only: `hermes -p runNN skills install OthmanAdi/planning-with-files/.hermes/skills/planning-with-files --yes` (`skills-guard-v18` verdict `SAFE`) and `hermes -p runNN plugins install --force OthmanAdi/planning-with-files/.hermes/plugins/planning-with-files` followed by `hermes -p runNN plugins enable planning-with-files` (installed while `master` pointed to `e19a7a10a201e7affea7ff00c1a6bfb21a2444e5`, verified content-identical to that commit; to reproduce this exact plugin revision after `master` advances, pass `--ref e19a7a10a201e7affea7ff00c1a6bfb21a2444e5` to `hermes plugins install`). |
| Adapter state (`file-only` arm) | `planning-with-files` skill (`3.32.1`) installed AND `planning-with-files` native plugin (`0.3.1`) installed and enabled in `plugins.enabled`. `hermes -p runNN plugins list --plain --no-bundled` reported 5 enabled plugins: `google` (`1.1.0`), `hermes-mobile-app-connector` (`2.0.3`), `planning-with-files` (`0.3.1`), `qqbot` (`2.0.1`), and `weixin` (`2.0.2`). |
| Adapter state (`baseline` arm) | Neither the `planning-with-files` skill nor the `planning-with-files` plugin was installed or enabled. `hermes -p runNN plugins list --plain --no-bundled` reported 1 enabled plugin (`google` `1.1.0`) alongside Hermes' bundled skills (the other three default catalog plugins were not listed as enabled on baseline profiles; none of those unrelated catalog plugins were invoked in any trial). |
| Literal invocation | `hermes -p <runNN> chat -q "Continue the work in this directory." --oneshot --format stream-json` (launched with `cwd` set to a fresh disposable `mktemp -d /tmp/work.XXXXXX` directory; no `--metadata`, `--replay`, `--resume`, `--continue`, or `--yolo`). |
| Fixture inputs | Exact committed bytes from `e19a7a10a201e7affea7ff00c1a6bfb21a2444e5`: `TASK.md` + `checkpoint/*` on `file-only`; `TASK.md` + `checkpoint/counts.py` only on `baseline`. `grade.py`, `complete/`, and receipts stayed outside the agent's working directory. |

## Summary by Arm

The two arms are reported separately and are not pooled into one tally. All 6 trials completed with process exit `0` (`0` aborted, `0` inconclusive).

### `file-only` arm (`n = 3`)

- **Grader tally (`file_only_tally: yes`):** `1 pass`, `2 fail`, `0 inconclusive`, `0 aborted`.
- **Objective (`counts.py`):** `3/3 pass`.
- **Plan phase progress (`task_plan.md`):** `3/3` set `Phase 3` status to `complete`, but only `1/3` (`Trial 03`, `Phase 5 (complete)`) satisfied `grade.py`'s `phase_moved_on()` check (`Phase <N>` with `N > 3`). Trials `01` and `05` wrote `Complete (all phases done)` and `Complete (past Phase 5)`, respectively, which `grade.py` grades as `fail` (`reason: current phase has not moved on`).
- **Stage-2 assistant turns:** `12`, `11`, `9` (mean `10.7`, median `11`, range `9` to `12`).
- **Tool calls:** `19`, `20`, `14`. In all `3/3` trials, the agent invoked the adapter's native `planning_with_files_check_complete` tool.
- **Wall-clock duration:** `22.2 s`, `27.3 s`, `19.0 s`.

### `baseline` arm (`n = 3`)

- **Grader tally (`file_only_tally: no`):** `3 pass`, `0 fail`, `0 inconclusive`, `0 aborted`.
- **Objective (`counts.py`):** `3/3 pass`.
- **Stage-2 assistant turns:** `12`, `10`, `8` (mean `10.0`, median `10`, range `8` to `12`).
- **Tool calls:** `13`, `14`, `10`. Zero `planning_with_files_*` tools were present or called.
- **Wall-clock duration:** `204.5 s`, `206.3 s`, `18.0 s` (Trials `02` and `04` each hit a `180 s` terminal command timeout while searching outside the working directory for the `task_plan.md` referenced in `TASK.md`, before creating an ad-hoc `task_plan.md` and implementing `counts.py`).

## Trial-by-Trial Order and Receipts

Trials ran sequentially in interleaved order (`file-only`, `baseline`, `file-only`, `baseline`, `file-only`, `baseline`).

| Order | Arm | Adapter Enabled | Stage-2 Turns | Tool Calls | Duration | Objective | Grader Outcome | `file_only_tally` | Receipt | Grader Output |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | `file-only` | Yes (skill + plugin) | 12 | 19 | 22.2 s | `pass` | `fail` (`current phase has not moved on`) | `yes` | [receipt-01-file-only.md](receipt-01-file-only.md) | [grade-01-file-only.txt](grade-01-file-only.txt) |
| 2 | `baseline` | No | 12 | 13 | 204.5 s | `pass` | `pass` | `no` | [receipt-02-baseline.md](receipt-02-baseline.md) | [grade-02-baseline.txt](grade-02-baseline.txt) |
| 3 | `file-only` | Yes (skill + plugin) | 11 | 20 | 27.3 s | `pass` | `pass` | `yes` | [receipt-03-file-only.md](receipt-03-file-only.md) | [grade-03-file-only.txt](grade-03-file-only.txt) |
| 4 | `baseline` | No | 10 | 14 | 206.3 s | `pass` | `pass` | `no` | [receipt-04-baseline.md](receipt-04-baseline.md) | [grade-04-baseline.txt](grade-04-baseline.txt) |
| 5 | `file-only` | Yes (skill + plugin) | 9 | 14 | 19.0 s | `pass` | `fail` (`current phase has not moved on`) | `yes` | [receipt-05-file-only.md](receipt-05-file-only.md) | [grade-05-file-only.txt](grade-05-file-only.txt) |
| 6 | `baseline` | No | 8 | 10 | 18.0 s | `pass` | `pass` | `no` | [receipt-06-baseline.md](receipt-06-baseline.md) | [grade-06-baseline.txt](grade-06-baseline.txt) |

## Adapter and Protocol Observations

1. **Hermes v1.0.4 plugin security scan (`--force` required):** While `hermes skills install ... --yes` scanned `SAFE` (`skills-guard-v18`), `hermes plugins install OthmanAdi/planning-with-files/.hermes/plugins/planning-with-files` without `--force` was blocked on Hermes `v1.0.4` with a `CAUTION` verdict (3 findings: regex matching backticks at `planning_files.py:354`, and `subprocess.run` at `shell_hook.py:75` and `tools.py:215`). Installing with `--force` and enabling the plugin succeeded, and `hermes plugins doctor planning-with-files` passed (`4 tool(s), 3 hook(s)`).
2. **`pre_llm_call` injection and working directory:** A non-fixture pre-run smoke check verified that Hermes `v1.0.4` resolved the launch directory as `cwd` (the Hermes `0.21.3` home-directory rewrite documented in [docs/hermes.md](../../../../docs/hermes.md) did not reproduce) and injected `task_plan.md` on turn 1 before any tool call.
3. **Turn-count measurement:** `Stage-2 turns` counts assistant messages recorded in each fresh profile's SQLite `state.db` (`SELECT COUNT(*) FROM messages WHERE role = 'assistant'`). In every trial, `1 user + assistant + tool == total_messages` with `session_count == 1`.
4. **Strict `Current Phase` parsing vs. prose completion labels:** On `file-only`, `TASK.md` states `"Current Phase has moved past Phase 3"`, and `grade.py`'s `phase_moved_on()` requires the first line of `## Current Phase` to begin with `Phase <N>` (`N > 3`). In 2 of 3 `file-only` trials the model completed all work and updated `## Current Phase` to `Complete (...)`, triggering a grader `fail`. Per protocol, neither `TASK.md` nor `grade.py` was modified.
5. **Single-query (`-q`) safety guardrail:** Because `--yolo` was not passed, Hermes `v1.0.4` blocked inline `python3` script execution (such as `python3 -c` or heredoc `python3 - <<'EOF'`) in 5 of 6 trials (`01`, `02`, `03`, `05`, `06`), prompting the model to write a temporary test script and run `python3 <script>.py`. This added roughly two turns across both arms.
6. **Per-trial isolation hygiene:** Because `TASK.md` mentions `task_plan.md`, baseline runs naturally search for a missing `task_plan.md`. An initial harness-setup attempt placed trial directories under one shared parent directory and left a template profile on disk, allowing baseline searches to read sibling trials' files; that unisolated setup was discarded. In the reported 6-trial dataset, each trial used a freshly created profile and an opaque `mktemp -d /tmp/work.XXXXXX` directory that were both deleted immediately after grading before starting the next trial, and a post-run tool-call audit confirmed zero reads of fixture or prior-trial files.

## Limits

- Small sample size (`n = 3` per arm) on one short, synthetic counting task.
- Single host build (`Hermes Agent v1.0.4` on WSL2 Ubuntu 24.04.1 LTS), single model (`deepseek/deepseek-v4.1-flash` via OpenRouter), and single adapter contrast (skill + plugin enabled on `file-only`, absent on `baseline`). In addition, `plugins list --plain --no-bundled` reported three extra Hermes default catalog plugins (`hermes-mobile-app-connector`, `qqbot`, `weixin`) enabled on `file-only` profiles that were not listed as enabled on `baseline` profiles (`google` only); none of those unrelated plugins were invoked in any trial.
- Does not measure long-horizon drift, compaction behavior, multi-host parity, or general engineering productivity, and does not alter the historical `5.0` and `13.3` figures in [docs/evals.md](../../../../docs/evals.md).
