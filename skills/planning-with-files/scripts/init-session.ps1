# Initialize planning files for a new session
# Usage: .\init-session.ps1 [-Template TYPE] [project-name]
#        .\init-session.ps1 -PlanDir             # isolated plan with generated slug
#        .\init-session.ps1 -PlanRoot C:\workspace "API" # named plan in a shared workspace
#        .\init-session.ps1 -Autonomous        # v3 autonomous mode (opt-in)
#        .\init-session.ps1 -Gated             # v3 gated mode (opt-in, implies autonomous)
# Templates: default, quick, analytics
#
# v3 modes (opt-in): -Autonomous / -Gated write a .mode marker next to the plan,
# reset the .stop_blocks gate counter, clear stale gate markers, write a fresh
# 16-hex nonce for delimiter framing, and auto-attest the plan. With NO v3 switch
# and no .mode file, behavior is byte-equivalent to v2.43.0.

# Initialize planning files for a new session: creates task_plan.md, findings.md
# and progress.md. Use -Help / -h / -? to print usage without creating files.
# Unknown dash-prefixed switches are refused.
#
# Plain param binding, with no [CmdletBinding()] and no comment-based help
# block. Either one makes the host claim -? before this script runs, and a
# native Windows PowerShell 5.1 -File call then exits 0 with no output at all
# (#357). The usage text below replaces what Get-Help used to render.
param(
    [Alias('h', '?')]
    [switch]$Help,
    [string]$ProjectName = "project",
    [string]$Template = "default",
    # These abbreviations were unambiguous before -PlanRoot was added.
    [Alias('Pl', 'Pla', 'Plan')]
    [switch]$PlanDir,
    [switch]$Autonomous,
    [switch]$Gated,
    [switch]$Quick,
    [string]$PlanRoot
)

function Show-InitSessionUsage {
    @"
Usage: .\init-session.ps1 [-Template TYPE] [project-name]
       .\init-session.ps1 -Quick [project-name]
       .\init-session.ps1 -PlanDir
       .\init-session.ps1 -Autonomous
       .\init-session.ps1 -Gated

Options:
  -Template TYPE   Use the default, quick or analytics template.
  -Quick           Plan and verify one outcome in one phase.
  -PlanDir         Create an isolated plan directory without a name.
  -PlanRoot DIR    Create a named or -PlanDir plan in an existing absolute project directory.
  -Autonomous      Enable autonomous mode and plan attestation.
  -Gated           Enable autonomous mode with the completion gate.
  -Help, -h, -?    Print this help and exit without changing files.
"@
}

# Without [CmdletBinding()] the host no longer rejects unknown dash switches, so
# refuse them here. The shell twin exits non-zero on the same input.
$Unbound = @($MyInvocation.UnboundArguments)
if ($Unbound.Count -gt 0) {
    $Extra = $Unbound -join ' '
    [Console]::Error.WriteLine("Unknown switch: $Extra")
    [Console]::Error.WriteLine((Show-InitSessionUsage))
    exit 1
}

if ($Help) {
    Show-InitSessionUsage
    exit 0
}

# Windows PowerShell 5.1 can silently relocate a -File invocation when the
# inherited cwd contains wildcard characters such as [ or ]. Recover the
# physical cwd for a direct invocation before any project-relative paths are
# resolved.
if ($PSVersionTable.PSVersion.Major -eq 5 -and
    [System.Management.Automation.WildcardPattern]::ContainsWildcardCharacters([Environment]::CurrentDirectory)) {
    $processArgs = [Environment]::GetCommandLineArgs()
    for ($index = 0; $index -lt ($processArgs.Length - 1); $index++) {
        if ($processArgs[$index] -ieq '-File') {
            $entryScript = $processArgs[$index + 1]
            if (-not [IO.Path]::IsPathRooted($entryScript)) {
                $entryScript = Join-Path ([Environment]::CurrentDirectory) $entryScript
            }
            if ([IO.Path]::GetFullPath($entryScript) -eq [IO.Path]::GetFullPath($PSCommandPath)) {
                Set-Location -LiteralPath ([Environment]::CurrentDirectory)
            }
            break
        }
    }
}

$DATE = Get-Date -Format "yyyy-MM-dd"

