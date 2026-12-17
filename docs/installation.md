# Installation Guide

Complete installation instructions for planning-with-files.

## Quick Install (Recommended)

In a Claude Code session, run these two commands.

```text
/plugin marketplace add OthmanAdi/planning-with-files
/plugin install planning-with-files@planning-with-files
```

The plugin is now installed. When a project has no active plan, its startup hook is intentionally silent.

---

## What Each Install Route Actually Ships

Not every route delivers every surface. This matrix is the difference between "installed" and "fully working":

| Route | SKILL.md + scripts + templates | Slash commands (`/plan-goal`, `/plan-loop`, `/plan-attest`, `/plan-doctor`) | Hooks (plan injection, Stop check, PreCompact) |
|---|---|---|---|
| Plugin: `/plugin marketplace add` + `/plugin install` | Yes | **Yes** | **Yes**, through plugin-level lifecycle hooks, including quiet `SessionStart` recovery |
| Qoder CLI plugin: `qoder plugins marketplace add` + `qoder plugins install` | Yes | No (Claude-specific command prompts are excluded) | **Yes**, through Qoder CLI lifecycle hooks, including `SessionStart`, `PreCompact`, and the Stop gate |
| `npx skills add OthmanAdi/planning-with-files` | Yes | No (`commands/` is not copied) | Activation-scoped frontmatter hooks after the skill is invoked; no `SessionStart` |
| ClawHub / manual skill copy to `~/.claude/skills/` | Yes | No | Activation-scoped frontmatter hooks after the skill is invoked; no `SessionStart` |
| OpenCode: `npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g` plus the [plugin config for your OpenCode version](opencode.md#2-the-plugin) (`plugins` on v2, `plugin` on v1) | Yes | `/pwf`, `/pwf-status` after copying the two command files from `.opencode/commands/` | **Yes**, native hooks for plan injection, write reminders, compaction and an idle gate |
| Hermes Agent: `hermes skills install OthmanAdi/planning-with-files/.hermes/skills/planning-with-files` + `hermes plugins install OthmanAdi/planning-with-files/.hermes/plugins/planning-with-files` | Yes (the `.hermes` bundle; the canonical path is refused by Hermes' skills-guard scanner) | Hermes commands `/pwf`, `/pwf-status`, `/plan-status` | **Yes**, native plugin hooks `pre_llm_call`, `post_tool_call`, `pre_verify` (gate); see [docs/hermes.md](hermes.md) |
| DeepSeek Harness: `npx skills add OthmanAdi/planning-with-files --skill planning-with-files -g` (lands in `~/.agents/skills/`, which dsh reads) + `dsh plugin --profile web add dsh-planning-with-files` | Yes | `/pwf`, `/pwf-status`, registered by the plugin | **Yes**, native plugin listeners `agent/pre-step`, `tools/post-execute`, `session/event` with `compaction/end`, `agent/turn-stopping` gate. See [docs/deepseek-harness.md](deepseek-harness.md) |

Two conditions can leave a standalone skill route without active hooks:

1. **Project trust.** A project-level install (`.claude/skills/` inside the repo) only activates after the project's trust dialog is accepted (`hasTrustDialogAccepted`). Headless or scripted sessions that never accepted trust load no project skills, and nothing prints an error.
2. **Skill invocation.** Standalone `SKILL.md` hooks are activation-scoped. They register after Claude invokes the skill for that session. The plugin route registers its lifecycle descriptor at startup.

For Claude Code hooks that start with the session, install the plugin. Run `/planning-with-files:plan-doctor` in the project to check plan selection, injection and latency.

For the standalone installation below, stay in your project root and run the installed helper. If your installer used a different location, substitute the absolute path to the skill you installed.

```bash
sh "$HOME/.claude/skills/planning-with-files/scripts/plan-doctor.sh"
```

---

## Reliability Tip: Belt-and-Suspenders Trigger

Skill descriptions trigger probabilistically — in our July 2026 benchmark, unforced engagement was 60-67%, while an always-loaded rules-file instruction engaged 100% of the time. If you want the skill to fire every time a task is complex, add one line to your project's `CLAUDE.md` (or global `~/.claude/CLAUDE.md`):

```markdown
When a task needs 3+ steps or 5+ tool calls, invoke the planning-with-files skill first and keep task_plan.md current.
```

The skill description still handles discovery; the rules line makes engagement deterministic. Both together cost nothing when no complex task is running.

---

## Installation Methods

### 1. Claude Code Plugin (Recommended)

In a Claude Code session, run these commands.

```text
/plugin marketplace add OthmanAdi/planning-with-files
/plugin install planning-with-files@planning-with-files
```

**Advantages:**
- Automatic updates
- Proper hook integration
- Full feature support

---

### 2. Qoder Plugin

The native integration targets **Qoder CLI**. Hooks require Bash and Python 3.10 or newer. On Windows, install Git for Windows and make its Bash available on `PATH`; the launcher probes `python3`, `python`, then `py -3`, skipping nonworking interpreters such as the Microsoft Store alias.

Install through Qoder CLI:

```bash
qoder plugins marketplace add OthmanAdi/planning-with-files
qoder plugins install planning-with-files@planning-with-files
qoder plugins list
```

Restart Qoder CLI or run `/plugins reload` after installation. To validate the source checkout separately:

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git
cd planning-with-files
qoder plugins validate .
```

Qoder loads the canonical planning skill and `hooks/qoder-hooks.json`. The hooks recover planning context at startup, inject it for prompts and tool calls, display compaction reminders, and block Stop in opt-in gated mode. The Qoder adapter maps an incomplete gated plan to exit code 2 with the reason on stderr, as required by the CLI. Plain advisory plans can still stop. The repository's Claude-specific slash command prompts are excluded from this plugin.

Qoder IDE plugin import is a separate surface. Its lifecycle hook contract differs from the CLI; IDE hook execution and completion gating have not been validated for this package. Use the CLI route above for the native integration.

Official references: [Qoder CLI plugins](https://docs.qoder.com/cli/plugins), [CLI hooks](https://docs.qoder.com/cli/hooks), and [IDE hooks](https://docs.qoder.com/extensions/hooks).

### 3. Local Plugin Development

For a local checkout, use Claude Code's supported session-only plugin path:

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git
claude --plugin-dir ./planning-with-files
```

---

### 4. Standalone Installation (Skill Only)

If you only want the skill without the full plugin structure:

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git
mkdir -p ~/.claude/skills
cp -r planning-with-files/skills/planning-with-files ~/.claude/skills/
```

---

### 5. One-Line Installer (Skills Only)

Extract just the skill directly into your current directory:

```bash
curl -L https://github.com/OthmanAdi/planning-with-files/archive/master.tar.gz | tar -xzv --strip-components=2 "planning-with-files-master/skills/planning-with-files"
```

Then move `planning-with-files/` to `~/.claude/skills/`.

---

## Installing a language variant

The workflow ships in Arabic, German, Spanish and both Chinese scripts alongside English. Each is its own skill, installed by name:

```bash
npx skills add OthmanAdi/planning-with-files --skill planning-with-files-de -g
```

Installing a translation does not install the English skill, and installing English does not pull in any translation. See [languages.md](languages.md) for the full table, the repository layout, and how the language commands behave on the plugin route.

## Verifying Installation

After installation, verify the intended route:

1. For a plugin install, run `claude plugin list`, then inspect the plugin in `/plugin` or `/hooks`.
2. Start a new Claude Code session in a project with an active plan and confirm that planning context is restored.
3. In a project without an active plan, expect no startup message.
4. For a standalone skill install, invoke `/planning-with-files`; its hooks are activation-scoped to that session.

---

## Updating

### Plugin Installation

```bash
/plugin update planning-with-files@planning-with-files
```

### Qoder Plugin Installation

```bash
qoder plugins marketplace update planning-with-files
qoder plugins update planning-with-files@planning-with-files
```

### Local Plugin Checkout

Update the checkout you pass to `claude --plugin-dir`, then start a new session.

### Skills Only

Keep a copy of the current installed directory and note its version before updating. For a package manager or skill installer, use the same installer and skill name. For a manual copy or archive, unpack a fresh version separately and replace only the installed skill after checking for local edits. A copied directory has no Git history of its own.

If you installed from a clone, update the source checkout at your chosen ref and repeat the original copy step. Restart the host, check the selected plan and inspect its status. Restore the saved skill directory if needed. Leave project planning files in place.

---

## Uninstalling

### Plugin

```bash
/plugin uninstall planning-with-files@planning-with-files
```

### Qoder Plugin

```bash
qoder plugins uninstall planning-with-files@planning-with-files
qoder plugins marketplace remove planning-with-files
```

### Skills Only

```bash
rm -rf ~/.claude/skills/planning-with-files
```

---

## Requirements

- Plan injection in the Claude Code plugin and standalone hooks has two routes. The fast path (`scripts/inject-plan.py`) runs under any CPython 3.6 or newer the hook finds. The reference route (`scripts/inject-plan.sh`), used when the fast path is off or cannot answer, needs CPython 3.8 or newer. Git for Windows ships no Python. When neither route has a usable interpreter, UserPromptSubmit prints one fixed notice and injects no plan bytes.

- **Claude Code plugin lifecycle:** tested against the current stable release. No older minimum is claimed without a compatibility receipt.
- **Standalone skill:** core file-based planning remains available, but hooks register only after the skill is invoked.

---

## Platform-Specific Notes

### Windows

See [docs/windows.md](windows.md) for Windows-specific installation notes.

### Cursor

See [docs/cursor.md](cursor.md) for Cursor IDE installation.

### Codex

See [docs/codex.md](codex.md) for Codex IDE installation.

### Qoder

Use the Qoder CLI plugin commands above. Lifecycle hooks require Bash and Python 3.10 or newer; IDE lifecycle behavior remains unverified.

### OpenCode

See [docs/opencode.md](opencode.md) for OpenCode IDE installation.

### OpenClaw

See [docs/openclaw.md](openclaw.md) for the ClawHub and local install routes.

### Continue

See [docs/continue.md](continue.md) for project and global prompt installation.

### DeepSeek Harness

See [docs/deepseek-harness.md](deepseek-harness.md) for DeepSeek Harness (`dsh`) installation.

---

## Need Help?

If installation fails, check [docs/troubleshooting.md](troubleshooting.md) or open an issue at [github.com/OthmanAdi/planning-with-files/issues](https://github.com/OthmanAdi/planning-with-files/issues).
