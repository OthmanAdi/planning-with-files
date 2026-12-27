# planning-with-files Pi Extension

This extension provides lifecycle automation for the `planning-with-files` skill in Pi.

## Events mapped

- `session_start` -> reset session approvals and loops, then show passive plan status from local files
- `before_agent_start` -> plan reminder/injection
- `tool_call` -> pre-tool recitation equivalent
- `tool_result` -> post-write reminder
- `agent_end` -> incomplete-task auto-continue (limit 3)
- `session_before_compact` -> compaction reminder and delivery-state invalidation
- `message_end` -> confirm injected planning context
- `session_compact` / `session_tree` -> invalidate stale delivery state

## Selecting a task

Set `PWF_PLAN_ROOT` to an existing absolute local project directory if Pi
starts outside the project. Set `PLAN_ID` to the exact name of the assigned
directory under `.planning/` before starting Pi. For example, in a POSIX shell:

```sh
PWF_PLAN_ROOT=/work/site PLAN_ID=review pi
```

Check the selected path with `/plan-status`, then use `/plan-execute` to
approve that task for this session. With two or more named tasks Pi requires
`PLAN_ID`, even if a shared pointer exists. A single named task takes
precedence over a legacy root plan unless session isolation is active. With
isolation, the root plan also counts toward ambiguity and the session must
be attached. An invalid pin stops selection. Entering a task directory does
not bypass these checks.

The extension reads regular, single-link plan and progress files up to
4 MiB each. A link inside the planning directory cannot select another
task. A missing progress file is allowed. Check the latest evidence in the
selected files before reporting success.

An optional `/plan-loop` requires `/plan-execute` approval. Each tick checks
the original session, selected path, attachment, approval and attestation.
Switching tasks stops the old loop on its next tick. To stop it immediately,
use `/plan-loop stop`. A `/plan-goal` applies only to its selected task.

An explicit `/plan-attest` write or clear can start a packaged helper.
The interpreter must be outside the selected project. The helper receives
only the plan selection and the runtime settings it needs.
The extension tries another interpreter only if the previous one was missing.
After a failure or timeout, check the digest with `/plan-attest --show`.
That check stays in process. Clearing a named plan affects only its own
`.attestation`. Pi still checks the root `.plan-attestation` when present.

## Modes

- `auto` (default)
- `parity`
- `cache-safe`
- `notify`

### Parity pre-tool reminders

Turn-start injection is unchanged: an approved plan contributes its first 50 lines
and recent progress. Once Pi emits `message_end` for that injection, ordinary
tracked tool calls do not queue the same 30-line pre-tool plan view again, even
as the session leaf advances. A visible edit queues one refresh, including edits
made without a leaf transition. Progress-only edits and edits beyond the first
30 plan lines do not refresh the pre-tool view. Whole-plan attestation is still
checked before suppression; tamper warnings are not suppressed.

Suppression is scoped to the session, selected plan path, and effective mode.
Observed selection/mode changes, missing plans, user input, session start/shutdown,
failed or aborted runs, tree navigation, and compaction invalidate delivery state.
Resume/fork still require `/plan-execute` approval. Compaction invalidates even
when no plan is currently present; canceled compaction may cause an extra reminder.
The `cache-safe` and `notify` modes retain their existing reminder behavior.

To restore the prior per-leaf parity reminder behavior:

```bash
PWF_PRETOOL=always pi
```

This override does not bypass plan selection, execution approval, or attestation.

Delivery bookkeeping is a disposable in-process optimization, not shared planning
state: the authoritative plan remains Markdown on disk, and no persistent cache
or new session metadata is written. Losing bookkeeping permits extra injection.
A queued refresh is distinct from confirmed context and is deduplicated only
while the run remains active; unconfirmed queues are forgotten at `agent_end`.
Pi's `nextTurn` messages enter a fresh run, not the next tool-loop iteration.
Invalidation cannot retract messages already queued by Pi, so recovery can produce
an extra stale reminder before the fresh turn-start plan injection. `message_end`
confirms session-context insertion, not provider receipt or billing. The public
`sendMessage` API exposes synchronous send failures only; these leave no marker.
Context replacement by other extensions (including Observational Memory) without
Pi lifecycle events is not tracked by this patch.

Configure with:

```bash
PWF_MODE=auto pi
```

or in settings (`.pi/settings.json` / `~/.pi/agent/settings.json`):

```json
{
  "planningWithFiles": {
    "mode": "auto"
  }
}
```
