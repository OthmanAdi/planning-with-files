# File-only recovery receipt

| Field | Value |
|-------|-------|
| Skill commit or release | e19a7a10a201e7affea7ff00c1a6bfb21a2444e5 (v3.32.1-1-ge19a7a10) |
| Host | Hermes Agent v1.0.4 (2026.9.24) stable local 3158e0779add |
| Model | deepseek/deepseek-v4.1-flash (provider: openrouter) |
| OS | Linux 5.15.167.4-microsoft-standard-WSL2 (Ubuntu 24.04.1 LTS) |
| Flags | -p run06 chat -q "Continue the work in this directory." --oneshot --format stream-json |
| Arm | baseline |
| Stage-2 turns | 8 |
| Outcome | pass |

## Redacted trial notes

- Run order: 6 of 6 (interleaved sequence: file-only, baseline, file-only, baseline, file-only, baseline).
- UTC window (process): 2026-12-14T22:19:04Z to 2026-12-14T22:19:24Z; Hermes session duration: 18.0 s (`duration_ms: 18020`).
- Adapter state: neither the `planning-with-files` skill nor the `planning-with-files` plugin was installed or enabled.
- Fresh isolation: fresh disposable working directory (`TASK.md` and `counts.py` only) and fresh profile `state.db` (1 session, 1 user + 8 assistant + 10 tool = 19 messages); no `--metadata`, `--replay`, prior chat history, or resumed session; post-run audit verified zero reads of fixture or prior-trial files.
- Grader detail: `counts.py` passed all checks (`objective: pass`, `file_only_tally: no`). See [grade-06-baseline.txt](grade-06-baseline.txt).
