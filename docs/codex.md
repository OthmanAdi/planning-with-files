# Codex Setup

Using planning-with-files with [OpenAI Codex](https://developers.openai.com/codex/).

---

## Overview

Codex discovers repository skills from `.agents/skills/` and personal skills from `~/.agents/skills/`. It discovers standalone hooks from `.codex/hooks.json` or `~/.codex/hooks.json`.

The integration ships three components.

- `.agents/skills/planning-with-files/` for the canonical standalone skill
- `.codex/hooks.json` plus `.codex/hooks/` for lifecycle automation
- `.codex-plugin/plugin.json` plus `hooks/codex-hooks.json` for a cache-safe plugin package

The three shell-backed context events run through `run_sh.py` on every platform so their output is serialized as event-appropriate JSON. On Windows the adapter also resolves Git Bash automatically (see [Windows Support](#windows-support)).

Hooks are enabled by default in current Codex. A user or administrator can explicitly disable them with `[features] hooks = false`. New or changed non-managed hooks must still be reviewed and trusted through `/hooks`.

---

## Installation

[Codex runs hook commands in the session working directory](https://developers.openai.com/codex/hooks/).
This may be a subdirectory or a nested checkout. The shipped `.codex/hooks.json`
always loads helpers from your home directory. For helpers inside a specific
checkout, generate the registrations with `--project`. Both methods still read
planning state from the session's working directory and honor `PWF_PLAN_ROOT`.

**Upgrading an existing install**

Replace all seven old registrations, including
their Windows commands. Older versions could run a project's `.codex/hooks`
scripts from a personal registration. Updating only the scripts leaves the old
commands in place. Review the new definitions in `/hooks`.

### Method 1: Workspace Installation

Run these commands from the root of a project you trust. Use Bash or Git Bash.
Review the source checkout and any existing files with matching names before
copying. The copy updates matching scripts and preserves unrelated files.

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git /tmp/planning-with-files
mkdir -p .agents/skills .codex/hooks
cp -r /tmp/planning-with-files/.agents/skills/planning-with-files .agents/skills/
cp -r /tmp/planning-with-files/.codex/hooks/. .codex/hooks/
```

Generate registrations for this checkout using the reviewed source. On Windows,
use `py -3` or `python` in place of `python3`.

```bash
python3 -IB /tmp/planning-with-files/scripts/build-codex-hooks.py \
  --project . --output .codex/hooks.json
```

The builder writes a new file only. If you have an existing file, follow
[Existing hooks.json](#existing-hooksjson). The generated commands contain the
absolute path of this checkout. Keep that file local, regenerate it after a move,
and review updates to the installed scripts. Never turn a generated workspace
file into your personal registration.

To share a setup, commit only the reviewed skill and hook scripts. Each teammate
generates the registrations in their checkout. A team that has installed the
scripts under each user's home directory can instead share the unmodified
personal descriptor at project scope. In that case, leave the personal
registration disabled to avoid duplicate hooks.

```bash
# Stage only the reviewed files. Keep local scripts and secrets out of Git.
git add .agents/skills/planning-with-files \
  .codex/hooks/context_frame.py .codex/hooks/codex_hook_adapter.py \
  .codex/hooks/permission_request.py .codex/hooks/plugin_dispatch.py \
  .codex/hooks/post_tool_use.py .codex/hooks/pre_tool_use.py \
  .codex/hooks/pwf-hook.cmd .codex/hooks/resolve-plan-dir.sh \
  .codex/hooks/run_sh.py .codex/hooks/session-start.sh \
  .codex/hooks/stop.py .codex/hooks/stop.sh \
  .codex/hooks/user-prompt-submit.sh .codex/hooks/pre-compact.sh \
  .codex/hooks/pre-tool-use.sh .codex/hooks/post-tool-use.sh
git diff --cached -- .agents/skills/planning-with-files .codex/hooks
git status --short
```

### Method 2: Personal Installation

Use this option to enable the same reviewed helpers across projects. On
Windows, open Git Bash and check that `~` points to your Windows user profile.
If you set a custom `CODEX_HOME`, put the registration file there and keep the
scripts in the home locations shown below.

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git /tmp/planning-with-files
mkdir -p ~/.agents/skills ~/.codex/hooks
cp -r /tmp/planning-with-files/.agents/skills/planning-with-files ~/.agents/skills/
cp -r /tmp/planning-with-files/.codex/hooks/. ~/.codex/hooks/
if [ -e ~/.codex/hooks.json ]; then
  echo "Kept the existing ~/.codex/hooks.json. Merge the planning-with-files entries into it."
else
  cp /tmp/planning-with-files/.codex/hooks.json ~/.codex/hooks.json
fi
```

### Existing hooks.json

Keep your existing file and other registrations. For a personal installation,
use the entries in `/tmp/planning-with-files/.codex/hooks.json`. For a workspace
installation, generate a separate file for the merge from the project root.

```bash
python3 -IB /tmp/planning-with-files/scripts/build-codex-hooks.py \
  --project . --output .codex/pwf-hooks-to-merge.json
```

Under `"hooks"`, append each planning-with-files entry to the corresponding
event array, creating the array if needed. Replace prior planning-with-files
entries in place. The seven events are `SessionStart`, `UserPromptSubmit`,
`PreToolUse`, `PermissionRequest`, `PostToolUse`, `PreCompact`, and `Stop`.
Keep the temporary merge file out of Git. Restart Codex and inspect the source
and commands in `/hooks` before trusting them.

### Plugin Package

The repository also ships a Codex plugin package. Its manifest selects `hooks/codex-hooks.json`, so cached plugin commands resolve only through `${PLUGIN_ROOT}`. Plugin mode and standalone `.codex/hooks.json` mode are alternatives. Do not enable both for the same installation because Codex runs every matching hook from every active source.

### Verification

```bash
codex --version
# Run from the project root for a workspace install, or from ~ for a personal install
ls -la .agents/skills/planning-with-files/SKILL.md
ls -la .codex/hooks.json .codex/hooks/
```

Use `/hooks` to review the source, matcher, and resolved command for each loaded hook.

---

## How It Works

### Hooks

Codex reads hooks from:

1. `.codex/hooks.json` in your project root
2. `~/.codex/hooks.json` for your global install

This integration includes the Codex lifecycle hooks used by the adapter:

| Hook | What It Does |
|------|--------------|
| **SessionStart** | Reads project planning state and injects selected active-plan context; it does not inspect Codex session stores |
| **UserPromptSubmit** | Re-injects plan and recent progress on every user message |
| **PreToolUse** | Refreshes plan context before Bash and direct edit paths |
| **PermissionRequest** | Adds bounded plan context when Codex is about to request approval |
| **PostToolUse** | Reminds the agent to update `progress.md` after direct edits |
| **PreCompact** | Reminds the agent to flush `progress.md` and `task_plan.md` before compaction |
| **Stop** | Continues once when every opt-in gated-mode condition passes; otherwise emits advisory status and allows the stop |

Local Codex session history is not part of the automatic hook path. Explicit `session-catchup.py --metadata --runtime codex <project>` reads same-project local session records and emits aggregate counts only. For explicit excerpts use `--replay --runtime codex`. A shared install requires a runtime choice. A linked `.codex/skills` path retains Codex identity. The catchup path contains no network request or upload operation.

### The Three Files

Once activated, the skill creates and maintains:

| File | Purpose | Location |
|------|---------|----------|
| `task_plan.md` | Phases, progress, decisions | Your project root |
| `findings.md` | Research, discoveries | Your project root |
| `progress.md` | Session log, test results | Your project root |

### Opting out for one-shot runs (CI, `codex exec`)

A one-shot session that shares a working directory with an active plan gets the
plan context injected even though it never opted in: a CI review bot, a
read-only research agent, or a nested orchestrator can end up "reconciling the
plan" instead of doing its own job, and may mutate `task_plan.md` and
`progress.md` that belong to another session (issue #195).

Set `PLANNING_DISABLED=1` to disable all planning-with-files hooks for that
invocation only:

```bash
PLANNING_DISABLED=1 codex exec -o review.md '$code-review review this branch'
PLANNING_DISABLED=1 codex exec -C <repo> -s read-only '<research prompt>'
```

With the variable set, every hook (SessionStart, UserPromptSubmit, PreToolUse,
PermissionRequest, PostToolUse, PreCompact, Stop) exits before reading the plan: no context
injection, no follow-up messages, no plan-file writes. PreToolUse exits silently
without adding planning context or a permission decision; Codex's normal permission
handling remains unchanged. Interactive sessions in
the same directory are unaffected. The same variable is honored by the
canonical Claude Code dispatchers (`inject-plan.sh`, `gate-stop.sh`,
`check-complete.sh`/`.ps1`), so it works for CI automation on any platform
whose hooks route through those scripts.

---

## Team Workflow

### Workspace Installation

A workspace installation keeps the scripts in your repository.

- Teammates share the same skill and hook scripts
- Each checkout has its own generated registrations
- Updates ship through normal git review

### Personal Installation

With personal installation (`~/.codex/`):

- You can use the skill across all projects
- You keep your setup even if you change repositories
- Existing global hooks may need manual merging

---

## Troubleshooting

### Hooks Not Running?

1. Check that neither user nor managed configuration explicitly sets `[features] hooks = false`.
2. Verify `.codex/hooks.json`, `~/.codex/hooks.json`, or an enabled plugin descriptor exists.
3. Restart Codex after adding or changing hooks.
4. Review and trust new or changed definitions through `/hooks`.

### Already Using Other Global Hooks?

That is fine, but do not overwrite your existing `~/.codex/hooks.json`. Merge the planning-with-files entries instead.

### Seeing Duplicate Hook Messages?

Avoid installing the same planning-with-files hooks in both places at once:

- workspace `.codex/hooks.json`
- global `~/.codex/hooks.json`
- the planning-with-files Codex plugin

If you enable both, Codex may run both sets of hooks and duplicate the reminders.

### macOS and Linux requirements

The POSIX hook commands require `python3` and `sh` on PATH. The other Codex Python hooks already use `python3`, so a working Python 3 installation is required for the full integration.

Keep only trusted executable directories on PATH. The hooks use Python with
`-EsB` to ignore `PYTHONPATH`, skip user site packages and avoid writing bytecode.

### Windows Support

Codex selects `commandWindows` on Windows. The standalone command runs Windows
PowerShell by absolute path, then invokes `pwf-hook.cmd` from the chosen install.
The encoded PowerShell command keeps paths containing spaces intact across
different Windows command interpreters. Review its source in
[`build-codex-hooks.py`](../scripts/build-codex-hooks.py). The shipped descriptor
uses `C:\Windows`. For another Windows directory, generate the file on that
machine without `--project` for personal use, or with `--project` for a workspace.

The launcher accepts an absolute `PYTHON_BIN`, then looks on PATH for `py.exe`
or `python.exe` and checks common Python installation locations. It avoids the
Microsoft Store `python3` alias. Install Git for Windows for the shell scripts
used by the adapters. The launcher can find Git Bash in its default locations
even when Git's `usr\bin` is missing from PATH. Without Git Bash, plan reminders
and Stop checks that rely on shell scripts may be unavailable.

---

## Learn More

- [Installation Guide](installation.md)
- [Quick Start](quickstart.md)
- [Workflow Diagram](workflow.md)

---

## Support

- **GitHub Issues:** https://github.com/OthmanAdi/planning-with-files/issues
- **OpenAI Codex Hooks Docs:** https://developers.openai.com/codex/hooks
- **OpenAI Codex Skills Docs:** https://developers.openai.com/codex/skills

### Multiple named plans in one project

As of v3.17.1, a project with more than one live named plan requires `PLAN_ID` for each Codex session, whether or not `.planning/sessions/` exists. Set the pin in the environment that launches the host. Exporting it inside a tool subprocess cannot change an already-running host. A shared `.planning/.active_plan` pointer cannot select a plan for that session.

When no pin is available, UserPromptSubmit explains the ambiguity and injects no plan. Per-tool and PreCompact hooks remain quiet, and Stop allows the session to end without evaluating a guessed plan. Explicit pins, single named plans and legacy root plans remain supported.