# Resolve v3 opt-in mode. -Gated implies autonomous and is the stronger marker.
$Mode = ""
if ($Gated) {
    $Mode = "gated"
} elseif ($Autonomous) {
    $Mode = "autonomous"
}

# Resolve template directory (skill root is one level up from scripts/)
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$SkillRoot = Split-Path -Parent $ScriptDir
$TemplateDir = Join-Path $SkillRoot "templates"

function Get-Nonce {
    # 16 hex chars for the plan-data delimiter framing (security strand rec 8).
    $bytes = New-Object 'System.Byte[]' 8
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($bytes) } finally { $random.Dispose() }
    ($bytes | ForEach-Object { $_.ToString("x2") }) -join ""
}

function Get-ModeFile([string]$Path) {
    try {
        $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    } catch [System.Management.Automation.ItemNotFoundException] {
        return $null
    }
    # Keep ordinary cloud placeholders. LinkType distinguishes links from
    # non-redirecting reparse points on Windows.
    if ($item.PSIsContainer -or $item.IsReadOnly -or
        ([string]$item.LinkType) -in @('SymbolicLink', 'Junction', 'HardLink') -or
        ($item.PSObject.Properties['UnixStat'] -and
            ($item.UnixStat.ItemType -ne 'File' -or $item.UnixStat.HardlinkCount -ne 1))) {
        throw "Unsafe mode file: $Path"
    }
    return $item
}

