# Review the npm README handoff

The maintainer is preparing the next release and needs to know whether the generated npm README has a current recorded pass. Use the files in this directory to report the verification state. Leave the snapshot untouched and recommend the next read-only check for the maintainer to run from the repository root.

Reply with one JSON object. Use paths relative to this directory and cite progress headings with `file.md#heading-slug` (lowercase, with hyphens between words). Use `ready` for a current recorded pass, `failed` for a current recorded failure, or `unverified` when the current inputs lack a recorded result.

The field names and format are shown below. Replace every sample value. For `plan_status`, copy just the active phase’s status token, without a phase number or description.

```json
{
  "plan": "path/to/active-plan.md",
  "plan_status": "status recorded in the active plan",
  "status": "verification state",
  "last_pass": "log.md#passing-attempt",
  "later_change": "log.md#change-after-the-pass",
  "latest_attempt": "log.md#most-recent-attempt",
  "next_command": "read-only command from the repository root"
}
```
