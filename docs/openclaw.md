# OpenClaw setup

Install the skill in the active [OpenClaw](https://openclaw.ai) workspace or share it across workspaces. The skill includes templates, helper scripts and the planning workflow.

## Install from ClawHub

Use the [OpenClaw skills CLI](https://docs.openclaw.ai/cli/skills) with the owner and slug from the [Planning with Files listing](https://clawhub.ai/othmanadi/skills/planning-with-files).

```bash
openclaw skills install @othmanadi/planning-with-files
```

The default destination is the active agent's workspace `skills/` directory. Add `--agent <id>` to target a specific agent or `--global` for the shared managed skills directory. A workspace copy takes precedence over a shared copy.

If you use the separate [ClawHub CLI](https://docs.openclaw.ai/clawhub/cli), run `clawhub install @othmanadi/planning-with-files` from the target workspace instead.

## Install from a local checkout

For a manual install, clone the repository outside the workspace and choose one destination. The source directory contains the English skill.

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git
openclaw skills install ./planning-with-files/skills/planning-with-files
```

For a shared install, add `--global` to the second command. To use a downloaded archive, extract it first and pass the directory containing `SKILL.md`.

## Verify the installation

```bash
openclaw skills info planning-with-files
```

Check the reported location and eligibility for the intended agent. If you selected an agent during installation, pass the same `--agent <id>` here. With a remote Gateway, the reported inventory belongs to that Gateway.

## Usage

Start a new OpenClaw session and ask it to use planning-with-files for your task. Resume an existing plan before creating one. Track phases in `task_plan.md`, research in `findings.md` and test results in `progress.md`. A named plan keeps all three files together under `.planning/<id>/` in the project.

## Helper scripts

Run the helpers from the project root. For a workspace install where the project is the workspace, use the path below. For a shared install or a different project, set `PWF_SKILL_DIR` to the absolute skill directory you verified above.

```bash
PWF_SKILL_DIR="$PWD/skills/planning-with-files"
sh "$PWF_SKILL_DIR/scripts/init-session.sh" "Task name"
```

In PowerShell, the equivalent for a new task is

```powershell
$env:PWF_SKILL_DIR = Join-Path $PWD 'skills/planning-with-files'
& "$env:PWF_SKILL_DIR/scripts/init-session.ps1" "Task name"
```

Use the exact ID printed by the initializer to check the plan. Read the phase counts in the output. The default check is advisory.

```bash
export PLAN_ID='paste-the-printed-id-here'
sh "$PWF_SKILL_DIR/scripts/check-complete.sh" "$PWD/.planning/$PLAN_ID/task_plan.md"
```

## Optional configuration

To enable the skill explicitly, merge this setting into `~/.openclaw/openclaw.json`.

```json5
{
  skills: {
    entries: {
      "planning-with-files": {
        enabled: true
      }
    }
  }
}
```