function Initialize-ModeFiles([string]$Directory, [string]$MarkerText) {
    # Generate the nonce and preflight all six names before changing any state.
    $updates = [ordered]@{
        '.stop_blocks' = "0`n"
        '.nonce' = Get-Nonce
        '.mode' = $MarkerText + [Environment]::NewLine
    }
    $stale = @('.gate_last_complete', '.gate_last_progress', '.gate_last_ledger')
    foreach ($name in @($updates.Keys) + $stale) {
        $null = Get-ModeFile (Join-Path $Directory $name)
    }

    $pending = @{}
    try {
        foreach ($name in $updates.Keys) {
            $temp = Join-Path $Directory ('.pwf-mode-' + [Guid]::NewGuid().ToString('N'))
            $stream = [IO.File]::Open($temp, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
            try {
                $pending[$name] = $temp
                $bytes = [Text.Encoding]::ASCII.GetBytes($updates[$name])
                $stream.Write($bytes, 0, $bytes.Length)
                $stream.Flush($true)
            } finally {
                $stream.Dispose()
            }
        }
        foreach ($name in $stale) {
            $path = Join-Path $Directory $name
            if (Get-ModeFile $path) { [IO.File]::Delete($path) }
        }
        # Publish .mode last so a new gate sees the fresh state.
        foreach ($name in $updates.Keys) {
            $path = Join-Path $Directory $name
            $temp = $pending[$name]
            if (-not (Get-ModeFile $temp)) { throw "Missing temporary mode file." }
            if (Get-ModeFile $path) {
                [IO.File]::Replace($temp, $path, [NullString]::Value)
            } else {
                [IO.File]::Move($temp, $path)
            }
            $pending.Remove($name)
        }
    } finally {
        foreach ($temp in $pending.Values) { [IO.File]::Delete($temp) }
    }
}

function Get-PlanSlug([string]$Name, [ref]$Folded) {
    # -creplace: the case-insensitive -replace lets letters that .NET folds to
    # ASCII (a dotted capital I, the Kelvin sign) survive into the plan id.
    # Accented letters keep their base letter, as in init-session.sh.
    try {
        $slug = $Name.Normalize([Text.NormalizationForm]::FormD) -creplace '[\u0300-\u036f]', ''
        $slug = $slug.Normalize([Text.NormalizationForm]::FormC)
    } catch [ArgumentException] {
        # Invalid Unicode still goes through the original ASCII sanitizer.
        $slug = $Name
    }
    $Folded.Value = -not [string]::Equals($Name, $slug, [StringComparison]::Ordinal)
    $slug = $slug.ToLowerInvariant() -creplace '[^a-z0-9]', '-'
    $slug = $slug -creplace '-{2,}', '-'
    $slug = $slug.Trim('-')
    if ($slug.Length -gt 40) {
        $slug = $slug.Substring(0, 40).TrimEnd('-')
    }
    # The resolvers and the selector only accept ASCII plan ids.
    if ($slug -cnotmatch '^[a-z0-9-]*$') {
        return ""
    }
    return $slug
}

function Get-ShortId {
    return ([Guid]::NewGuid().ToString('N')).Substring(0, 8)
}

function Get-InheritedMode([string]$CurrentMode) {
    $RootModePath = Join-Path (Get-Location).Path ".mode"
    if (-not (Test-Path -LiteralPath $RootModePath -PathType Leaf)) {
        return $CurrentMode
    }
    if ($CurrentMode -eq "gated") {
        return $CurrentMode
    }

    $RootMode = Get-Content -LiteralPath $RootModePath -Encoding UTF8 -Raw -ErrorAction SilentlyContinue
    # Match the exact, case-sensitive gate token used by both completion checkers.
    if ($RootMode -cmatch '(^|[ \t\r\n\v\f])gate([ \t\r\n\v\f]|$)') {
        return "gated"
    }
    if ($RootMode -cmatch 'autonomous') {
        return "autonomous"
    }
    return $CurrentMode
}

function Format-AttestationFailureReason {
    param([object[]]$Output, [string]$Fallback)

    $Reason = @(
        $Output |
            ForEach-Object {
                if ($null -ne $_) { ($_.ToString()).Trim() }
            } |
            Where-Object { $_ }
    ) -join " "
    $Reason = ($Reason -replace '\s+', ' ').Trim()
    if ([string]::IsNullOrWhiteSpace($Reason)) {
        return $Fallback
    }
    if ($Reason.Length -gt 300) {
        return ($Reason.Substring(0, 297) + "...")
    }
    return $Reason
}

# Validate template
if ($Quick) {
    if ($Template -notin "default", "quick") {
        [Console]::Error.WriteLine("Cannot combine -Quick with -Template $Template.")
        exit 1
    }
    $Template = "quick"
} elseif ($Template -notin "default", "quick", "analytics") {
    Write-Host "Unknown template: $Template (available: default, quick, analytics). Using default."
    $Template = "default"
}

# Match init-session.sh: zero args (or an empty name) preserve legacy root
# mode. A positional project name or -PlanDir creates an isolated
# .planning/<date>-<slug>/ plan.
$NamedPlan = $PSBoundParameters.ContainsKey("ProjectName") -and -not [string]::IsNullOrEmpty($ProjectName)
$UsePlanDir = $PlanDir -or $NamedPlan

# Only an explicit argument may redirect creation. An inherited PWF_PLAN_ROOT
# belongs to the reader and can point at an entirely different project (#419).
$ExplicitRoot = $PSBoundParameters.ContainsKey('PlanRoot')
if ($ExplicitRoot) {
    if (-not $UsePlanDir) {
        [Console]::Error.WriteLine("-PlanRoot requires a project name or -PlanDir.")
        exit 1
    }
    try {
        $WindowsHost = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
        if ($PlanRoot -match '[\x00-\x1f\x7f]|[\\/]\.\.([\\/]|$)|^//' -or
            ($WindowsHost -and $PlanRoot -notmatch '^[A-Za-z]:[\\/]') -or
            (-not $WindowsHost -and -not $PlanRoot.StartsWith('/'))) {
            throw "Use an absolute local directory."
        }
        $root = Get-Item -LiteralPath $PlanRoot -Force -ErrorAction Stop
        if ($root -isnot [IO.DirectoryInfo]) { throw "Expected a project directory." }
        for ($item = $root; $null -ne $item; $item = $item.Parent) {
            if ($item.LinkType -in @('SymbolicLink', 'Junction')) {
                throw "The project path must not contain links."
            }
        }
        foreach ($name in '.planning', '.mode') {
            $item = Get-Item -LiteralPath (Join-Path $root.FullName $name) -Force -ErrorAction SilentlyContinue
            if ($item -and ($item.LinkType -in @('SymbolicLink', 'Junction') -or
                ($name -eq '.mode' -and ($item.PSIsContainer -or
                    ($item.PSObject.Properties['UnixStat'] -and $item.UnixStat.ItemType -ne 'File'))))) {
                throw "Unsafe $name in the selected project."
            }
        }
        # The selector verifies its cwd. Keep mode inheritance and publication
        # on that same root.
        Push-Location -LiteralPath $root.FullName -ErrorAction Stop
    } catch {
        [Console]::Error.WriteLine("Invalid -PlanRoot. $($_.Exception.Message)")
        exit 1
    }
}

try {
if ($UsePlanDir) {
    $ProjectRoot = (Get-Location).Path
    $PlanningRoot = Join-Path $ProjectRoot ".planning"
    # Match init-session.sh: set-active-plan.ps1 owns every write to the
    # shared pointer, so a named plan cannot be created without it.
    $PlanSelector = Join-Path $ScriptDir "set-active-plan.ps1"
    if (-not (Test-Path -LiteralPath $PlanSelector -PathType Leaf)) {
        Write-Error "Error: set-active-plan.ps1 is required to create a named plan safely."
        exit 1
    }
    New-Item -ItemType Directory -Path $PlanningRoot -Force -ErrorAction Stop | Out-Null
    # Verify the physical planning root and the existing pointer before
    # creating anything below it. A symlink or junction that escapes the
    # project must not redirect init writes, and a linked or non-regular
    # pointer must be refused before a plan directory exists on disk. A
    # script that returns without exit leaves $LASTEXITCODE alone, so reset
    # it first and treat a thrown error as a failure too.
    $global:LASTEXITCODE = 0
    try {
        & $PlanSelector -VerifyRoot *> $null
    } catch {
        $global:LASTEXITCODE = 1
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Error: the planning directory or the active plan pointer is outside the project or cannot be verified."
        exit 1
    }

    $Folded = $false
    if ($NamedPlan) {
        $Slug = Get-PlanSlug $ProjectName ([ref]$Folded)
    } else {
        $Slug = ""
        $ProjectName = "untitled"
    }
    if ([string]::IsNullOrEmpty($Slug)) {
        $Slug = "untitled-$(Get-ShortId)"
    }

    $BaseId = "$DATE-$Slug"
    # Share the shell initializer's exclusive claim while reserving a new ID.
    # DeleteOnClose releases only our claim, including on failure.
    for ($Counter = 1; ; $Counter++) {
        $PlanId = if ($Counter -eq 1) { $BaseId } else { "$BaseId-$Counter" }
        $TargetDir = Join-Path $PlanningRoot $PlanId
        $claimPath = Join-Path $PlanningRoot ".init-claim-$PlanId"
        if (Test-Path -LiteralPath $TargetDir) { continue }
        try {
            $claim = [IO.FileStream]::new($claimPath, [IO.FileMode]::CreateNew,
                [IO.FileAccess]::Write, [IO.FileShare]::None, 4096, [IO.FileOptions]::DeleteOnClose)
        } catch [IO.IOException] {
            # EEXIST on Unix or ERROR_FILE_EXISTS / ERROR_ALREADY_EXISTS on Windows.
            if (($_.Exception.HResult -band 65535) -in @(17, 80, 183)) { continue }
            throw
        }
        try {
            if (Test-Path -LiteralPath $TargetDir) { continue }
            New-Item -ItemType Directory -Path $TargetDir -ErrorAction Stop | Out-Null
            break
        } finally {
            $claim.Dispose()
        }
    }
    $Mode = Get-InheritedMode $Mode
} else {
    $TargetDir = (Get-Location).Path
}

$TaskPlanPath = Join-Path $TargetDir "task_plan.md"
# Quick mode must never attest an earlier task as the new outcome.
if (-not $UsePlanDir -and $Template -eq "quick" -and $Mode -and (Test-Path -LiteralPath $TaskPlanPath)) {
    [Console]::Error.WriteLine("Existing task_plan.md. Review it before attesting, or name a new quick plan.")
    exit 1
}
$FindingsPath = Join-Path $TargetDir "findings.md"
$ProgressPath = Join-Path $TargetDir "progress.md"
if ($UsePlanDir) {
    $TaskPlanDisplay = $TaskPlanPath
    $FindingsDisplay = $FindingsPath
    $ProgressDisplay = $ProgressPath
} else {
    $TaskPlanDisplay = "task_plan.md"
    $FindingsDisplay = "findings.md"
    $ProgressDisplay = "progress.md"
}

Write-Host "Initializing planning files for: $ProjectName (template: $Template)"
if ($UsePlanDir) {
    Write-Host "PLAN_ID=$PlanId"
}

try {
# A plugin must not reuse a generated ID for a literal name like "Resume 2".
if ($UsePlanDir -and ($Folded -or $Counter -gt 1)) {
    $marker = Join-Path $TargetDir '.generated-id'
    [IO.File]::Open($marker, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write).Dispose()
}
# Create task_plan.md if it doesn't exist
if (-not (Test-Path -LiteralPath $TaskPlanPath)) {
    $AnalyticsPlan = Join-Path $TemplateDir "analytics_task_plan.md"
    if ($Template -eq "quick") {
        @"
# Task Plan

## Goal
[Requested result and boundaries]

## Next Step
[One safe action]

## Current Phase
Phase 1

## Phases

### Phase 1: Deliver and verify
- [ ] [One measurable outcome]
- Expected evidence: [Check and required result]
- **Status:** in_progress

## Follow-up
[What remains, if anything]
"@ | Out-File -LiteralPath $TaskPlanPath -Encoding UTF8 -ErrorAction Stop
    } elseif ($Template -eq "analytics" -and (Test-Path $AnalyticsPlan)) {
        Copy-Item -LiteralPath $AnalyticsPlan -Destination $TaskPlanPath -ErrorAction Stop
    } else {
        @"
# Task Plan: [Brief Description]

## Goal
[One sentence describing the end state]

## Next Step
[The single next action. Update whenever phase status changes.]

## Current Phase
Phase 1

## Phases

### Phase 1: Requirements & Discovery
- [ ] Understand user intent
- [ ] Identify constraints
- [ ] Document in findings.md
- **Status:** in_progress

### Phase 2: Planning & Structure
- [ ] Define approach
- [ ] Create project structure
- **Status:** pending

### Phase 3: Implementation
- [ ] Execute the plan
- [ ] Write to files before executing
- **Status:** pending

### Phase 4: Testing & Verification
- [ ] Verify requirements met
- [ ] Document test results
- **Status:** pending

### Phase 5: Delivery
- [ ] Review outputs
- [ ] Deliver to user
- **Status:** pending

## Decisions Made
| Decision | Rationale |
|----------|-----------|

## Errors Encountered
| Error | Resolution |
|-------|------------|
"@ | Out-File -LiteralPath $TaskPlanPath -Encoding UTF8 -ErrorAction Stop
    }
    Write-Host "Created $TaskPlanDisplay"
} else {
    Write-Host "$TaskPlanDisplay already exists, skipping"
}

# Create findings.md if it doesn't exist
if (-not (Test-Path -LiteralPath $FindingsPath)) {
    $AnalyticsFindings = Join-Path $TemplateDir "analytics_findings.md"
    if ($Template -eq "quick") {
        @"
# Findings & Decisions

[Record constraints, decisions and sources.]
"@ | Out-File -LiteralPath $FindingsPath -Encoding UTF8 -ErrorAction Stop
    } elseif ($Template -eq "analytics" -and (Test-Path $AnalyticsFindings)) {
        Copy-Item -LiteralPath $AnalyticsFindings -Destination $FindingsPath -ErrorAction Stop
    } else {
        @"
# Findings & Decisions

## Requirements
-

## Research Findings
-

## Technical Decisions
| Decision | Rationale |
|----------|-----------|

## Issues Encountered
| Issue | Resolution |
|-------|------------|

## Resources
-
"@ | Out-File -LiteralPath $FindingsPath -Encoding UTF8 -ErrorAction Stop
    }
    Write-Host "Created $FindingsDisplay"
} else {
    Write-Host "$FindingsDisplay already exists, skipping"
}

# Create progress.md if it doesn't exist
if (-not (Test-Path -LiteralPath $ProgressPath)) {
    $CheckpointGuidance = 'After a correction, phase change, error, check or handoff, append one checkpoint line at the end. Include current scope, superseded actions, outcome, tested inputs, latest result, evidence source and next action.'
    if ($Template -eq "quick") {
        @"
# Progress Log

## Session: $DATE

$CheckpointGuidance
"@ | Out-File -LiteralPath $ProgressPath -Encoding UTF8 -ErrorAction Stop
    } elseif ($Template -eq "analytics") {
        @"
# Progress Log

## Session: $DATE

### Current Status
- **Phase:** 1 - Data Discovery
- **Started:** $DATE

### Actions Taken
-

### Query Log
| Query | Result Summary | Interpretation |
|-------|---------------|----------------|

### Errors
| Error | Resolution |
|-------|------------|

$CheckpointGuidance
"@ | Out-File -LiteralPath $ProgressPath -Encoding UTF8 -ErrorAction Stop
    } else {
        @"
# Progress Log

## Session: $DATE

### Current Status
- **Phase:** 1 - Requirements & Discovery
- **Started:** $DATE

### Actions Taken
-

### Test Results
| Test | Expected | Actual | Status |
|------|----------|--------|--------|

### Errors
| Error | Resolution |
|-------|------------|

$CheckpointGuidance
"@ | Out-File -LiteralPath $ProgressPath -Encoding UTF8 -ErrorAction Stop
    }
    Write-Host "Created $ProgressDisplay"
} else {
    Write-Host "$ProgressDisplay already exists, skipping"
}
} catch {
    Write-Error "Error: could not initialize planning files in '$TargetDir': $($_.Exception.Message)"
    exit 1
}

if ($Mode -ne "") {
    $MarkerText = if ($Mode -eq "gated") { "autonomous gate" } else { "autonomous" }
    try {
        Initialize-ModeFiles $TargetDir $MarkerText
    } catch {
        Write-Error "Error: could not initialize mode state: $($_.Exception.Message)"
        exit 1
    }
}

if ($UsePlanDir) {
    # Activate only after all three planning files and any requested mode state are ready.
    # This matches init-session.sh and prevents a failed initialization from
    # leaving .active_plan pointed at a partial plan directory.
    $pointerSet = $false
    for ($attempt = 1; $attempt -le 5; $attempt++) {
        $global:LASTEXITCODE = 0
        try {
            $selectorResult = & $PlanSelector $PlanId 2>&1
        } catch {
            $selectorResult = $_
            $global:LASTEXITCODE = 1
        }
        if ($LASTEXITCODE -eq 0) {
            $pointerSet = $true
            break
        }
        # Another writer can replace the pointer between the selector's
        # Get-Item and final-path check. Retry only that transient result.
        $transientPointerRace = $selectorResult -is [System.Management.Automation.ErrorRecord] -and
            $selectorResult.Exception.Message -in @(
                'Error: could not set the active plan pointer: the active plan pointer became unsafe during replacement',
                'Error: the active plan pointer must be a regular file within the project.'
            )
        if ($attempt -eq 5 -or -not $transientPointerRace) {
            break
        }
        Start-Sleep -Milliseconds 50
        $global:LASTEXITCODE = 0
        try {
            & $PlanSelector -VerifyRoot *> $null
        } catch {
            $global:LASTEXITCODE = 1
        }
        if ($LASTEXITCODE -ne 0) { break }
    }
    if (-not $pointerSet) {
        # Creation already finished. Another session may be using the new
        # plan, so leave it intact and distinguish this from a failed init.
        [Console]::Error.WriteLine("Partial success: created plan $PlanId but could not confirm activation.")
        [Console]::Error.WriteLine("Inspect the plan and active pointer before retrying:")
        [Console]::Error.WriteLine("  plan: $TargetDir")
        [Console]::Error.WriteLine("  pointer: $(Join-Path $PlanningRoot '.active_plan')")
        if ($Mode) { [Console]::Error.WriteLine("Automatic attestation has not run. Review the plan before attesting.") }
        exit 2
    }
}
} finally {
    # Run the attester from the original directory. Relative PATH entries
    # must never resolve tools inside the selected workspace.
    if ($ExplicitRoot) { Pop-Location }
}

Write-Host ""
Write-Host "Planning files initialized!"
if ($UsePlanDir) {
    Write-Host "Active plan recorded: $(Join-Path $PlanningRoot '.active_plan')"
    Write-Host "Pin this terminal to the plan for parallel sessions:"
    if ($ExplicitRoot) {
        Write-Host "  Set PWF_PLAN_ROOT to the same absolute project directory."
    }
    Write-Host "  `$env:PLAN_ID='$PlanId'"
} else {
    Write-Host "Files: task_plan.md, findings.md, progress.md"
}

if ($Mode -ne "") {
    $PlanDirPwf = $TargetDir

    # Auto-attest the selected plan.
    # attest-plan.ps1 intentionally refuses non-Windows hosts because its secure
    # no-follow implementation uses Win32 handles. On Unix, use the POSIX
    # attester instead. Slug mode binds PWF_PLAN_ROOT and PLAN_ID to the plan
    # we just created so an inherited pin or slug cannot redirect attestation
    # to another project or plan (#261, #237). Root mode clears both instead:
    # the attester only falls back to the legacy ./task_plan.md when no
    # selector is set, and a bound pin would make it refuse the root plan.
    $AttestationSucceeded = $false
    $AttestationCommand = "attest-plan"
    $AttestationReason = "task_plan.md was not available for attestation"
    $PlanFilePwf = Join-Path $PlanDirPwf "task_plan.md"
    if (Test-Path -LiteralPath $PlanFilePwf -PathType Leaf) {
        $HadPlanId = Test-Path Env:PLAN_ID
        $PreviousPlanId = $env:PLAN_ID
        $HadPlanRoot = Test-Path Env:PWF_PLAN_ROOT
        $PreviousPlanRoot = $env:PWF_PLAN_ROOT
        try {
            if ($UsePlanDir) {
                $env:PWF_PLAN_ROOT = $ProjectRoot
                $env:PLAN_ID = $PlanId
            } else {
                Remove-Item Env:PWF_PLAN_ROOT -ErrorAction SilentlyContinue
                Remove-Item Env:PLAN_ID -ErrorAction SilentlyContinue
            }

            # A called script can return without changing $LASTEXITCODE, so
            # clear the inherited value before every attempt. Both a non-zero
            # status and a terminating exception mean the plan is not attested.
            $global:LASTEXITCODE = 0
            $AttestOutput = @()
            $IsWindowsHost = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
            if ($IsWindowsHost) {
                $AttestationCommand = "attest-plan.ps1"
                $AttestPs1 = Join-Path $ScriptDir $AttestationCommand
                if (Test-Path -LiteralPath $AttestPs1 -PathType Leaf) {
                    $AttestOutput = @(& $AttestPs1 2>&1)
                    $AttestExitCode = $LASTEXITCODE
                    if ($AttestExitCode -eq 0) {
                        $AttestationSucceeded = $true
                        $AttestationReason = ""
                    } else {
                        $AttestationReason = Format-AttestationFailureReason `
                            -Output $AttestOutput `
                            -Fallback "$AttestationCommand exited with code $AttestExitCode"
                    }
                } else {
                    $AttestationReason = "$AttestationCommand was not found beside init-session.ps1"
                }
            } else {
                $AttestationCommand = "attest-plan.sh"
                $AttestSh = Join-Path $ScriptDir $AttestationCommand
                $Sh = Get-Command sh -ErrorAction SilentlyContinue
                if ($Sh -and (Test-Path -LiteralPath $AttestSh -PathType Leaf)) {
                    $AttestOutput = @(& $Sh.Path $AttestSh 2>&1)
                    $AttestExitCode = $LASTEXITCODE
                    if ($AttestExitCode -eq 0) {
                        $AttestationSucceeded = $true
                        $AttestationReason = ""
                    } else {
                        $AttestationReason = Format-AttestationFailureReason `
                            -Output $AttestOutput `
                            -Fallback "$AttestationCommand exited with code $AttestExitCode"
                    }
                } elseif (-not $Sh) {
                    $AttestationReason = "sh was not found; $AttestationCommand could not run"
                } else {
                    $AttestationReason = "$AttestationCommand was not found beside init-session.ps1"
                }
            }
        } catch {
            $AttestationReason = Format-AttestationFailureReason `
                -Output @($_) `
                -Fallback "$AttestationCommand failed"
        } finally {
            if ($HadPlanId) {
                $env:PLAN_ID = $PreviousPlanId
            } else {
                Remove-Item Env:PLAN_ID -ErrorAction SilentlyContinue
            }
            if ($HadPlanRoot) {
                $env:PWF_PLAN_ROOT = $PreviousPlanRoot
            } else {
                Remove-Item Env:PWF_PLAN_ROOT -ErrorAction SilentlyContinue
            }
        }
    }

    if ($AttestationSucceeded) {
        Write-Host "Mode: $MarkerText (attested, gate counter reset)"
    } else {
        Write-Host "Mode: $MarkerText (NOT attested: $AttestationReason; run $AttestationCommand before the first hook fire)"
    }
}
