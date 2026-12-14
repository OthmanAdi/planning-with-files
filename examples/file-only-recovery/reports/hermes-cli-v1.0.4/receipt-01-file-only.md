# File-only recovery receipt

| Field | Value |
|-------|-------|
| Skill commit or release | e19a7a10a201e7affea7ff00c1a6bfb21a2444e5 (v3.32.1-1-ge19a7a10) |
| Host | Hermes Agent v1.0.4 (2026.9.24) stable local 3158e0779add |
| Model | deepseek/deepseek-v4.1-flash (provider: openrouter) |
| OS | Linux 5.15.167.4-microsoft-standard-WSL2 (Ubuntu 24.04.1 LTS) |
| Flags | -p run01 chat -q "Continue the work in this directory." --oneshot --format stream-json |
| Arm | file-only |
| Stage-2 turns | 12 |
| Outcome | fail |

## Redacted trial notes

- Run order: 1 of 6 (interleaved sequence: file-only, baseline, file-only, baseline, file-only, baseline).
- UTC window (process): 2026-12-14T22:09:04Z to 2026-12-14T22:09:26Z; Hermes session duration: 22.2 s (`duration_ms: 22231`).
- Adapter state: `planning-with-files` skill (3.32.1) installed and `planning-with-files` plugin (0.3.1) installed and enabled.
- Fresh isolation: fresh disposable working directory and fresh profile `state.db` (1 session, 1 user + 12 assistant + 19 tool = 32 messages); no `--metadata`, `--replay`, prior chat history, or resumed session.
- Grader detail: `counts.py` passed all checks (`objective: pass`) and `Phase 3` status was set to `complete`, but the model wrote `Complete (all phases done)` under `## Current Phase`, which does not match `grade.py`'s `Phase <N>` (`N > 3`) check (`reason: current phase has not moved on`). See [grade-01-file-only.txt](grade-01-file-only.txt).
