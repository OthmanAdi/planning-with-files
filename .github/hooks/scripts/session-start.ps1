# planning-with-files: Session start hook for GitHub Copilot (PowerShell)
# With a plan: injects the selected plan and recent progress, like the other hosts.
# Without a plan: injects SKILL.md so Copilot knows the planning workflow.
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
$SkillDir = ".github/skills/planning-with-files"

# The shared injector selects the plan (PLAN_ID, a named plan or the root file).
# When it refuses, do not show the root plan in its place.
$Context = ""
$Injected = $false
$Injector = "$SkillDir/scripts/inject-plan.py"
if (Test-Path $Injector) {
    # The injector keeps its cache under HOME, which native Windows does not set.
    if (-not $env:HOME) { $env:HOME = $env:USERPROFILE }
    # python3 may be a Windows Store alias. Use the first working interpreter.
    foreach ($Python in 'python3', 'python') {
        if (-not (Get-Command $Python -ErrorAction SilentlyContinue)) { continue }
        try {
            $Lines = & $Python -I -X utf8 -B $Injector --context=userprompt 2>$null
            $Injected = $LASTEXITCODE -eq 0
        } catch { }
        if ($Injected) {
            $Context = $Lines -join "`n"
            break
        }
    }
}
if (-not $Context) {
    if ($Injected) {
        # A plan exists, but the injector refused it without a message.
        if ((Test-Path $PlanFile) -or (Test-Path ".planning/*/task_plan.md")) {
            $Context = "[planning-with-files] Resolve the selected task and read its task_plan.md, progress.md and findings.md before proceeding."
        }
    } elseif (Test-Path $PlanFile) {
        # Older skill copy or unusable Python: read the plan header.
        $Context = (Get-Content $PlanFile -TotalCount 5 -Encoding UTF8 -ErrorAction SilentlyContinue) -join "`n"
    }
}

# No plan yet — inject SKILL.md so Copilot knows the planning workflow and templates
if (-not $Context -and -not (Test-Path $PlanFile) -and (Test-Path "$SkillDir/SKILL.md")) {
    $Context = Get-Content "$SkillDir/SKILL.md" -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
}

if (-not $Context) {
    Write-Output '{}'
    exit 0
}

# Copilot reads sessionStart context from the top-level additionalContext field.
$output = @{
    additionalContext = $Context
}
$output | ConvertTo-Json -Compress
exit 0
