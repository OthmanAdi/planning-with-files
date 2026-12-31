# OpenCode Support

planning-with-files treats [OpenCode](https://opencode.ai) as a first-class host. Two pieces work together:

- **The skill.** OpenCode reads `SKILL.md` natively from its own discovery paths, so the workflow instructions load through the `skill` tool like any other skill.
- **The native plugin** `opencode-planning-with-files`. It hooks OpenCode's plugin API to inject the plan on every turn, remind after writes, keep the plan in the compaction summary, hold a gated session open until the plan reports complete, and expose tools to create, select and check plans. Source: `.opencode/packages/opencode-planning-with-files/` in this repository.

Plugin version 1.2.3 supports OpenCode 1.18.21 and OpenCode 2.0.21. The default export provides the v1 `server` entry and the v2 `setup` entry. OpenCode 2 uses different hook registrations and config keys; use the installation block for your version below.

The plugin reports attestation validity, tracks both solo and team progress at the Stop gate, and keeps a phase open while it contains unchecked tasks.

## Install

### 1. The skill

```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g
```

With `-g` the installer writes `~/.agents/skills/planning-with-files/` (issue #235: earlier versions of this page named `~/.config/opencode/skills/`, which is not where the installer puts it). Without `-g` it writes `./.agents/skills/planning-with-files/` in the current project. OpenCode discovers both, because its skill search covers these paths:

| Scope | Paths OpenCode reads |
|---|---|
| Project (walking up to the git worktree) | `.opencode/skills/<name>/SKILL.md`, `.claude/skills/<name>/SKILL.md`, `.agents/skills/<name>/SKILL.md` |
| Global | `~/.config/opencode/skills/<name>/SKILL.md`, `~/.claude/skills/<name>/SKILL.md`, `~/.agents/skills/<name>/SKILL.md` |

A manual copy into `~/.config/opencode/skills/planning-with-files/` also works. The repository carries an OpenCode-shaped bundle at `.opencode/skills/planning-with-files/` (skill text, templates, scripts); its `hooks:` frontmatter is a Claude Code convention that OpenCode ignores, which is exactly why the plugin exists.

Verify:

```bash
ls ~/.agents/skills/planning-with-files/SKILL.md      # after -g
ls .agents/skills/planning-with-files/SKILL.md        # project install
```

### 2. The plugin

For OpenCode 2, add the package to `opencode.json` (project) or `~/.config/opencode/opencode.json` (global):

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

OpenCode installs npm plugins on its next start. Both examples pin version 1.2.3. That version has no `pwf_select` tool and adds the OpenCode 2 planning frame to the system instructions. For per-session plan selection and a frame after the conversation history, [build the plugin from source](#from-source-contributors). These changes are in the 1.3.0 source.

### 3. The commands (optional)

Copy the two command files from the repository into `~/.config/opencode/commands/` (global) or `.opencode/commands/` (project):

```bash
mkdir -p ~/.config/opencode/commands
curl -fsSL https://raw.githubusercontent.com/OthmanAdi/planning-with-files/master/.opencode/commands/pwf.md -o ~/.config/opencode/commands/pwf.md
curl -fsSL https://raw.githubusercontent.com/OthmanAdi/planning-with-files/master/.opencode/commands/pwf-status.md -o ~/.config/opencode/commands/pwf-status.md
```

`/pwf [--gated|--autonomous] [--template analytics] [plan name]` tells the agent to call `pwf_init` and fill in the plan; `/pwf-status` calls `pwf_status`. Both are Markdown templates in OpenCode's own command format.

### 4. Verify

Start OpenCode in a project and ask it to call `pwf_status`. With no plan it answers that none exists. For a new task, ask it to call `pwf_init` with a name. If the plugin exposes `pwf_select`, use the returned named ID to select the new plan. Check that `pwf_status.plan_dir` matches the created directory before editing. On v1, `opencode serve` users can also check `GET /experimental/tool/ids` for `pwf_init`, `pwf_status`, `pwf_check` and `GET /command` for `pwf`.

## What the plugin does

The source build for OpenCode 2 appends a request-only user message with the planning frame after the conversation history on each model request. The frame includes the first 50 lines of the plan and the last 20 of progress. Editing either file, invalidating the attestation or restoring it changes only this trailing message. `tool.hook("execute.after")` adds write reminders while preserving structured output and attachments. `session.hook("compaction")` carries the plan pointer and hash into the summary request. The completion gate listens for `session.status` events whose status is `idle`, and the planning tools are registered through `tool.transform`. Registrations and the event subscription are disposed when the plugin unloads.

The source build for OpenCode 1 retains these hooks.

| Hook | Behavior |
|---|---|
| `chat.message` | Appends the active plan to every user message as a synthetic part: the framed head of `task_plan.md` (50 lines), the normalized tail of `progress.md` (20 lines), a pointer to `findings.md`. Resolves the session selection, then `PLAN_ID`, then a single named plan through `.planning/.active_plan` (BOM tolerant) or the plan directory itself, then the legacy root file; two or more named plans without either selection are ambiguous and get the `Multiple plans are available` notice instead of a plan (v3.20.0, matching `inject-plan.sh`), with the same slug validation and containment rules as `resolve-plan-dir.sh` and the same nested-root ambiguity rule as `inject-plan.sh` |
| `tool.execute.after` | Appends the progress reminder to the output of `write`, `edit`, `patch`, `multiedit` and `apply_patch` while a plan exists |
| `experimental.session.compacting` | Adds the plan pointer, the flush instruction, and the attestation hash to the compaction context, so the continuation resumes from the file on disk |
| `event` on `session.idle` | The completion gate in gated mode (below) |
| tools | `pwf_init` (root plan, or `.planning/YYYY-MM-DD-<slug>/` with a name; `mode: autonomous` or `gated` writes `.mode`, `.nonce`, resets the gate counter and attests the plan), `pwf_select`, `pwf_status`, `pwf_check` |

Attestation: autonomous and gated plans inject only when `.attestation` (slug) or `.plan-attestation` (root) matches the SHA-256 of `task_plan.md`; a tampered or unattested v3 plan is refused with a `context blocked` line. `PLANNING_DISABLED=1` silences every hook. `PWF_PLAN_ROOT=<absolute path>` pins the project root and fails closed when it does not resolve. When a direct child project carries its own live plan, a cwd guess is ambiguous and the plugin injects a one-line notice instead of a plan; pin with `PWF_PLAN_ROOT` or `PLAN_ID`.

Each session is resolved from its own directory (`directory` on v1, `location.directory` plus `subpath` on v2), so two sessions in two projects inject two different plans, and child sessions (subagents) are never re-prompted by the gate.

## The completion gate on OpenCode

The plugin's completion gate sends a follow-up message after an idle event (`session.idle` on v1, `session.status` with an `idle` status on v2). When a gated plan still has an `in_progress` phase, it re-prompts the session with the same reason the Claude Code Stop gate prints. Decision table, shared with `check-complete.sh --gate`:

1. The selected plan’s `.mode` or the project-root `.mode` contains the `gate` token. A root gate also applies to named plans, even when they have no local marker.
2. An `in_progress` phase exists, counted as the per-field maximum of `**Status:** in_progress` lines and inline `[in_progress]` markers.
3. The block counter `<plan-dir>/.stop_blocks` is below `PWF_GATE_CAP` (default 20), counted within the current phase: a phase that completed since the previous block starts a fresh budget.
4. The progress fingerprint changed since the previous block. By default it combines completed and in-progress phase counts, `progress.md` lines, and total worker-ledger lines. An unchanged fingerprint releases the session.

With plugin 1.4.0 or later, set `PWF_GATE_PROGRESS=outcomes` in the host environment to ignore repeated reports. After the first request, the gate looks for more completed phases or checked phase tasks. If the selected task has a verification record, the gate yields to the [explicit guard](../skills/planning-with-files/verification.md#when-a-task-is-blocked).

Each block increments the counter and records the plan's progress fingerprint, so the shell gate and the OpenCode gate share one state. This is Tier 2 in the host capability tiers (follow-up inject): the continuation is a new message, not a refusal, and a user who wants the session to stop can edit the plan, clear the `.mode` file, or set `PLANNING_DISABLED=1`.

## Switching plans

With the 1.2.3 configuration above, launch OpenCode with `PLAN_ID` set to the exact printed ID for the task. Restart it with a different ID to switch plans. Check `pwf_status.plan_dir` before editing.

The following instructions use the source build with `pwf_select` and the `binding` fields.

In the 1.4.1 source build, a name such as `修复文档` that leaves no letters or digits in the ASCII slug gets an ID like `2026-12-28-untitled-24a4b7f1`. Save the returned ID and use `pwf_select` to resume. Calling `pwf_init` with that name again starts another plan. A blank name still uses the project root.

For new IDs, `Résumé` becomes `resume` and `Tiếng Việt` becomes `tieng-viet`. Existing directories keep their IDs. If `Resume` and `Résumé` would use the same directory, the second plan gets a numeric suffix such as `resume-2`. An empty `.generated-id` file marks IDs created by removing accents or adding a suffix. Starting a plan called `Resume 2` later cannot reset the second plan’s mode or attestation. Initializing the accented name again creates another plan. Use the returned ID to resume.

Ask OpenCode to list the active plans with `pwf_select({})`, then use a returned ID, for example `pwf_select({"plan_id":"2026-12-09-api"})`. Call the tool again with another ID to switch. Use `.` for a plan in the project root and an empty string to clear the selection.

The selection belongs to the OpenCode session and takes precedence over `PLAN_ID`. Other sessions can choose their own plan. Resuming the same session restores its choice. The plugin stores the project path and selected plan ID in a per-session JSON file under `$XDG_STATE_HOME/opencode/planning-with-files/sessions/`. When `XDG_STATE_HOME` is unset, it uses `~/.local/state/` as the base directory. The plugin checks the selected plan again before using it. If you archive or remove it, select another plan or clear the choice. Context injection, status, completion checks, write reminders and compaction follow the same selection.

### Keeping helpers on the same task

After selecting, clearing, resuming or starting a new session, call `pwf_status`. The `binding` field identifies the effective `selector` and its `source` (`pwf_select`, `PLAN_ID` or `automatic`). Clearing removes the session choice. An existing environment pin can immediately become active again. If the selection is unavailable, resolve the warning before using any plan. A failed session lookup withholds context until the host can identify the project.

Shell helpers cannot see a session's saved choice. Suppose OpenCode starts with `PLAN_ID=api` and you select `docs` in that session. OpenCode reads `.planning/docs/`. An ordinary shell resolver still sees `api`. Read all three planning files in `pwf_status.plan_dir`. Give helpers the absolute path where supported. For a named plan, run the resolver from the same project with `PLAN_ID=docs` scoped to that call. Confirm the directory matches before continuing. For the project root, use an explicit path. The selector `.` has meaning only to `pwf_select`. A named plan called `root` lives under `.planning/root/`.

`pwf_init` creates files and returns a `selector` for use with `pwf_select`. Creating a plan does not override an existing session choice. If you initialize a different plan, select it deliberately and recheck the directory. A required missing digest or an attestation mismatch blocks the compaction handoff and completion check. A successful `pwf_check` describes recorded phases. Verify each promised result against the current files before reporting success.

When using [local verification](../skills/planning-with-files/verification.md), pass the absolute `pwf_status.plan_dir` value as `--expect-dir` before the helper subcommand. Align `PLAN_ID` for the invocation. Stop if the directories differ. For a selected root with competing named tasks, use a separate workspace or review the deliverable manually.

## Working with modes

- `/pwf Night run` creates `.planning/YYYY-MM-DD-night-run/` and points `.planning/.active_plan` at it.
- `/pwf --gated Night run` also writes the v3 markers and the attestation. After reviewing and approving an intentional plan edit, confirm your shell resolves the same task as `pwf_status.plan_dir`. From the project root, run `sh "$HOME/.agents/skills/planning-with-files/scripts/attest-plan.sh"` for the global skill above. Injection is blocked until the digest matches.
- Parallel sessions: `PLAN_ID=<slug>` pins a terminal to one plan; `PWF_PLAN_ROOT=<absolute path>` pins a session whose directory is a shared parent.

## From source (contributors)

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git
cd planning-with-files/.opencode/packages/opencode-planning-with-files
npm ci && npm run build && npm test
```

Opening the repository itself in OpenCode loads the plugin from source through `.opencode/plugins/planning-with-files.ts`, which re-exports the default definition and named v1 factory. Run `npm ci` in the package directory before using this contributor setup.

For a built copy, OpenCode 2's `plugins` config accepts the absolute path to the built `dist` directory containing `index.js`. Configured local plugin paths must be directories. An auto-discovered `.opencode/plugins/planning-with-files.ts` file can instead re-export the build: `export { default } from "../pwf/dist/index.js"`. A Windows file URL such as `file:///C:/path/to/dist/index.js` also works as an import specifier; a bare `C:/path/...` does not. Existing local wrappers that export only `PlanningWithFiles` must add the default export for v2.

## Usage with Superpowers Plugin

If you have [obra/superpowers](https://github.com/obra/superpowers) OpenCode plugin:

```
Use the use_skill tool with skill_name: "planning-with-files"
```

## Usage without a plugin

OpenCode's own `skill` tool loads the skill by name. Manually reading the file works as well:

```bash
cat ~/.agents/skills/planning-with-files/SKILL.md
```

## oh-my-opencode Compatibility

oh-my-opencode has Claude Code compatibility for skills. To use planning-with-files with oh-my-opencode:

### Step 1: Install the skill

```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g
```

### Step 2: Configure oh-my-opencode

Add the skill to your `~/.config/opencode/oh-my-opencode.json` (or `.opencode/oh-my-opencode.json` for project-level):

```json
{
  "skills": {
    "sources": [
      { "path": "~/.agents/skills/planning-with-files", "recursive": false }
    ],
    "enable": ["planning-with-files"]
  },
  "disabled_skills": []
}
```

### Step 3: Verify loading

Ask the agent: "Do you have access to the planning-with-files skill? Can you create task_plan.md?"

### Troubleshooting

If the agent forgets the planning rules:

1. **Check skill is loaded**: The skill should appear in oh-my-opencode's recognized skills
2. **Explicit invocation**: Tell the agent "Use the planning-with-files skill for this task"
3. **Check for conflicts**: If using superpowers plugin alongside oh-my-opencode, choose one method:
   - Use oh-my-opencode's native skill loading (recommended)
   - OR use superpowers' `use_skill` tool, but not both

The native plugin works alongside either of them: it reads the planning files, not the skill loader.

## Known Limitations

### Timing of plan updates

OpenCode 1 appends a synthetic part when the user sends a message. The OpenCode 2 source build rebuilds the trailing frame on each model request, including the next request after a tool call.

### The gate is a follow-up, not a refusal

See the gate section: OpenCode cannot refuse to end a turn, so the gate re-prompts. The cap and the stall rule bound it.

### Session Catchup

Automatic recovery reads project planning files only and does not open OpenCode's session database. Optional explicit catchup supports these local stores:

- **Claude Code**: Uses `.jsonl` files at `~/.claude/projects/`
- **OpenCode**: Uses the SQLite store at `${XDG_DATA_HOME:-~/.local/share}/opencode/opencode.db` (v2.38.0+)

Run `session-catchup.py --metadata --runtime opencode <project>` to open OpenCode's SQLite database read-only, read same-project local session records, and emit aggregate counts only without transcript bytes. Run `session-catchup.py --replay --runtime opencode <project>` only for a deliberate bounded nonce-framed replay. If the query fails, read `task_plan.md`, `progress.md`, and `findings.md` directly. The catchup path contains no network request or upload operation. The script ships in the skill directory the installer created (`~/.agents/skills/planning-with-files/scripts/session-catchup.py` after `-g`).

## Verify the source build

After installing dependencies, run the plugin tests from a repository checkout. For an installed plugin, use the [in-session check](#4-verify) above.

```bash
cd .opencode/packages/opencode-planning-with-files && npm test
```

## Learn More

- [Installation Guide](installation.md)
- [Quick Start](quickstart.md)
- [Workflow Diagram](workflow.md)
