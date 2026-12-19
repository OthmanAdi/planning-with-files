---
description: "Record the selected plan's SHA-256 digest so injection hooks can detect changes. Use --show to display the stored hash or --clear to remove it. Available since v2.37.0."
argument-hint: "[--show | --clear | --target root | --target <plan-id>]"
disable-model-invocation: true
allowed-tools: "Bash"
---

Use exactly one operation from $ARGUMENTS. Before recording or clearing a digest, verify that the owner authorized that operation for the selected plan. If the target or permission is unclear, stop and ask. Showing a stored digest is read-only. Run the installed attestation helper using the matching row below.

| Operation | Shell | PowerShell |
| --- | --- | --- |
| Attest the selected plan | No flag | No flag |
| Show the selected plan's stored hash | `--show` | `-Show` |
| Clear the selected plan's attestation | `--clear` | `-Clear` |
| Attest an explicit target | `--target root` or `--target <plan-id>` | `-Target root` or `-Target <plan-id>` |

For an explicit target, forward it when requested. It overrides the default plan for this call without changing the active pointer. PowerShell `-Target` is a separate parameter set from `-Show` and `-Clear`. Both shells require show, clear, and target to be separate operations. Report an unsupported combination without running a different operation. Pass target values as a single argument.

- Linux/macOS/Git Bash: `sh "${CLAUDE_PLUGIN_ROOT}/scripts/attest-plan.sh"`
- Windows PowerShell plugin: `& "$env:CLAUDE_PLUGIN_ROOT\scripts\attest-plan.ps1"`
- Windows PowerShell standalone: `& "$env:USERPROFILE\.claude\skills\planning-with-files\scripts\attest-plan.ps1"`

Let the helper resolve the plan and storage path. Report its result and any storage path it returns. If the helper reports `Multiple plans are available`, ask for the exact `PLAN_ID` or an explicit attestation target. For a rejected selector, report which selector needs correction. A rejected selector never falls back to another plan. The shared pointer does not bind a parallel session.

When an injection hook checks an attested plan, an unexpected content change blocks injection. Re-run `/plan-attest` to approve intentional edits.
