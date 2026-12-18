# Long-running agent tasks: keeping a coding agent on track for hours

A coding agent that runs for hours fails in two characteristic ways: it drifts off the original goal, or it loops without ever deciding it is done. Both are state problems. planning-with-files addresses them with plan files on disk, mechanical re-injection, and, since v3, two opt-in modes built for unattended runs. Overview: [README](../README.md).

## Why agents drift on long runs

After 50+ tool calls the original goals get crowded out of the attention window, errors that were never written down get repeated, and everything crammed into context instead of files eventually falls out of it. The baseline countermeasure is the 3-file pattern: `task_plan.md`, `findings.md`, and `progress.md` on disk, with hooks re-injecting the plan at the start of every turn. The goals stay in the attention window because a mechanism puts them there, not because the model remembers to look.

The same files make context death survivable mid-run. If the session dies at hour three, a fresh session resumes from disk; see [the /clear recovery page](agent-forgets-plan-after-clear.md) and [the compaction page](claude-code-lost-context-after-compaction.md).

## Autonomous mode

Use `/planning-with-files:pwf --autonomous` in the Claude plugin. For a standalone install, set `PWF_SKILL_DIR` to the absolute installed skill directory and run `sh "$PWF_SKILL_DIR/scripts/init-session.sh" --autonomous "Task name"` in your project. It keeps the turn-start plan injection and omits PreToolUse plan context. Legacy Claude Code mode instead refreshes the tool view when it changes, with repeated injection as a fallback when session identity or private cache storage is unavailable. See [performance notes](perf-notes.md) for that policy and its opt-out. Autonomous mode also turns attestation on by default and replaces the raw `progress.md` tail with a structured ledger summary.

Without a mode marker, hooks retain the legacy content format. Claude Code may suppress repeated unchanged PreToolUse views as described above. Both v3 modes remain opt-in.

## Gated mode and the completion gate

Started with `--gated`. It adds a Stop gate on top of autonomous behavior: the gate judges the plan artifact on disk, not the conversation transcript, so a session cannot talk itself into being finished. The gate blocks a stop ONLY when all of these hold at once:

1. The `.mode` file says `gate`.
2. An `in_progress` phase exists.
3. `stop_hook_active` is false (already inside a forced continuation means allow).
4. The block count is below the cap (default 20, `PWF_GATE_CAP` to override), counted within the current phase.
5. The progress fingerprint changed since the previous block. It combines completed and in-progress phase counts, `progress.md` lines, and total worker-ledger lines.

Any single failure allows the stop. An incomplete plan alone never traps a session.

## Runaway guards

An unattended loop needs bounded behavior independent of host quirks:

- a persistent block counter in `.planning/<id>/.stop_blocks`, reset at init-session and restarted by a completed phase
- a cap (default 20) on consecutive blocks within a phase; at the cap the gate allows the stop
- stall detection: the fingerprint combines completed and in-progress phase counts, `progress.md` lines, and total worker-ledger lines. An unchanged fingerprint means the model is not progressing, so the gate allows the stop

The counter and the stall detector are deterministic; `stop_hook_active` and host block caps are backstops. Enforcement is host-aware: hard block on Claude Code, Codex, and Continue; follow-up injection on Cursor, Pi, and Kiro; notify-only elsewhere.

## The run ledger

Each worker appends records to `.planning/<id>/ledger-<agent>.jsonl`. In autonomous and gated modes the progress block contains counts, an active phase number and fixed event categories. The numbers distinguish agents within that summary. Worker names, phase titles and messages stay out of the block. When the helper is unavailable the hook reports the gap without falling back to raw progress. The separate plan excerpt still contains project text. The gate's stall detector compares completed and in-progress phase counts, `progress.md` lines, and total worker-ledger lines rather than file mtimes.

On Linux, macOS, and BSD, the ledger writer uses Python 3 for file locking and writes. It checks `/usr/bin/python3`, `/usr/local/bin/python3`, and `/opt/homebrew/bin/python3`. If Python is installed elsewhere, set `PWF_TRUSTED_PYTHON` in the environment that launches the agent to the absolute path of a trusted Python 3 executable. The writer checks that setting first.

