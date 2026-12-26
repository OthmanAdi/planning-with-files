# opencode-planning-with-files

Native [OpenCode](https://opencode.ai) plugin for [planning-with-files](https://github.com/OthmanAdi/planning-with-files): persistent file-based planning for AI coding agents. The plan lives on disk in `task_plan.md`, `findings.md` and `progress.md`; this plugin keeps it in the model's context on every turn and can hold the session open until the plan reports complete.

## Install

Version 1.2.3 supports OpenCode 1.18.21 and OpenCode 2.0.21. For OpenCode 2, add the plugin to `opencode.json` (project) or `~/.config/opencode/opencode.json` (global):

The plugin reports attestation validity, tracks both solo and team progress at the Stop gate, and keeps a phase open while it contains unchecked tasks.

```json
{
  "plugins": ["opencode-planning-with-files@1.2.3"]
}
```

OpenCode 1 uses the singular `plugin` key:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "plugin": ["opencode-planning-with-files@1.2.3"]
}
```

OpenCode installs the package on the next start. The v3.31.0 GitHub release includes plugin 1.3.0 source with the session selector and request-tail injection. The npm examples above use published version 1.2.3. Install the skill text as well so the agent knows the workflow:

```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g
```

That command lands in `~/.agents/skills/planning-with-files/`, one of the paths OpenCode reads natively.

## What the plugin does

With plugin 1.4.0 or later, set `PWF_GATE_PROGRESS=outcomes` in the host environment to ignore repeated reports. After the first request, the gate looks for more completed phases or checked phase tasks. If the selected task has a verification record, the gate yields to the [explicit guard](https://github.com/OthmanAdi/planning-with-files/blob/v3.36.0/skills/planning-with-files/verification.md#when-a-task-is-blocked).

| Behavior | OpenCode 2 | OpenCode 1 |
|---|---|---|
| Inject framed planning context | A request-only message after the conversation history, keeping edits out of the system prefix | `chat.message`, added as a synthetic message part |
| Remind after writes | `tool.hook("execute.after")`, preserving output and attachments | `tool.execute.after` |
| Preserve the plan pointer and hash during compaction | `session.hook("compaction")` | `experimental.session.compacting` |
| Continue an unfinished gated plan | `session.status` with an `idle` status | `session.idle` |
| Planning tools | `tool.transform` | `tool` definitions |

The tools are `pwf_init` (root or `.planning/<date>-<slug>/`, `mode: autonomous` or `gated` with attestation), `pwf_status` and `pwf_check`. Write reminders apply to `write`, `edit`, `patch`, `multiedit` and `apply_patch`.

Call `pwf_select({})` to list plans. Pass a returned ID in `pwf_select({"plan_id":"my-plan"})` to select or switch, or pass an empty string to clear the selection. Each session remembers its choice when resumed. Without a session selection, the adapter honors `PLAN_ID` and asks for a choice when several named plans are active. The completion gate uses `PWF_GATE_CAP` (default 20) and ledger stall detection to release the session. Child sessions are never re-prompted.

In the current source, `pwf_init` returns the new plan's `selector` and leaves existing session choices intact. After switching or clearing, check `pwf_status.binding` for the effective selector and source. A shell does not inherit `pwf_select`. Use the absolute `pwf_status.plan_dir` for file access. Before using shell helpers, confirm they resolve the same directory. The project root selector `.` applies only to `pwf_select`. A successful `pwf_check` confirms recorded phases. Check the actual deliverables separately.

Local v2 wrappers must re-export the default definition: `export { default } from "./path/to/dist/index.js"`. The default definition also carries the v1 `server` entry, and the named `PlanningWithFiles` factory remains available.

Autonomous and gated plans inject only when `.attestation` (slug) or `.plan-attestation` (root) matches the SHA-256 of `task_plan.md`. `PLANNING_DISABLED=1` silences every hook; `PWF_PLAN_ROOT=<absolute path>` pins the project root and fails closed when it does not resolve. A live plan in a direct child project makes a cwd guess ambiguous and nothing is injected, with a one-line notice.

`pwf_status` reports `attested` and `attestationValid` separately. `attested` is true when `.plan-attestation` for a root plan, or `.attestation` for a named plan, is a regular file. `attestationValid` is true only when that file is present and the current `task_plan.md` passes the same attestation check context injection uses. A plan with no marker reports both fields false. A stale digest, or a malformed marker such as `not-a-digest`, keeps `attested` true and sets `attestationValid` to false. Status inspection does not rewrite the plan or the marker. Context injection still refuses a stale plan with `PLAN TAMPERED` and a malformed marker with `malformed plan attestation`.

## Commands

Copy `pwf.md` and `pwf-status.md` from the repository's `.opencode/commands/` into `~/.config/opencode/commands/` (or your project's `.opencode/commands/`) to get `/pwf [--gated] [plan name]` and `/pwf-status`.

Full guide: [docs/opencode.md](https://github.com/OthmanAdi/planning-with-files/blob/master/docs/opencode.md).

## License

MIT
