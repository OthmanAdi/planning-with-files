# Pi Agent setup

The `planning-with-files` package for [Pi Coding Agent](https://pi.dev)
includes a skill and an extension. The skill creates the planning files. The extension
registers five slash commands and handles session events.

## Installation

Choose one installation method. For the npm package, run this in your shell.

```bash
pi install npm:planning-with-files
```

### Use a local checkout

Register the folder containing the [Pi package manifest](../.pi/skills/planning-with-files/package.json).

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git
cd planning-with-files
pi install "$PWD/.pi/skills/planning-with-files"
```

Pi [loads local packages in place](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/packages.md).
Keep the checkout at that path. The extension finds its helper scripts relative
to `extensions/planning-with-files/index.ts` inside the package.

### Check the installation

Run `pi list` in your shell to check registered packages. In Pi, run `/reload`
if the session was already open, then enter `/plan-status`. A plan path or a
message about a missing plan confirms that Pi loaded the extension.

If you copied the whole package to `~/.pi/agent/skills/planning-with-files/`,
Pi discovers the skill there but skips the nested extension. To keep this copy,
add the following path to the `extensions` array in `~/.pi/agent/settings.json`.
Keep your other settings and existing extension entries.

```json
{
  "extensions": [
    "./skills/planning-with-files/extensions/planning-with-files/index.ts"
  ]
}
```

Run `/reload` and check `/plan-status` again. Use this setting only for a
manual copy. The npm and local package installs already register the extension.

## Usage

In Pi, enter `/skill:planning-with-files` and describe the task. Review
`task_plan.md`, `findings.md` and `progress.md`. Pi has no `/plan` command
for creating these files.

Run `/plan-status` to check which plan Pi selected. If you have multiple named
plans, start Pi with `PLAN_ID` set to the folder name under `.planning/`.
For example, `PLAN_ID=review pi` in a POSIX shell selects
`.planning/review/task_plan.md`. You can also set `PWF_PLAN_ROOT` to the
absolute project directory when starting Pi elsewhere.

The extension stays passive during review. Once you approve the selected
plan with `/plan-execute`, Pi can include plan context and send follow-ups.
Approval applies to that plan in the current session. After a reload, resume
or fork, check the selected path and approve it again before restarting a loop.

## Commands

| Command | Effect |
| --- | --- |
| `/plan-status` | Show the selected path, scope and phase counts. |
| `/plan-attest` | Record the current plan's SHA-256 digest. Use `/plan-attest --show` to check it or `/plan-attest --clear` to remove it. |
| `/plan-execute` | Approve the selected plan. Use `/plan-execute reset` to return to passive review and stop the session's loop. |
| `/plan-goal <text>` | Add a goal to automatic follow-ups for this plan. Use `default` for the standard completion condition or `clear` to remove the goal. |
| `/plan-loop [interval] [prompt]` | Start or replace the session's periodic follow-up. Use `/plan-loop stop` to cancel it. |

For a named plan, `/plan-attest --clear` removes only its own `.attestation`.
If the project has a root `.plan-attestation`, Pi still checks that digest
when the named marker is absent. Use `/plan-attest --show` to see which
digest applies.

If an attestation write or clear fails, inspect the selected plan with
`/plan-status` and its digest with `/plan-attest --show` before retrying.
Pi looks for an interpreter outside the selected project, using absolute
paths. It passes the selected plan, local runtime paths, trusted Python
settings and locale to the helper. It leaves out unrelated variables, such
as API tokens and SSH agent sockets. Pi tries another interpreter only when
the previous one was missing. A refusal or timeout ends the attempt. The
status message omits helper output.

### Loop intervals

`/plan-loop` uses a 10-minute interval and a built-in progress check. You can
supply just a prompt, or set the interval first.

```text
/plan-loop 15m Check the remaining tests and record any new failures.
```

Use a positive whole number followed by `s`, `m`, `h` or `d`. The largest
whole-second interval is `2147483s` under [Node's timer limit](https://nodejs.org/api/timers.html#setintervalcallback-delay-args).
For example, `24d` works. Pi rejects `25d` and leaves any existing loop running
on its original schedule.

Each tick checks the original session, selected plan, approval and attestation.
The loop stops if those checks fail or the plan is complete or closed.
Clearing a goal leaves the timer running. Cancel it with `/plan-loop stop`.

## Session events

At startup and when you create, resume or fork a session, the extension
reads the selected planning files directly. It shows the phase count during
review and starts no child process. The [local history helper](../skills/planning-with-files/reference.md#local-session-history)
remains available for explicit requests.

After you approve the plan, `before_agent_start` supplies context,
`tool_call` can refresh the plan view,
and `tool_result` reminds you to update progress after writes and edits.
For incomplete work, `agent_end` can send up to three automatic follow-ups.
This limit applies separately from the timer you start with `/plan-loop`.
The extension also reminds you to save progress before compaction.

## Modes

The default `auto` mode selects `cache-safe` for DeepSeek and `parity` for
other models. In `parity` mode Pi includes plan text and recent progress.
In `cache-safe` mode it sends fixed reminders. In `notify` mode it shows
status and reminders in the UI and skips automatic continuation. An explicit
`/plan-loop` can still send follow-ups in this mode.

Set `PWF_MODE` when launching Pi, for example `PWF_MODE=notify pi` in a
POSIX shell. This takes precedence over `.pi/settings.json` in the project,
which overrides `~/.pi/agent/settings.json`.

```json
{
  "planningWithFiles": {
    "mode": "auto"
  }
}
```

## Troubleshooting

If Pi reports `PLAN TAMPERED`, check the path with `/plan-status` and the
digest with `/plan-attest --show`. Review the changes to `task_plan.md`.
Restore unexpected edits or run `/plan-attest` to approve intentional changes.
A matching digest confirms the file contents. Use `/plan-execute` to approve
execution for the session.
