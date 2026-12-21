# Verificar si todas las fases en task_plan.md están completas
# Siempre salir con código 0 — usar stdout para informar el estado
# Llamado por el hook Stop para informar el estado de finalización de la tarea

param(
    [string]$PlanFile = "task_plan.md",
    [switch]$Validate
)

if ($Validate) {
    if (-not (Test-Path -LiteralPath $PlanFile -PathType Leaf)) { Write-Output '[planning-with-files] Plan format invalid: task_plan.md was not found.'; exit 1 }
}

# issue #195: per-invocation opt-out (PLANNING_DISABLED=1) for one-shot/CI
# sessions that share a cwd with a plan but never opted into it.
if ($env:PLANNING_DISABLED -eq '1' -and -not $Validate) { exit 0 }

if (-not $Validate -and -not (Test-Path -LiteralPath $PlanFile)) {
    # Automatic gate checks have nothing to report without a plan; the explicit report keeps its notice.
    if ($Gate) { exit 0 }
    Write-Host '[planning-with-files-es] No se encontró task_plan.md — no hay sesión de planificación activa.'
    exit 0
}

# Leer contenido del archivo
try {
    $content = Get-Content -LiteralPath $PlanFile -Raw -Encoding UTF8 -ErrorAction Stop
} catch {
    Write-Output '[planning-with-files] Plan read error: phase completion unavailable.'
    if ($Validate) { exit 1 }
    exit 0
}

# Contar el total de fases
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
$activeHeading = ""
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
            if (-not $script:activeHeading) { $script:activeHeading = $script:phase.Heading }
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
        $phase = @{ Heading = $line; Statuses = @(); HasOpenTask = $false }
    } elseif ($line -match '^ {0,3}#{1,3}(?:[ \t]|$)') {
        Complete-Phase
    }
    if ($null -ne $phase) {
        if ($scan.OpenTask) { $phase.HasOpenTask = $true }
        foreach ($match in [regex]::Matches($line, '\*\*Estado:\*\*[ \t]+(pending|in_progress|complete)(?![A-Za-z0-9_])|\[(pending|in_progress|complete)\]')) {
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

if ($Validate) {
    if ($TOTAL -eq 0 -or $invalid -or $scan.Fence -or $malformedHeading) {
        Write-Output '[planning-with-files] Plan format invalid: use ### Phase headings with exactly one native status per phase.'
        exit 1
    }
    Write-Output ('[planning-with-files] Plan format valid (' + $TOTAL + ' phases).')
    exit 0
}

if ($scan.Fence -or $malformedHeading) {
    Write-Output '[planning-with-files] Plan format error: phase completion unavailable.'
} elseif ($TOTAL -eq 0) {
    exit 0
} elseif ($COMPLETE -eq $TOTAL) {
    Write-Host ('[planning-with-files-es] Todas las fases completadas (' + $COMPLETE + '/' + $TOTAL + '). Si el usuario tiene trabajo adicional, añadir fases en task_plan.md antes de comenzar.')
} else {
    Write-Host ('[planning-with-files-es] Tarea en progreso (' + $COMPLETE + '/' + $TOTAL + ' fases completadas). Actualizar progress.md antes de detenerse.')
    if ($IN_PROGRESS -gt 0) {
        Write-Host ('[planning-with-files-es] ' + $IN_PROGRESS + ' fases aún en progreso.')
    }
    if ($PENDING -gt 0) {
        Write-Host ('[planning-with-files-es] ' + $PENDING + ' fases pendientes.')
    }
}
exit 0
