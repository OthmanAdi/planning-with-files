# Windows Setup

Windows-specific installation and usage notes.

---

## Installation on Windows

### Via winget (Recommended)

Claude Code supports Windows Package Manager:

```powershell
winget install Anthropic.ClaudeCode
```

Then install the skill:

```
/plugin marketplace add OthmanAdi/planning-with-files
/plugin install planning-with-files@planning-with-files
```

### Local Plugin Development

```powershell
git clone https://github.com/OthmanAdi/planning-with-files.git
claude --plugin-dir .\planning-with-files
```

`--plugin-dir` is session-only. Marketplace installs are managed by Claude Code under `%USERPROFILE%\.claude\plugins\cache\`; do not clone into or edit that cache.

### Skills Only

```powershell
git clone https://github.com/OthmanAdi/planning-with-files.git
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.claude\skills" | Out-Null
Copy-Item -Recurse planning-with-files\skills\planning-with-files $env:USERPROFILE\.claude\skills\
```

---

## Path Differences

| Unix/macOS | Windows |
|------------|---------|
| `~/.claude/skills/` | `%USERPROFILE%\.claude\skills\` |
| `~/.claude/plugins/cache/` | `%USERPROFILE%\.claude\plugins\cache\` |
| Local checkout passed to `--plugin-dir` | Any explicit Windows path, including paths with spaces |

---

## Shell Script Compatibility

Plan injection in the Claude Code plugin and standalone hooks has two routes. The fast path (`scripts/inject-plan.py`) runs under any CPython 3.6 or newer the hook finds. The reference route (`scripts/inject-plan.sh`), used when the fast path is off or cannot answer, needs CPython 3.8 or newer. Git for Windows ships no Python. When neither route has a usable interpreter, UserPromptSubmit prints one fixed notice and injects no plan bytes.

The Claude Code plugin also runs ordinary Stop checks in one Python process to reduce startup time under Git Bash. If the Python hook cannot start, the shell receives the original Stop event. Set `PWF_FAST_PATH=0` to compare the shell route. [Tracked Stop checks](tracked-stop.md) always run in the shell and leave the plan and counters untouched.

The helper scripts (`init-session.sh`, `check-complete.sh`) are bash scripts.

### Option 1: Use Git Bash

If you have Git for Windows installed, run scripts in Git Bash:

```bash
./scripts/init-session.sh
```

### Option 2: Use WSL

```bash
wsl ./scripts/init-session.sh
```

### Option 3: Native PowerShell

`init-session.ps1` is the PowerShell twin of the shell initializer. Since v3.19.0 it supports the same named-plan flow for parallel sessions:

```powershell
.\scripts\init-session.ps1                       # legacy root mode: task_plan.md next to your code
.\scripts\init-session.ps1 "Backend Refactor"    # named plan under .planning\<date>-backend-refactor\
.\scripts\init-session.ps1 -PlanDir              # named plan with a generated untitled-<id> slug
.\scripts\set-active-plan.ps1 -List              # list named plans and the shared pointer
```

A positional project name creates a named plan, matching `init-session.sh`. The Cursor native PowerShell hooks still read only the root `task_plan.md`, so use zero-argument root mode there if you rely on hook injection.

### Option 4: Manual alternative

Instead of running scripts, manually create the files:

```powershell
# Copy templates to current directory
Copy-Item templates\task_plan.md .
Copy-Item templates\findings.md .
Copy-Item templates\progress.md .
```

---

## Hook Commands

The PWF plugin requires Git Bash on Windows. Install [Git for Windows](https://gitforwindows.org/) and make sure Claude Code can find Git Bash. PowerShell helpers are available for manual planning operations.

Since v3.32.1, the six plugin hooks use a single shell command with a quoted plugin path. This lets Git Bash find `sh` even when the parent Windows PATH omits Git’s `usr\bin` directory. Earlier versions asked Claude Code to launch `sh` directly, which could fail before the hook started.

If you see an executable lookup error, check the installed plugin version and Git Bash discovery, then restart Claude Code. A PowerShell-only environment cannot run these shell hooks. See [Claude Code’s hook execution rules](https://code.claude.com/docs/en/hooks#exec-form-and-shell-form).

---

## Common Windows Issues

### Path separators

If you see path errors, ensure you're using the correct separator:

```powershell
# Windows
$env:USERPROFILE\.claude\skills\

# Not Unix-style
~/.claude/skills/
```

### Line endings

If templates appear corrupted, check line endings:

```powershell
# Convert to Windows line endings if needed
(Get-Content template.md) | Set-Content -Encoding UTF8 template.md
```

### Permission errors

Run PowerShell as Administrator if you get permission errors:

```powershell
# Right-click PowerShell → Run as Administrator
```

---

## Terminal Recommendations

For best experience on Windows:

1. **Windows Terminal** - Modern terminal with good Unicode support
2. **Git Bash** - Unix-like environment on Windows
3. **WSL** - Full Linux environment

---

## Need Help?

Open an issue at [github.com/OthmanAdi/planning-with-files/issues](https://github.com/OthmanAdi/planning-with-files/issues).