The Unix writer caps each agent ledger at 256 KiB. If the next row would exceed that limit and fewer than 32 ledgers exist, keep the full ledger and retry with an unused name such as `--agent main-part2`. Both files contribute to the plan's tick sequence and the gate's line count.

In **autonomous and gated mode**, a legacy ledger already larger than 256 KiB prevents the hooks from injecting plan context. Roll over to a fresh plan before continuing. Other modes can retain larger legacy files if all ledgers fit the writer's combined scan budget of 32 files and 8 MiB. Rollover is also required when an append exceeds the combined byte budget or needs a new ledger with all 32 slots in use. See [legacy ledger rollover](legacy-ledger-rollover.md).

## Attestation for unattended loops

An unattended loop amplifies any single prompt injection on every tick, so v3 modes attest the plan at init: `attest-plan.sh` locks `task_plan.md` with a SHA-256, hooks re-hash on every fire, and a tampered plan body is refused at injection. Autonomous and gated mode go further and refuse to inject an unattested plan at all. Editing the plan mid-run requires an explicit re-attest. Details: the Security Boundary section of the skill and [docs/attestation-locking.md](attestation-locking.md).

## What it costs, measured

Steady state, the hooks re-inject about 330 tokens per user turn plus about 90 per matched tool call (autonomous mode drops the per-tool-call part). In the formal eval the full workflow averaged roughly 68% more tokens and 17% more time than an unstructured run (19,926 tokens vs 11,899). The return: in the project's internal recovery benchmark (v1, author-run, deterministic grading), a session resumed after a hard context wipe in 5.0 turns on average against 13.3 for a raw agent, with every graded run in every arm finishing pytest-green, so the difference is re-orientation cost, not correctness. Full method and disclosed limits: [docs/evals.md](evals.md).

If a task finishes in under 5 tool calls, skip the skill; the structure only pays off on work long enough to lose.

## FAQ: What do I do when context nears the compaction limit?

**Q:** My task has 5 planned steps. After step 1, the context is at ~140K tokens and automatic compaction is about to trigger. Should I open a new window? What prompt should I use to continue?

You can continue the same conversation. Keep the planning files current as you work, including phase status, findings, and test results. Compaction leaves those files on disk, but cannot recover details that were never saved.

1. `PreCompact` asks Claude to preserve the goal, verified progress, blockers and next step in its summary. [Claude Code can use its stdout as compaction-summary instructions](https://code.claude.com/docs/en/hooks#precompact-output), but the hook itself does not write planning files or start a separate agent turn to save unsaved progress.
2. The Claude Code plugin's `SessionStart` hook re-reads selected planning state on `startup`, `resume`, `clear`, and `compact`.
3. With an active hook route, `UserPromptSubmit` injects a bounded excerpt of the selected plan when you submit the next prompt. It does not fire merely because compaction completed.

Automatic injection requires a resolvable selected plan and passing attestation checks where required. Selection errors or missing or mismatched attestation can prevent injection. Resolve the selection, review intentional plan edits, and explicitly re-attest them as described in [attestation locking](attestation-locking.md). Read the full files if the injected excerpt does not include the current phase.

For a standalone skill install, invoke the installed planning-with-files skill again in a fresh session, including after `/clear`. Its hooks are activation-scoped and it has no `SessionStart` hook. Read the selected `task_plan.md`, `findings.md`, and `progress.md`, in the project root or under `.planning/<slug>/`.

If recovery is incomplete, use this prompt:

```text
Read the selected task_plan.md, findings.md, and progress.md, check the current code changes, and continue from the recorded phase.
```

## Related pages

- [Claude Code lost context after compaction: how to recover and prevent it](claude-code-lost-context-after-compaction.md)
- [My coding agent forgets the plan after /clear: the file-based fix](agent-forgets-plan-after-clear.md)

## Install

Claude Code, plugin route (ships the skill, hooks, and slash commands):

```
/plugin marketplace add OthmanAdi/planning-with-files
/plugin install planning-with-files@planning-with-files
```

Every other agent, one line via the Agent Skills standard:

```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g
```

Full route matrix and verification: [README](../README.md) and [docs/installation.md](installation.md).
