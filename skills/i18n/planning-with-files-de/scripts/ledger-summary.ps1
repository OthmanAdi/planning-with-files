#requires -Version 5.0
<#
.SYNOPSIS
    Emit a fixed-shape, cache-stable run-ledger summary (PowerShell mirror, v3).

.DESCRIPTION
    Replaces raw progress.md tail injection in autonomous mode. Output is
    synthesized from the machine ledger and task_plan.md status counts only:
    NO free text from disk reaches model context, and NO timestamps, so the
    injected block is KV-cache stable by construction (architecture C3).

    Plan-dir resolution matches resolve-plan-dir.ps1:
      1. $env:PLAN_ID -> .\.planning\$PLAN_ID\
      2. .\.planning\.active_plan
      3. Newest .\.planning\<dir>\ by LastWriteTime
      4. Legacy: project root

    Output block (stable shape):
      === RUN LEDGER ===
      entries: <N>
      phases: <complete>/<total> complete
      in_progress: <first active phase ordinal or none>
      agent <ledger ordinal>: <last known event type or none>
      ==================
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

function Write-Unavailable([string]$Reason) {
    Write-Output "=== RUN LEDGER ==="
    Write-Output "ledger: unavailable ($Reason)"
    Write-Output "=================="
    exit 0
}

function Test-LinkedInput([string]$Path) {
    # Like the resolver, allow OneDrive placeholders that are not links.
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    return ([string]$item.LinkType) -in @('SymbolicLink', 'Junction')
}

