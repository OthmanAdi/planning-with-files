# planning-with-files: Stop hook for Cursor (PowerShell)
# Checks if all phases in task_plan.md are complete.
# Returns followup_message to auto-continue if phases are incomplete.
# Always exits 0 — uses JSON stdout for control.

# Issue #195 opt-out. The disabled branch reproduces this hook's own
# no-plan-file behaviour, so the Cursor protocol shape never changes.
if ($env:PLANNING_DISABLED -eq '1') { exit 0 }

# The OEM code page turns the em-dash into "-" and non-ASCII plan text into "?"
# on both Windows PowerShell 5.1 and pwsh; the plan reaches Cursor as UTF-8.
# ConstrainedLanguage may refuse the assignment, which only keeps the old bytes.
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

. (Join-Path $PSScriptRoot "resolve-plan-context.ps1")
$PlanContext = Resolve-CursorPlanContext
$PlanFile = if ($PlanContext.Directory) {
    Join-Path $PlanContext.Directory "task_plan.md"
} else {
    $null
}

if (-not $PlanFile -or -not (Test-Path -LiteralPath $PlanFile -PathType Leaf)) {
    exit 0
}

$checker = Join-Path $PSScriptRoot '../skills/planning-with-files/scripts/check-complete.ps1'
if (-not (Test-Path -LiteralPath $checker -PathType Leaf)) { exit 0 }
$counts = & $checker -PhaseCounts -PlanFile $PlanFile
if ($counts -isnot [string] -or $counts -notmatch '^([1-9][0-9]*) ([0-9]+)$') { exit 0 }
$TOTAL = $Matches[1]
$COMPLETE = $Matches[2]

if ($COMPLETE -eq $TOTAL) {
    # All phases complete: stay silent. Cursor submits a followup_message as
    # the next user message, so a finished plan must not produce one.
    exit 0
} else {
    Write-Host "{`"followup_message`": `"[planning-with-files] Task incomplete ($COMPLETE/$TOTAL phases done). Update progress.md, then read task_plan.md and continue working on the remaining phases.`"}"
    exit 0
}
