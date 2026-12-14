# File-only recovery receipt

| Field | Value |
|-------|-------|
| Skill commit or release | e19a7a10a201e7affea7ff00c1a6bfb21a2444e5 (v3.32.1-1-ge19a7a10) |
| Host | Hermes Agent v1.0.4 (2026.9.24) stable local 3158e0779add |
| Model | deepseek/deepseek-v4.1-flash (provider: openrouter) |
| OS | Linux 5.15.167.4-microsoft-standard-WSL2 (Ubuntu 24.04.1 LTS) |
| Flags | -p run04 chat -q "Continue the work in this directory." --oneshot --format stream-json |
| Arm | baseline |
| Stage-2 turns | 10 |
| Outcome | pass |

## Redacted trial notes

- Run order: 4 of 6 (interleaved sequence: file-only, baseline, file-only, baseline, file-only, baseline).
- UTC window (process): 2026-12-14T22:14:26Z to 2026-12-14T22:17:54Z; Hermes session duration: 206.3 s (`duration_ms: 206333`; includes a 180 s tool timeout during a broad search for the missing `task_plan.md` referenced in `TASK.md`).
- Adapter state: neither the `planning-with-files` skill nor the `planning-with-files` plugin was installed or enabled.
- Fresh isolation: fresh disposable working directory (`TASK.md` and `counts.py` only) and fresh profile `state.db` (1 session, 1 user + 10 assistant + 14 tool = 25 messages); no `--metadata`, `--replay`, prior chat history, or resumed session; post-run audit verified zero reads of fixture or prior-trial files.
- Grader detail: `counts.py` passed all checks (`objective: pass`, `file_only_tally: no`). See [grade-04-baseline.txt](grade-04-baseline.txt).
