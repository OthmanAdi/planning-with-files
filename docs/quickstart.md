# Quick Start Guide

Follow these 5 steps to use the planning-with-files pattern.

---

## Step 1: Invoke the Skill and Describe Your Task

**When:** Before starting any work on a complex task

With the Claude Code plugin, run `/planning-with-files:plan` or `/planning-with-files:start` and describe your task. The [built-in plan command](https://code.claude.com/docs/en/commands) opens Claude Code's own Plan Mode. For a standalone Claude skill, use `/planning-with-files`.

Resume the selected plan if it exists. For a new task, the skill creates three files in the selected plan directory.

- `task_plan.md` — Phases and progress tracking
- `findings.md` — Research and discoveries
- `progress.md` — Session log and test results

If the task is already clear from the conversation, you can invoke the command without repeating it.

For a manual setup, stay in the project root and set `PWF_SKILL_DIR` to the absolute path of your installed skill. The examples below use the [standalone Claude installation](installation.md#4-standalone-installation-skill-only). To create a new legacy plan in the root, omit the task name.

```bash
PWF_SKILL_DIR="$HOME/.claude/skills/planning-with-files"
# List the available options without creating files or changing the active plan
sh "$PWF_SKILL_DIR/scripts/init-session.sh" --help

# Create the three root files
sh "$PWF_SKILL_DIR/scripts/init-session.sh"
# Then fill in the Goal section in task_plan.md
```

---

## Step 2: Plan Your Phases

**When:** Right after creating the files

**Action:** Break your task into 3-7 phases in `task_plan.md`

**Example:**
```markdown
### Phase 1: Requirements & Discovery
- [ ] Understand user intent
- [ ] Research existing solutions
- **Status:** in_progress

### Phase 2: Implementation
- [ ] Write core code
- **Status:** pending
```

**Update:**
- `task_plan.md`: Define your phases
- `progress.md`: Note that planning is complete

---

## Step 3: Work and Document

**When:** Throughout the task

**Action:** As you work, update files:

| What Happens | Which File to Update | What to Add |
|--------------|---------------------|-------------|
| You research something | `findings.md` | Add to "Research Findings" |
| You view 2 browser/search results | `findings.md` | **MUST update** (2-Action Rule) |
| You make a technical decision | `findings.md` | Add to "Technical Decisions" with rationale |
| You complete a phase | `task_plan.md` | Change status: `in_progress` → `complete` |
| You complete a phase | `progress.md` | Log actions taken, files modified |
| An error occurs | `task_plan.md` | Add to "Errors Encountered" table |
| An error occurs | `progress.md` | Add to "Error Log" with timestamp |

**Example workflow:**
```
1. Research → Update findings.md
2. Research → Update findings.md (2nd time - MUST update now!)
3. Make decision → Update findings.md "Technical Decisions"
4. Implement code → Update progress.md "Actions taken"
5. Complete phase → Update task_plan.md status to "complete"
6. Complete phase → Update progress.md with phase summary
```

---

## Optional: Split Large or Unrelated Topics

For one focused task, the three root files are enough. For several unrelated
tasks in the same repository, use an isolated plan directory so each topic has
its own `task_plan.md`, `findings.md`, and `progress.md`:

```bash
sh "$PWF_SKILL_DIR/scripts/init-session.sh" backend-refactor
# Copy the printed PLAN_ID=… value exactly (including any -2/-3 reuse suffix).
BACKEND_PLAN_ID='paste-the-printed-PLAN_ID-here'
sh "$PWF_SKILL_DIR/scripts/init-session.sh" production-incident
# Select the first plan for helpers and hosts launched from this shell.
export PLAN_ID="$BACKEND_PLAN_ID"
```

Do not rebuild the first plan's ID from today's date or the slug alone. The
initializer prints the real `PLAN_ID`, and reusing a name appends `-2`, `-3`,
and so on. The initializer updates a shared active-plan pointer. The resolver
uses it only when exactly one named plan exists. With two or more plans an unset `PLAN_ID` is ambiguous and
resolves to nothing, so each host must export `PLAN_ID=<printed id>` and
update it when switching; the pin overrides the pointer. For concurrent
sessions, set a different `PLAN_ID` in each host's environment before
starting it, using the exact ID printed by initialization.
In PowerShell use `$env:PLAN_ID = 'the-printed-id'`; in a POSIX shell use
`export PLAN_ID=the-printed-id`. Setting it inside one tool subprocess does not
change an already-running host. Use separate worktrees if per-task host pins are
unavailable. `PWF_PLAN_ROOT` chooses a project, not a task within that project.

On recovery, resolve the selected plan first and read all three files from that
directory. Do not substitute a root `task_plan.md` for a selected named plan.
When several agents share one task, keep one owner for the plan and summaries;
workers append to their own ledgers or assigned files.

### Share one workspace across repositories

From a child repository, pass the workspace directory explicitly when creating
a named plan. The initializer writes the plan and `.planning/.active_plan` in
that workspace. It also reads the workspace's `.mode` for the new plan.

```sh
export PWF_PLAN_ROOT="/work/shared"
sh "$PWF_SKILL_DIR/scripts/init-session.sh" --plan-root "$PWF_PLAN_ROOT" --gated "API migration"
export PLAN_ID='paste-the-printed-PLAN_ID-here'
```

```powershell
$env:PWF_PLAN_ROOT = 'C:\work\shared'
& "$env:PWF_SKILL_DIR\scripts\init-session.ps1" -PlanRoot $env:PWF_PLAN_ROOT -Gated "API migration"
$env:PLAN_ID = 'paste-the-printed-PLAN_ID-here'
```

Use the same `PWF_PLAN_ROOT` and `PLAN_ID` when starting each host that
should read this plan. Pass an existing absolute local directory without
links or `..` components. Use a project name or `--plan-dir` (`-PlanDir`)
to generate a name. An invalid root stops creation. Omitting the option
keeps creation in the current directory even if `PWF_PLAN_ROOT` is set.

For a long-running operational topic that shares the same root plan, keep
`progress.md` concise and move durable details into a topic handoff file:

```text
progress.md
  Runtime-wide timeline and short pointers

handoffs/backend-refactor.md
  Current state, commands, validation, risks, rollback, PR links
```

Use this pattern when a discussion spans multiple sessions, has many commands,
or needs a clean resume point without scanning the full timeline. Add one short
line to `progress.md` whenever the topic handoff changes, then put the details
in the handoff file.

For GitHub work, `progress.md` should usually record only the branch, commit,
PR URL, validation summary, and handoff file. Put the longer PR context,
remaining risks, and rollback notes in the topic handoff.

---

## Step 4: Re-read Before Decisions

Before major decisions, read the selected `task_plan.md`, `findings.md` and `progress.md` in full. Compare the next step with the latest request and the current work. Claude Code hooks can show a preview that omits earlier failures or later corrections.

---

## Step 5: Complete and Verify

**When:** When you think the task is done

**Action:** Verify completion:

1. **Check `task_plan.md`**: All phases should have `**Status:** complete`
2. **Check `progress.md`**: All phases should be logged with actions taken
3. **Check the selected plan.** For the manual root plan above, use this command. For a named plan, replace the last argument with `"$PWD/.planning/$PLAN_ID/task_plan.md"` after setting the exact ID.

   ```bash
   sh "$PWF_SKILL_DIR/scripts/check-complete.sh" "$PWD/task_plan.md"
   ```

Read the phase counts and unfinished items. The default check is advisory and can exit successfully with work still open. Opt-in gated mode can request continuation on supported hosts. Verify each promised result against the deliverable and report any gaps.

The planning files are working memory, not a tracked deliverable: they are gitignored and are not archived automatically. See [After Completion: What Happens to the Plan Files](workflow.md#after-completion-what-happens-to-the-plan-files) for the intended lifecycle and how to keep a completed plan if you want one.

---

## Quick Reference: When to Update Which File

```
┌─────────────────────────────────────────────────────────┐
│  task_plan.md                                            │
│  Update when:                                            │
│  • Starting task (create it first!)                      │
│  • Completing a phase (change status)                    │
│  • Making a major decision (add to Decisions table)     │
│  • Encountering an error (add to Errors table)          │
│  • Re-reading before decisions (automatic via hook)      │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│  findings.md                                             │
│  Update when:                                            │
│  • Discovering something new (research, exploration)    │
│  • After 2 view/browser/search operations (2-Action!)   │
│  • Making a technical decision (with rationale)          │
│  • Finding useful resources (URLs, docs)                 │
│  • Viewing images/PDFs (capture as text immediately!)   │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│  progress.md                                             │
│  Update when:                                            │
│  • Starting a new phase (log start time)                 │
│  • Completing a phase (log actions, files modified)      │
│  • Running tests (add to Test Results table)            │
│  • Encountering errors (add to Error Log with timestamp)│
│  • Resuming after a break (update 5-Question Check)     │
└─────────────────────────────────────────────────────────┘
```

---

## Common Mistakes to Avoid

| Don't | Do Instead |
|-------|------------|
| Start work without creating `task_plan.md` | Always create the plan file first |
| Forget to update `findings.md` after 2 browser operations | Set a reminder: "2 view/browser ops = update findings.md" |
| Skip logging errors because you fixed them quickly | Log ALL errors, even ones you resolved immediately |
| Repeat the same failed action | If something fails, log it and try a different approach |
| Only update one file | The three files work together - update them as a set |

---

## Next Steps

- See [examples/README.md](../examples/README.md) for complete walkthrough examples
- See [workflow.md](workflow.md) for the visual workflow diagram
- See [troubleshooting.md](troubleshooting.md) if you encounter issues