# Use the shared resolver's containment and ambiguity checks. An empty
# result is only a legacy fallback when no explicit selector was rejected.
try {
    $resolver = Join-Path $PSScriptRoot "resolve-plan-dir.ps1"
    if (-not (Test-Path -LiteralPath $resolver -PathType Leaf)) {
        Write-Unavailable "resolve-plan-dir.ps1 missing"
    }
    $root = (Get-Location).Path
    if ($env:PWF_PLAN_ROOT) {
        $root = $env:PWF_PLAN_ROOT
        $absolute = if ([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT) {
            $root -match '^[A-Za-z]:[\\/]'
        } else {
            $root -match '^/(?!/)'
        }
        if (-not $absolute) { Write-Unavailable "invalid project root" }
    }
    $planRoot = Join-Path $root ".planning"
    if ((Test-LinkedInput $root) -or (Test-LinkedInput $planRoot)) {
        Write-Unavailable "linked plan root"
    }
    $planDir = & $resolver -IncludePinnedRoot
    if (-not $planDir) {
        if ($env:PLAN_ID -or $env:PWF_PLAN_ROOT) {
            Write-Unavailable "explicit PLAN_ID or PWF_PLAN_ROOT did not resolve"
        }
        if ((Get-Item -LiteralPath (Join-Path $planRoot ".active_plan") -Force -ErrorAction SilentlyContinue) -or
            ((& $resolver -CheckAmbiguity) -eq "PWF_PLAN_AMBIGUOUS_V1")) {
            Write-Unavailable "unresolved plan selection"
        }
        $planDir = $root
    }
    $planFile = Join-Path $planDir "task_plan.md"
    if ((Test-LinkedInput $planDir) -or (Test-LinkedInput $planFile) -or
        -not (Test-Path -LiteralPath $planFile -PathType Leaf)) {
        Write-Unavailable "missing or linked plan file"
    }
} catch { Write-Unavailable "plan resolution failed" }

$phaseReadError = $false
try {
    $content = Get-Content -LiteralPath $planFile -Raw -Encoding UTF8 -ErrorAction Stop
} catch { $phaseReadError = $true }
# Mask HTML comments without moving visible status tokens in the original line.
function Get-VisiblePlanLine([string]$Line, $Scan) {
    if (-not $Scan.InComment -and -not $Line.Contains('<!--')) { return $Line }
    $result = New-Object System.Text.StringBuilder
    $code = 0
    $pos = 0
    while ($pos -lt $Line.Length) {
        if ($Scan.InComment -or ($code -eq 0 -and $Line.IndexOf('<!--', $pos, [StringComparison]::Ordinal) -eq $pos)) {
            $end = $Line.IndexOf('-->', $pos, [StringComparison]::Ordinal)
            $Scan.InComment = $end -lt 0
            $len = if ($Scan.InComment) { $Line.Length - $pos } else { $end + 3 - $pos }
            [void]$result.Append(' ' * $len)
        } elseif (-not $code -and $Line[$pos] -eq '\') {
            $len = [Math]::Min(2, $Line.Length - $pos)
            [void]$result.Append($Line.Substring($pos, $len))
        } elseif ($Line[$pos] -eq '`') {
            $len = 1
            while ($pos + $len -lt $Line.Length -and $Line[$pos + $len] -eq '`') { $len++ }
            $ticks = $Line.Substring($pos, $len)
            if ($len -eq $code) { $code = 0 }
            elseif (-not $code -and $Line.Substring($pos + $len) -match ('(^|[^`])' + $ticks + '([^`]|$)')) { $code = $len }
            [void]$result.Append($ticks)
        } else {
            $end = $Line.IndexOfAny([char[]]'<`\', $pos + 1)
            $len = if ($end -lt 0) { $Line.Length - $pos } else { $end - $pos }
            [void]$result.Append($Line.Substring($pos, $len))
        }
        $pos += $len
    }
    return $result.ToString()
}

function Test-HiddenPlanLine([string]$Line, $Scan) {
    $Scan.Visible = $Line
    if ($Scan.InComment) {
        $Scan.Visible = Get-VisiblePlanLine $Line $Scan
        return (Test-PlanExample $Scan.Visible $Scan)
    }
    if (Test-PlanExample $Line $Scan) { return $true }
    $Scan.Visible = Get-VisiblePlanLine $Line $Scan
    return [string]::IsNullOrWhiteSpace($Scan.Visible)
}

# List content columns distinguish nested tasks and fences from indented code.
function Get-IndentColumn([string]$Whitespace, [int]$Column) {
    foreach ($char in $Whitespace.ToCharArray()) {
        if ($char -eq "`t") { $Column += 4 - $Column % 4 } else { $Column++ }
    }
    return $Column
}

function Test-PlanExample([string]$Line, $Scan) {
    $Scan.OpenTask = $false
    $indentText = [regex]::Match($Line, '^[ \t]*').Value
    $indent = Get-IndentColumn $indentText 0
    $body = $Line.Substring($indentText.Length)
    if (-not $body) { return $true }
    if ($Scan.Fence -and $indent -ge $Scan.FenceBase) {
        if ($indent -le $Scan.FenceBase + 3 -and $body -match ('^' + [regex]::Escape($Scan.Fence) + '{' + $Scan.FenceLength + ',}[ \t]*$')) {
            $Scan.Fence = ""
        }
        return $true
    }
    $Scan.Fence = ""
    $stack = $Scan.ListColumns
    while ($stack.Count -and $stack.Peek() -gt $indent) { [void]$stack.Pop() }
    $base = if ($stack.Count) { $stack.Peek() } else { 0 }
    if ($indent -gt $base + 3 -or $body.StartsWith('>')) { return $true }
    while ($body -match '^([-*+]|[0-9]{1,9}[.)])([ \t]+|$)') {
        $start = $indent + $Matches[1].Length
        $afterPadding = Get-IndentColumn $Matches[2] $start
        $body = $body.Substring($Matches[0].Length)
        $base = if (-not $body -or $afterPadding -gt $start + 4) { $start + 1 } else { $afterPadding }
        $stack.Push($base)
        if ($afterPadding -gt $base + 3) { return $true }
        $Scan.OpenTask = $body -match '^\[ \]([ \t]|$)'
        $indent = $base
    }
    if ($body.StartsWith('>')) { return $true }
    if ($body -match '^(`{3,}|~{3,})' -and
        ($Matches[1][0] -eq '~' -or -not $body.Substring($Matches[0].Length).Contains('`'))) {
        $Scan.Fence = $Matches[1].Substring(0, 1)
        $Scan.FenceLength = $Matches[1].Length
        $Scan.FenceBase = $base
        return $true
    }
    return $false
}

# Count native statuses inside real phases, excluding fenced examples (#377).
$counts = @{ total = 0; complete = 0; in_progress = 0; pending = 0 }
$phase = $null
$invalid = $false
$activePhase = 0
$scan = @{ ListColumns = New-Object 'System.Collections.Generic.Stack[int]'; Fence = ''; FenceLength = 0; FenceBase = 0; OpenTask = $false; InComment = $false; Visible = "" }
$malformedHeading = $false
function Complete-Phase {
    if ($null -ne $script:phase) {
        $active = $script:phase.Statuses -contains 'in_progress'
        if ($script:phase.Statuses.Count -ne 1) { $script:invalid = $true }
        else {
            $state = $script:phase.Statuses[0]
            if ($state -eq 'complete' -and $script:phase.HasOpenTask) { $active = $true }
            elseif ($state -ne 'in_progress') { $script:counts[$state]++ }
        }
        if ($active) {
            $script:counts.in_progress++
            if (-not $script:activePhase) { $script:activePhase = $script:counts.total }
        }
    }
    $script:phase = $null
}
foreach ($line in (($content -creplace '^\uFEFF', '') -split '\r?\n')) {
    if (Test-HiddenPlanLine $line $scan) { continue }
    $line = $scan.Visible
    if ($line -cmatch '^ {0,3}###[ \t]+Phase(?:[0-9:]|-[0-9])') {
        Complete-Phase
        $malformedHeading = $true
        continue
    }
    if ($line -cmatch '^ {0,3}###[ \t]+Phase(?:[ \t]|$)') {
        Complete-Phase
        $counts.total++
        $phase = @{ Statuses = @(); HasOpenTask = $false }
    } elseif ($line -match '^ {0,3}#{1,3}(?:[ \t]|$)') {
        Complete-Phase
    }
    if ($null -ne $phase) {
        if ($scan.OpenTask) { $phase.HasOpenTask = $true }
        foreach ($match in [regex]::Matches($line, '\*\*Status:\*\*[ \t]+(pending|in_progress|complete)(?![A-Za-z0-9_])|\[(pending|in_progress|complete)\]')) {
            $state = $match.Groups[1].Value
            if (-not $state) { $state = $match.Groups[2].Value }
            $phase.Statuses += $state
        }
    }
}
Complete-Phase
$TOTAL = $counts.total
$COMPLETE = $counts.complete
if (-not $activePhase) { $activePhase = "none" }

# Number ledgers in ordinal filename order. Read each file once and only
# retain the last line's event if it belongs to the writer's vocabulary.
$totalEntries = 0
$events = New-Object 'System.Collections.Generic.List[string]'
try {
    [string[]]$paths = @(Get-ChildItem -LiteralPath $planDir -Filter "ledger-*.jsonl" -File -Force |
        ForEach-Object { $_.FullName })
    [Array]::Sort($paths, [StringComparer]::Ordinal)
    foreach ($path in $paths) {
        if (Test-LinkedInput $path) { Write-Unavailable "linked ledger" }
        $lastLine = ""
        foreach ($line in (Get-Content -LiteralPath $path -Encoding UTF8)) {
            if ($line -cmatch '"tick"') { $totalEntries++ }
            $lastLine = $line
        }
        if ($lastLine -cmatch '"event"\s*:\s*"(progress|phase_complete|error|gate_block|attest|note)"') {
            $events.Add($Matches[1])
        } else {
            $events.Add("none")
        }
    }
} catch { Write-Unavailable "ledger read error" }

Write-Output "=== RUN LEDGER ==="
Write-Output ("entries: " + $totalEntries)
if ($phaseReadError -or $scan.Fence -or $malformedHeading) {
    Write-Output "phases: unavailable (plan format or read error)"
} else {
    Write-Output ("phases: " + $COMPLETE + "/" + $TOTAL + " complete")
}
Write-Output ("in_progress: " + $activePhase)

for ($i = 0; $i -lt $events.Count; $i++) {
    Write-Output ("agent " + ($i + 1) + ": " + $events[$i])
}

Write-Output "=================="
exit 0
