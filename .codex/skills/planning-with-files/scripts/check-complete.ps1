# Check if all phases in task_plan.md are complete
# Default invocation: advisory echo, always exits 0 (Stop hook status report).
# With -PhaseCounts: read-only numeric report for adapters (total complete).
# With -Validate: read-only creation check; exits 1 for an untrackable plan.
# With -Gate: enable continuation in the project root .mode for all its plans
# or in a selected plan's .mode for that plan alone. A plan inherits the root gate.
# Used by Stop hook to report task completion status.
#
# Gate mode (v3, -Gate flag) blocks ONLY when ALL hold (design "Gate decision table"):
#   1. The project root .mode OR the selected plan's .mode contains the
#      exact lowercase token "gate" separated by whitespace or file boundaries.
#   2. an in_progress phase exists (not merely complete<total)
#   3. the Stop hook input JSON on stdin does not set stop_hook_active=true
#   4. the block counter (<plan-dir>/.stop_blocks) is below cap (PWF_GATE_CAP, default 20)
#   5. phase status counts, progress.md, or worker ledgers changed since the last block.
#      PWF_GATE_PROGRESS=outcomes counts completed phases and checked tasks instead.
# When all hold, emits a single-line block-decision JSON on stdout and exits 0.
# Otherwise reports incomplete plans and exits 0; completed plans stay silent
# with -Gate, including legacy plans without .mode. Explicit reports are unchanged.
#
# Stdin: read only when input is redirected ([Console]::IsInputRedirected), so an
# interactive console never blocks. Hook-piped JSON is EOF-terminated.

param(
    [string]$PlanFile = "",
    [switch]$Gate,
    [switch]$Validate,
    [switch]$PhaseCounts
)

# issue #195: per-invocation opt-out (PLANNING_DISABLED=1) for one-shot/CI
# sessions that share a cwd with a plan but never opted into it.
if ($env:PLANNING_DISABLED -eq '1' -and -not $Validate) { exit 0 }

if ($PlanFile -ne "") {
    $PlanDir = Split-Path -Parent $PlanFile
    if ($PlanDir -eq "") { $PlanDir = "." }
} else {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
    $resolver = Join-Path $scriptDir "resolve-plan-dir.ps1"
    $resolvedDir = ""
    if (Test-Path -LiteralPath $resolver) {
        try {
            $resolvedDir = (& $resolver -IncludePinnedRoot 2>$null | Select-Object -First 1)
            if ($null -eq $resolvedDir) { $resolvedDir = "" }
            if (-not $resolvedDir -and ((& $resolver -CheckAmbiguity) -eq "PWF_PLAN_AMBIGUOUS_V1")) {
                if ($Validate) { Write-Output '[planning-with-files] Plan format invalid: select one plan before validation.'; exit 1 }
                exit 0
            }
        } catch {
            $resolvedDir = ""
        }
    }
    if ($resolvedDir -ne "" -and (Test-Path -LiteralPath (Join-Path $resolvedDir "task_plan.md") -PathType Leaf)) {
        $PlanFile = Join-Path $resolvedDir "task_plan.md"
        $PlanDir = $resolvedDir
    } else {
        # A rejected selector must not report or gate the cwd's unrelated plan.
        if ($env:PLAN_ID -or $env:PWF_PLAN_ROOT) {
            if ($PhaseCounts) { exit 0 }
            if ($Validate) {
                Write-Output '[planning-with-files] Plan format invalid: an explicit plan selector did not resolve.'
                exit 1
            }
            Write-Output '[planning-with-files] An explicit PLAN_ID or PWF_PLAN_ROOT did not resolve to a plan; no completion state was read and no other plan was substituted.'
            exit 0
        }
        $PlanFile = "task_plan.md"
        $PlanDir = "."
    }
}

