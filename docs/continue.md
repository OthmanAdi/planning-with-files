# Continue setup

Use the [Continue prompt](https://docs.continue.dev/customize/deep-dives/prompts) in VS Code or JetBrains. It pairs `prompts/planning-with-files.prompt` with the helper scripts and templates under `skills/planning-with-files/` in the same `.continue` directory.

## Installation

Clone the repository outside your project. Keep the same shell open for the copy step.

```bash
git clone https://github.com/OthmanAdi/planning-with-files.git
PWF_SOURCE="$PWD/planning-with-files/.continue"
```

Choose one location. Review any existing copies of this skill and prompt before replacing them.

### Project installation

Change to the root of the project you trust. These commands also work if you already have a `.continue` directory.

```bash
mkdir -p "$PWD/.continue/skills" "$PWD/.continue/prompts"
cp -R "$PWF_SOURCE/skills/planning-with-files" "$PWD/.continue/skills/"
cp "$PWF_SOURCE/prompts/planning-with-files.prompt" "$PWD/.continue/prompts/"
PWF_SKILL_DIR="$PWD/.continue/skills/planning-with-files"
```

### Global installation

```bash
mkdir -p "$HOME/.continue/skills" "$HOME/.continue/prompts"
cp -R "$PWF_SOURCE/skills/planning-with-files" "$HOME/.continue/skills/"
cp "$PWF_SOURCE/prompts/planning-with-files.prompt" "$HOME/.continue/prompts/"
PWF_SKILL_DIR="$HOME/.continue/skills/planning-with-files"
```

## Usage

Reload the IDE and type `/planning-with-files` in Continue. Include the task and, if Continue cannot identify the prompt's location, the absolute path to the skill you installed. A global prompt should always use the global scripts, even when the project contains another copy.

Continue has no planning lifecycle hooks. Resume the selected plan, reread `task_plan.md` before decisions and update the planning files as you work. Named plans live under `.planning/<id>/` in your project. A legacy plan uses the project root.

## Helper scripts

From the target project root, use the `PWF_SKILL_DIR` assignment for your install above. In a new shell, repeat that assignment first. Create a named plan only for a new task.

```bash
sh "$PWF_SKILL_DIR/scripts/init-session.sh" "Task name"
```

Save the printed `PLAN_ID`. To check progress on that plan, substitute its exact ID below and read the reported phase counts. The default check is advisory.

```bash
export PLAN_ID='paste-the-printed-id-here'
sh "$PWF_SKILL_DIR/scripts/check-complete.sh" "$PWD/.planning/$PLAN_ID/task_plan.md"
```

Only on explicit request, read same-project local agent session records for aggregate counts.

```bash
# Example for a Claude Code history request on this project
python3 -I "$PWF_SKILL_DIR/scripts/session-catchup.py" --metadata --runtime claude "$PWD"
```

Use `--replay` only for an explicitly requested, bounded nonce-framed replay. Bare invocation does not inspect agent session stores.
