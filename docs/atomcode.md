# AtomCode Setup

How to use planning-with-files with [AtomCode](https://github.com/atomgit-atomcode/atomcode), an open-source terminal coding agent.

AtomCode reads the shared Agent Skills folders, so the standard install works as it is. It can also install this repository as a plugin, which adds automatic plan context. Checked with AtomCode 5.3.1 on Linux.

---

## Installation (standard Agent Skills)

For your user account:

```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g
```

This installs to `~/.agents/skills/planning-with-files/`.

For one project, run the same command from the project root without `-g`. It installs to `.agents/skills/planning-with-files/`, which you can commit for your team.

Start a new AtomCode session and run `/planning-with-files`, or ask the agent to plan the task and save its progress.

With this route no lifecycle hooks run. AtomCode ignores the `hooks:` block in `SKILL.md`, so the agent reads the plan when the skill tells it to.

---

## Installation (plugin, adds automatic plan context)

AtomCode needs the full repository URL:

```bash
atomcode plugin marketplace add https://github.com/OthmanAdi/planning-with-files
atomcode plugin install planning-with-files@planning-with-files
atomcode plugin trust planning-with-files
```

AtomCode does not run plugin hooks until you trust them. The trust covers the plugin's current files, so run the `trust` command again after an update.

Use this route or the standard one. With both, the skill is listed twice.

### What the plugin hooks do in AtomCode

| Hook | In AtomCode |
|------|-------------|
| `SessionStart` | Works. The selected plan is added to the context. |
| `UserPromptSubmit` | Works. The selected plan is added to each prompt. |
| `PreToolUse`, `PostToolUse` | Do not run. The matchers use Claude Code tool names such as `Write`, and AtomCode's tools have other names such as `write_file`. There is no progress reminder after a write. |
| `PreCompact` | Does not run. AtomCode has no such event. |
| `Stop` | Runs, but AtomCode ignores a block decision. **Gated mode cannot keep the agent working.** |

Check the phases yourself before you accept a result, or ask the agent to run `check-complete.sh`.

### Slash commands

Use `/planning-with-files`. The other plugin commands, such as `/pwf` and `/plan-doctor`, load but call helpers through `${CLAUDE_PLUGIN_ROOT}`. AtomCode sets that variable for hooks only, so those helper paths do not resolve. `/plan` and `/status` are AtomCode's own commands.

### Editors (ACP)

Sessions started with `atomcode acp` did not list the plugin's skill in our check. Use the standard install there.

---

## Update and remove

Standard install: run the install command again to update. To remove it from your user account:

```bash
npx skills remove planning-with-files -g
```

For a project install, run the same command from the project root without `-g`.

Update the plugin, then trust the new files:

```bash
atomcode plugin marketplace update planning-with-files
atomcode plugin trust planning-with-files
```

Remove the plugin:

```bash
atomcode plugin uninstall planning-with-files@planning-with-files
atomcode plugin marketplace remove planning-with-files
```

---

## More

- AtomCode documentation: [skills](https://atomcode.atomgit.com/docs/en/skills.html) and [plugins](https://atomcode.atomgit.com/docs/en/plugins.html)
- Plan files and daily use: [workflow](workflow.md)
