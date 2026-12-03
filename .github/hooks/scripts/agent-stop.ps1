# planning-with-files: Agent stop hook for GitHub Copilot (PowerShell)
# Checks if all phases in task_plan.md are complete.
# Injects continuation context if phases are incomplete.
# Always exits 0 — outputs JSON to stdout.

# Read stdin (required — Copilot pipes JSON to stdin)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$InputData = [Console]::In.ReadToEnd()

if ($env:PLANNING_DISABLED -eq '1') {
    Write-Output '{}'
    exit 0
}

$PlanFile = "task_plan.md"

if (-not (Test-Path $PlanFile)) {
    Write-Output '{}'
    exit 0
}

$checker = Join-Path $PSScriptRoot '../../skills/planning-with-files/scripts/check-complete.ps1'
if (-not (Test-Path -LiteralPath $checker -PathType Leaf)) {
    # In the source checkout the canonical skill lives at the repository root.
    $checker = Join-Path $PSScriptRoot '../../../skills/planning-with-files/scripts/check-complete.ps1'
}
if (-not (Test-Path -LiteralPath $checker -PathType Leaf)) { Write-Output '{}'; exit 0 }
$counts = & $checker -PhaseCounts -PlanFile $PlanFile
if ($counts -isnot [string] -or $counts -notmatch '^([1-9][0-9]*) ([0-9]+)$') { Write-Output '{}'; exit 0 }
$TOTAL = $Matches[1]
$COMPLETE = $Matches[2]

if ($COMPLETE -eq $TOTAL) {
    $msg = "[planning-with-files] ALL PHASES COMPLETE ($COMPLETE/$TOTAL). If the user has additional work, add new phases to task_plan.md before starting."
    $output = @{
        hookSpecificOutput = @{
            hookEventName = "AgentStop"
            additionalContext = $msg
        }
    }
    $output | ConvertTo-Json -Depth 3 -Compress
    exit 0
}

$msg = "[planning-with-files] Task incomplete ($COMPLETE/$TOTAL phases done). Update progress.md, then read task_plan.md and continue working on the remaining phases."
$output = @{
    hookSpecificOutput = @{
        hookEventName = "AgentStop"
        additionalContext = $msg
    }
}
$output | ConvertTo-Json -Depth 3 -Compress
exit 0
