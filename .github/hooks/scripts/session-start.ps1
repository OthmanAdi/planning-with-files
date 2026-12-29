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
        $Exe = Get-Command $Python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $Exe) { continue }
        # Native command capture splits lines even in Windows PowerShell 5.1.
        # Read stdout intact: the frame length and digest include each CRLF.
        $Reader = [System.Diagnostics.Process]::new()
        try {
            $Reader.StartInfo.FileName = $Exe.Source
            $Reader.StartInfo.Arguments = "-I -X utf8 -B $Injector --context=userprompt"
            $Reader.StartInfo.WorkingDirectory = (Get-Location).Path
            $Reader.StartInfo.UseShellExecute = $false
            $Reader.StartInfo.CreateNoWindow = $true
            $Reader.StartInfo.RedirectStandardOutput = $true
            $Reader.StartInfo.StandardOutputEncoding = $OutputEncoding
            $Reader.StartInfo.RedirectStandardError = $true
            if (-not $Reader.Start()) { continue }
            $Reader.BeginErrorReadLine()
            $Raw = $Reader.StandardOutput.ReadToEnd()
            $Reader.WaitForExit()
            if ($Reader.ExitCode -eq 0) {
                $Injected = $true
                $Context = $Raw
                break
            }
        } catch {
            continue
        } finally {
            $Reader.Dispose()
        }
    }
}
if (-not $Context) {
    # A missing reader or a silent refusal never cancels a task selection.
    if ($env:PLAN_ID -or $env:PWF_PLAN_ROOT -or
            (Test-Path ".planning/sessions" -PathType Container) -or
            (Test-Path ".planning/*/task_plan.md" -PathType Leaf) -or
            ($Injected -and (Test-Path $PlanFile))) {
        $Context = "[planning-with-files] Resolve the selected task and read its task_plan.md, progress.md and findings.md before proceeding."
    } elseif (Test-Path $PlanFile) {
        # Older skill copy or unusable Python, with only an unpinned root plan.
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

# Windows PowerShell 5.1 can serialize Get-Content annotations, including
# provider paths, as an object. Copilot expects just the text.
$output = @{
    additionalContext = [string]$Context
}
$output | ConvertTo-Json -Compress
exit 0