if (-not (Test-Path -LiteralPath $PlanFile)) {
    if ($Validate) { Write-Output '[planning-with-files] Plan format invalid: task_plan.md was not found.'; exit 1 }
    # Automatic gate checks have nothing to report without a plan; the explicit report keeps its notice.
    if ($Gate -or $PhaseCounts) { exit 0 }
    Write-Host '[planning-with-files] No task_plan.md found -- no active planning session.'
    exit 0
}

# Read file content
try {
    $content = Get-Content -LiteralPath $PlanFile -Raw -Encoding UTF8 -ErrorAction Stop
} catch {
    if ($PhaseCounts) { exit 0 }
    Write-Output '[planning-with-files] Plan read error: phase completion unavailable.'
    if ($Validate) { exit 1 }
    exit 0
}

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
    $Scan.CheckedTask = $false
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
        $Scan.CheckedTask = $body -cmatch '^\[[xX]\]([ \t]|$)'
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
$activeHeading = ""
$activeHasOpenItem = $false
$uncheckedPhase = $false
$checkedItems = 0
$scan = @{ ListColumns = New-Object 'System.Collections.Generic.Stack[int]'; Fence = ''; FenceLength = 0; FenceBase = 0; OpenTask = $false; InComment = $false; Visible = "" }
$malformedHeading = $false
function Complete-Phase {
    if ($null -ne $script:phase) {
        $unfinished = $false
        if ($script:phase.Statuses.Count -ne 1) { $script:invalid = $true }
        else {
            $state = $script:phase.Statuses[0]
            $unfinished = $state -eq 'complete' -and $script:phase.HasOpenItem
            if ($unfinished) { $script:uncheckedPhase = $true }
            elseif ($state -ne 'in_progress') { $script:counts[$state]++ }
        }
        if ($unfinished -or $script:phase.Statuses -contains 'in_progress') {
            $script:counts.in_progress++
            if (-not $script:activeHeading) {
                $script:activeHeading = $script:phase.Heading
                $script:activeHasOpenItem = $unfinished
            }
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
        $phase = @{ Heading = $line; Statuses = @(); HasOpenItem = $false }
    } elseif ($line -match '^ {0,3}#{1,3}(?:[ \t]|$)') {
        Complete-Phase
    }
    if ($null -ne $phase) {
        if ($scan.OpenTask) { $phase.HasOpenItem = $true }
        if ($scan.CheckedTask) { $checkedItems++ }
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
$IN_PROGRESS = $counts.in_progress
$PENDING = $counts.pending

if ($PhaseCounts) {
    if ($TOTAL -gt 0 -and -not $invalid -and -not $scan.Fence -and -not $malformedHeading) {
        Write-Output "$TOTAL $COMPLETE"
    }
    exit 0
}

if ($Validate) {
    if ($TOTAL -eq 0 -or $invalid -or $scan.Fence -or $malformedHeading) {
        Write-Output '[planning-with-files] Plan format invalid: use ### Phase headings with exactly one native status per phase.'
        exit 1
    }
    Write-Output ('[planning-with-files] Plan format valid (' + $TOTAL + ' phases).')
    exit 0
}

# issue #191: no "### Phase" headings -> not a phase-structured plan. Report
# nothing rather than a false "0/0 phases complete" status. With TOTAL=0 the
# gate can never legitimately block (IN_PROGRESS is also 0), so exit is safe.
if ($TOTAL -eq 0 -and -not $scan.Fence -and -not $malformedHeading) {
    exit 0
}

# Keep explicit reports, but omit routine success from automatic gate checks.
function Write-AdvisoryReport {
    if ($scan.Fence -or $malformedHeading) {
        Write-Output '[planning-with-files] Plan format error: phase completion unavailable.'
    } elseif ($COMPLETE -eq $TOTAL -and $TOTAL -gt 0) {
        if ($Gate) { return }
        Write-Host ('[planning-with-files] ALL PHASES COMPLETE (' + $COMPLETE + '/' + $TOTAL + '). Phase count only. Verify each deliverable against current evidence. If the user has additional work, add new phases to task_plan.md before starting.')
    } else {
        Write-Host ('[planning-with-files] Task in progress (' + $COMPLETE + '/' + $TOTAL + ' phases complete). Update progress.md before stopping.')
        if ($uncheckedPhase) {
            Write-Host '[planning-with-files] A phase marked complete still has unchecked checklist items. Verify the remaining work or update the phase status.'
        }
        if ($IN_PROGRESS -gt 0) {
            Write-Host ('[planning-with-files] ' + $IN_PROGRESS + ' phase(s) still in progress.')
        }
        if ($PENDING -gt 0) {
            Write-Host ('[planning-with-files] ' + $PENDING + ' phase(s) pending.')
        }
    }
}

# ---- Default (advisory) path: byte-equivalent to v2.43 ----
if (-not $Gate) {
    Write-AdvisoryReport
    exit 0
}

# ---- Gate path (-Gate). Resolves to advisory unless every guard says block. ----

# Guard 1: the project or plan must explicitly enable the gate.
#
# The project's root .mode is a FLOOR, not a default that slug scope replaces
# (issue #238). Reading only <plan-dir>\.mode let a slug plan with no .mode
# drop a project-committed gate. "gate" from EITHER file arms the gate; a slug
# may raise strictness, never lower it. In root scope $PlanDir already IS the
# project root, so the second source is skipped and behavior is unchanged.
$modeFile = Join-Path $PlanDir ".mode"
$rootForMode = if ($env:PWF_PLAN_ROOT) { $env:PWF_PLAN_ROOT } else { "." }
$rootModeFile = $null
if ($PlanDir -ne $rootForMode -and $PlanDir -ne ".") {
    $rootModeFile = Join-Path $rootForMode ".mode"
}
$gatedMode = $false
foreach ($candidateMode in @($modeFile, $rootModeFile)) {
    if (-not $candidateMode) { continue }
    if (-not (Test-Path -LiteralPath $candidateMode -PathType Leaf)) { continue }
    # Get-Content consumes a leading UTF-8 BOM. Match the shell's ASCII whitespace.
    $modeContent = Get-Content -LiteralPath $candidateMode -Encoding UTF8 -Raw -ErrorAction SilentlyContinue
    if ($null -ne $modeContent -and $modeContent -cmatch '(^|[ \t\r\n\v\f])gate([ \t\r\n\v\f]|$)') {
        $gatedMode = $true
        break
    }
}
if (-not $gatedMode) {
    Write-AdvisoryReport
    exit 0
}

# Tracked outcomes need an explicit verification guard. Check the directory
# entry without opening the receipt or following a dangling link.
$outcomeMode = $env:PWF_GATE_PROGRESS -ceq 'outcomes'
if ($outcomeMode) {
    try {
        $folder = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($PlanDir)
        if ([IO.Directory]::GetFileSystemEntries($folder, '.pwf-verification.json').Length) { exit 0 }
    } catch { exit 0 }
}

# Guard 3: stop_hook_active. Read stdin only when input is redirected, so an
# interactive console never blocks. A true value means we are already inside a
# forced continuation; allow the stop.
$stdinJson = ""
try {
    if ([Console]::IsInputRedirected) {
        $stdinJson = [Console]::In.ReadToEnd()
    }
} catch {
    $stdinJson = ""
}
# Anchor on the literal value: "stop_hook_active" then colon then exactly true,
# with a JSON-structural boundary after it (whitespace, comma, closing brace, or
# end of input). Without the boundary 'true' could match a longer token; the
# boundary keeps a 'false' value (or any other key set to true) from tripping
# the guard and silently disabling the gate.
if ($stdinJson -match '"stop_hook_active"\s*:\s*true(\s|,|}|$)') {
    Write-AdvisoryReport
    exit 0
}

# Guard 2: an in_progress phase must exist.
if ($IN_PROGRESS -le 0) {
    Write-AdvisoryReport
    exit 0
}

$cap = 20
$parsedCap = 0L
if ($env:PWF_GATE_CAP -match '^[0-9]+$' -and [long]::TryParse($env:PWF_GATE_CAP, [ref]$parsedCap)) {
    $cap = $parsedCap
}
if ($cap -eq 0) {
    Write-AdvisoryReport
    exit 0
}

function Test-GateLink($Item) {
    # Cloud placeholders may also carry ReparsePoint, while LinkType identifies
    # symlinks and junctions (see resolve-plan-dir.ps1).
    return ([string]$Item.LinkType) -in @('SymbolicLink', 'Junction')
}

function Get-GateStateItem([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and ($item.PSIsContainer -or (Test-GateLink $item))) {
        throw 'Unsafe gate state path.'
    }
    return $item
}

function Read-GateState([string]$Path) {
    $item = Get-GateStateItem $Path
    if (-not $item) { return '' }
    return ([string](Get-Content -LiteralPath $Path -Raw -ErrorAction Stop)).Trim()
}

function Write-GateState([string]$Path, [string]$Value) {
    $null = Get-GateStateItem $Path
    $fullPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    $tempPath = Join-Path (Split-Path -Parent $fullPath) ('.gate-state.' + [guid]::NewGuid().ToString('N'))
    $stream = [IO.File]::Open($tempPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try {
        try {
            # ASCII and a single LF keep sidecars readable by both shells.
            $bytes = [Text.Encoding]::ASCII.GetBytes($Value + "`n")
            $stream.Write($bytes, 0, $bytes.Length)
        } finally {
            $stream.Dispose()
        }
        if (Get-GateStateItem $Path) {
            [IO.File]::Replace($tempPath, $fullPath, [NullString]::Value)
        } else {
            [IO.File]::Move($tempPath, $fullPath)
        }
    } finally {
        Remove-Item -LiteralPath $tempPath -ErrorAction SilentlyContinue
    }
}

function Get-GateLineCount($Item) {
    if (-not $Item -or $Item.PSIsContainer -or (Test-GateLink $Item)) { return 0 }
    return @(Get-Content -LiteralPath $Item.FullName -ErrorAction SilentlyContinue).Count
}

function Stop-OnGateStateError {
    Write-AdvisoryReport
    Write-Host '[planning-with-files] gate state unavailable -- allowing stop.'
    exit 0
}

$blocksFile = Join-Path $PlanDir ".stop_blocks"
$completeFile = Join-Path $PlanDir ".gate_last_complete"
$markerFile = Join-Path $PlanDir ".gate_last_progress"
try {
    $blocksRaw = Read-GateState $blocksFile
    $blocks = 0L
    if ($blocksRaw -match '^[0-9]+$' -and -not [long]::TryParse($blocksRaw, [ref]$blocks)) {
        Stop-OnGateStateError
    }
    $markerPrev = Read-GateState $markerFile
    $completeRaw = Read-GateState $completeFile
    $completePrev = 0L
    $hasComplete = $completeRaw -match '^[0-9]+$' -and [long]::TryParse($completeRaw, [ref]$completePrev)
    # Preserve existing budgets on upgrade or reopening. At the cap, still
    # record a lower count so recompleting a reopened phase earns a new budget.
    if (-not $hasComplete -or $COMPLETE -ne $completePrev) {
        if ($hasComplete -and $COMPLETE -gt $completePrev) {
            Write-GateState $blocksFile 0
            $blocks = 0L
        }
        Write-GateState $completeFile $COMPLETE
    }

    if ($outcomeMode) {
        $progressNow = "outcomes|$COMPLETE|$checkedItems"
        if ($markerPrev -cmatch '\Aoutcomes\|([0-9]+)\|([0-9]+)\z') {
            # Compare against the last block, even after a task has reopened.
            $advanced = $COMPLETE -gt [long]$Matches[1] -or $checkedItems -gt [long]$Matches[2]
        } else {
            # Switching from line counts establishes a baseline without spending a turn.
            if ($blocks -gt 0) { Write-GateState $markerFile $progressNow }
            $advanced = $false
        }
    } else {
        $progressLines = Get-GateLineCount (Get-Item -LiteralPath (Join-Path $PlanDir 'progress.md') -Force -ErrorAction SilentlyContinue)
        $ledgerNow = 0L
        foreach ($ledger in (Get-ChildItem -LiteralPath $PlanDir -Filter 'ledger-*.jsonl' -File -Force -ErrorAction SilentlyContinue)) {
            $ledgerNow += Get-GateLineCount $ledger
        }
        $progressNow = "$COMPLETE|$IN_PROGRESS|$progressLines|$ledgerNow"
        if ($blocks -gt 0 -and $markerPrev -notmatch '^[0-9]+\|[0-9]+\|[0-9]+\|[0-9]+$') {
            # Older versions recorded only worker ledger lines. Treat the other fields
            # as unchanged on this check and establish a baseline for subsequent ones.
            $ledgerPrev = 0
            try {
                $storedLedger = Read-GateState (Join-Path $PlanDir '.gate_last_ledger')
                if ($storedLedger -match '^[0-9]+$') { $ledgerPrev = $storedLedger }
            } catch {}
            $markerPrev = "$COMPLETE|$IN_PROGRESS|$progressLines|$ledgerPrev"
            Write-GateState $markerFile $markerPrev
        }
        $advanced = $progressNow -ne $markerPrev
    }
} catch {
    Stop-OnGateStateError
}

# Guard 4: block-count cap.
if ($blocks -ge $cap) {
    Write-AdvisoryReport
    Write-Host ('[planning-with-files] gate cap reached (' + $blocks + '/' + $cap + ') -- allowing stop.')
    exit 0
}

# Guard 5: stall detection.
if ($blocks -gt 0 -and -not $advanced) {
    Write-AdvisoryReport
    Write-Host '[planning-with-files] no progress since last gate block -- allowing stop.'
    exit 0
}

# All guards passed: block the stop.
# Get-FirstInProgressPhase: heading text of the first phase whose Status is
# in_progress. Plain text only -- no plan body beyond the heading.
function Get-FirstInProgressPhase {
    return ($activeHeading -replace '^ {0,3}###[ \t]+', '')
}

$phaseName = Get-FirstInProgressPhase
if ($phaseName -eq "") { $phaseName = "unknown phase" }

# JSON-escape: backslash and double-quote, plus every bare control character
# JSON forbids (below 0x20) mapped to a space. A phase heading may carry a
# literal tab; left raw it produces invalid JSON the Stop hook rejects. Same
# logic as ledger-append.ps1 ConvertTo-JsonString.
function ConvertTo-JsonEscaped {
    param([string] $Value)
    $sb = New-Object System.Text.StringBuilder
    foreach ($ch in $Value.ToCharArray()) {
        switch ($ch) {
            '"'  { [void]$sb.Append('\"') }
            '\'  { [void]$sb.Append('\\') }
            default {
                if ([int]$ch -lt 32) {
                    [void]$sb.Append(' ')
                } else {
                    [void]$sb.Append($ch)
                }
            }
        }
    }
    return $sb.ToString()
}
$phaseEscaped = ConvertTo-JsonEscaped $phaseName

$newBlocks = $blocks + 1
try {
    Write-GateState $markerFile $progressNow
    Write-GateState $blocksFile $newBlocks
} catch {
    Stop-OnGateStateError
}

# Reason built from the JSON-escaped phase name; the surrounding template text
# has no quotes or backslashes, so only the heading needs escaping.
$phaseState = if ($activeHasOpenItem) { "has unchecked checklist items" } else { "is in_progress" }
$reason = "[planning-with-files] Gated plan incomplete: phase '" + $phaseEscaped + "' " + $phaseState + " (" + $COMPLETE + "/" + $TOTAL + " complete, gate block " + $newBlocks + "/" + $cap + "). Finish or update the plan, then stop."

[Console]::Out.Write('{"decision":"block","reason":"' + $reason + '"}' + "`n")
exit 0
