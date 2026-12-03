#requires -Version 5.0
<#
.SYNOPSIS
    Set the status of one phase in task_plan.md (PowerShell mirror, v3).

.DESCRIPTION
    The ONLY sanctioned concurrent-safe writer of task_plan.md status lines. The
    orchestrator owns task_plan.md; workers NEVER edit it directly. The edit is
    a read-modify-write under the portable
    <plan-dir>\.pwf-locks\phase-status.lock namespace. Ownership is granted by
    atomically creating its .owner file, rather than trusting an external mkdir
    exit status. The plan rewrite uses an atomic temp-file + move swap so a torn
    write can never leave a half-rewritten plan on disk (architecture C4).

    Editing task_plan.md changes its SHA, so the orchestrator must re-attest at
    phase boundaries (see attest-plan.ps1).

    Plan-dir resolution matches resolve-plan-dir.ps1:
      1. $env:PLAN_ID -> .\.planning\$PLAN_ID\
      2. .\.planning\.active_plan
      3. Newest .\.planning\<dir>\ by LastWriteTime
      4. Legacy: project root .\task_plan.md

    Exits 1 with a message if the phase does not exist or the status is invalid.

.PARAMETER Phase
    Phase number (positive integer).

.PARAMETER Status
    New status: pending, in_progress, or complete.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string] $Phase,

    [Parameter(Mandatory = $true, Position = 1)]
    [string] $Status
)

$ErrorActionPreference = "Stop"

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

function Resolve-PlanFile {
    $planRoot = Join-Path (Get-Location) ".planning"

    # A set PLAN_ID is a BINDING, not a hint (issue #237). A selector that
    # names no plan directory stops resolution instead of falling through to
    # .active_plan and newest-by-mtime: this script reports phase state, and
    # answering a mistyped pin with a DIFFERENT plan's phases is the same
    # wrong-plan harm that let a typo attest the wrong file.
    if ($env:PLAN_ID) {
        $candidate = Join-Path $planRoot $env:PLAN_ID
        $planFile  = Join-Path $candidate "task_plan.md"
        if (Test-Path -LiteralPath $planFile) { return (Resolve-Path -LiteralPath $planFile).Path }
        return $null
    }

    $activePointer = Join-Path $planRoot ".active_plan"
    if (Test-Path -LiteralPath $activePointer) {
        $planId = "$(Get-Content -LiteralPath $activePointer -Raw -ErrorAction SilentlyContinue)".Trim()
        if ($planId) {
            $candidate = Join-Path $planRoot $planId
            $planFile  = Join-Path $candidate "task_plan.md"
            if (Test-Path -LiteralPath $planFile) { return (Resolve-Path -LiteralPath $planFile).Path }
        }
    }

    if (Test-Path -LiteralPath $planRoot -PathType Container) {
        $newest = Get-ChildItem -LiteralPath $planRoot -Directory -ErrorAction SilentlyContinue |
            Where-Object { -not $_.Name.StartsWith(".") } |
            Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "task_plan.md") } |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 1
        if ($newest) {
            return (Resolve-Path -LiteralPath (Join-Path $newest.FullName "task_plan.md")).Path
        }
    }

    $legacy = Join-Path (Get-Location) "task_plan.md"
    if (Test-Path -LiteralPath $legacy) {
        return (Resolve-Path -LiteralPath $legacy).Path
    }

    return $null
}

function Enter-PwfDirectoryLock {
    param(
        [string] $LockRoot,
        [string] $LockDir
    )

    try {
        [void][System.IO.Directory]::CreateDirectory($LockRoot)
    } catch {
        Write-Error ("[phase-status] Cannot create lock root " + $LockRoot + ": " + $_.Exception.Message)
        return $null
    }

    $token = "phase-status-" + $PID + "-" + [Guid]::NewGuid().ToString("N")
    $ownerFile = Join-Path $LockDir ".owner"
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)

    $wait = [Diagnostics.Stopwatch]::StartNew()
    while ($wait.Elapsed.TotalSeconds -lt 5) {
        try {
            [void][System.IO.Directory]::CreateDirectory($LockDir)
        } catch {
            Start-Sleep -Milliseconds 100
            continue
        }

        $stream = $null
        $createdOwner = $false
        $claimed = $false
        try {
            # FileMode.CreateNew is the cross-runtime ownership decision. It
            # fails atomically when either the shell or PowerShell writer has
            # already claimed .owner, even if both observed mkdir success.
            $stream = [System.IO.File]::Open(
                $ownerFile,
                [System.IO.FileMode]::CreateNew,
                [System.IO.FileAccess]::Write,
                [System.IO.FileShare]::None
            )
            $createdOwner = $true
            $bytes = $utf8NoBom.GetBytes($token + "`n")
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush()
            $claimed = $true
            return [PSCustomObject]@{
                Directory = $LockDir
                OwnerFile = $ownerFile
                Token = $token
            }
        } catch {
            # Existing ownership is the normal contention path. Other failures
            # remain fail-closed and are retried only within the bounded wait.
        } finally {
            if ($stream) {
                $stream.Dispose()
            }
            if ($createdOwner -and -not $claimed) {
                try {
                    if ([System.IO.File]::Exists($ownerFile)) {
                        $ownerValue = [System.IO.File]::ReadAllText($ownerFile).Trim()
                        if ([string]::Equals($ownerValue, $token, [StringComparison]::Ordinal)) {
                            [System.IO.File]::Delete($ownerFile)
                        }
                    }
                } catch {
                    # Leave any owner file we cannot prove is still ours intact.
                }
            }
        }
        Start-Sleep -Milliseconds 100
    }

    return $null
}

function Exit-PwfDirectoryLock {
    param($Lock)
    if (-not $Lock) { return }
    try {
        if (-not [System.IO.File]::Exists($Lock.OwnerFile)) { return }
        $ownerValue = [System.IO.File]::ReadAllText($Lock.OwnerFile).Trim()
        if (-not [string]::Equals($ownerValue, $Lock.Token, [StringComparison]::Ordinal)) { return }
        [System.IO.File]::Delete($Lock.OwnerFile)
        [System.IO.Directory]::Delete($Lock.Directory, $false)
    } catch {
        # Cleanup is best-effort and never removes a lock with another owner.
    }
}

# Validate phase number is a positive integer.
if ($Phase -notmatch '^[0-9]+$') {
    Write-Error ("[phase-status] phase number must be a positive integer, got '" + $Phase + "'.")
    exit 1
}

# Validate status value against the allowlist.
$validStatus = @("pending", "in_progress", "complete")
if ($validStatus -notcontains $Status) {
    Write-Error ("[phase-status] invalid status '" + $Status + "' (allowed: pending, in_progress, complete).")
    exit 1
}

$planFile = Resolve-PlanFile
if (-not $planFile) {
    if ($env:PLAN_ID) {
        Write-Error "[phase-status] PLAN_ID names no plan directory under .planning; nothing was written and no other plan was substituted."
    } else {
        Write-Error "[phase-status] No task_plan.md found. Create a plan first."
    }
    exit 1
}

$planDir  = Split-Path -Parent $planFile
$lockRoot = Join-Path $planDir ".pwf-locks"
$lockDir  = Join-Path $lockRoot "phase-status.lock"

# Exclusive .owner creation is the common lock primitive used by both the sh
# and PowerShell implementations. Failure to acquire within about five seconds
# is fail-closed: no plan read/rewrite is attempted.
$lock = Enter-PwfDirectoryLock -LockRoot $lockRoot -LockDir $lockDir
if (-not $lock) {
    Write-Error ("[phase-status] Timed out waiting for lock " + $lockDir + ". No plan changes were made.")
    exit 75
}

$tmpFile = $planFile + ".tmp." + $PID
$rc = 0
try {
    $lines = Get-Content -LiteralPath $planFile -Encoding UTF8

    $headingRe = '^ {0,3}### Phase[ \t]+' + $Phase + '([^0-9]|$)'
    $scan = @{ ListColumns = New-Object 'System.Collections.Generic.Stack[int]'; Fence = ''; FenceLength = 0; FenceBase = 0; OpenTask = $false; InComment = $false; Visible = "" }
    $inBlock = $false
    $found = $false
    $statusIndex = -1
    $statusColumn = -1
    $firstOpenLine = 0
    $out = @($lines)
    for ($i = 0; $i -lt $out.Count; $i++) {
        $line = $out[$i]
        if (Test-HiddenPlanLine $line $scan) { continue }
        $line = $scan.Visible
        if ($line -match '^ {0,3}#{1,3}(?:[ \t]|$)') {
            $inBlock = $statusIndex -lt 0 -and $line -cmatch $headingRe
            if ($inBlock) { $found = $true }
        }
        if (-not $inBlock) { continue }
        if ($scan.OpenTask -and -not $firstOpenLine) { $firstOpenLine = $i + 1 }
        if ($statusIndex -lt 0) {
            $column = $line.IndexOf('**Status:**', [StringComparison]::Ordinal)
            if ($column -ge 0) {
                $statusIndex = $i
                $statusColumn = $column
            }
        }
    }

    if (-not $found) {
        throw ("Phase " + $Phase + " not found in " + $planFile + ".")
    }
    if ($Status -eq 'complete' -and $firstOpenLine) {
        throw ("Phase " + $Phase + " has an unchecked checklist item at line " + $firstOpenLine + ". Verify it before marking the phase complete.")
    }
    if ($statusIndex -lt 0) {
        throw ("No **Status:** line found for Phase " + $Phase + ".")
    }
    $out[$statusIndex] = $out[$statusIndex].Substring(0, $statusColumn) + '**Status:** ' + $Status
    # Atomic-enough swap: write temp, then move over the target.
    # Write BOM-less UTF-8 (platform-major): Set-Content -Encoding utf8 on
    # Windows PowerShell 5.1 prepends a UTF-8 BOM (EF BB BF). The temp file
    # then replaces task_plan.md, so every phase-status call from PS 5.1
    # changes the file's leading bytes. If the plan was created on Linux or
    # macOS (no BOM), the stored attestation SHA-256 no longer matches and
    # inject-plan.sh blocks all further injection as [PLAN TAMPERED]. A
    # UTF8Encoding constructed with $false emits no BOM on every PS version.
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines($tmpFile, $out, $utf8NoBom)
    Move-Item -LiteralPath $tmpFile -Destination $planFile -Force
} catch {
    [Console]::Error.WriteLine("[phase-status] " + $_.Exception.Message)
    $rc = 1
} finally {
    Exit-PwfDirectoryLock -Lock $lock
    if (Test-Path -LiteralPath $tmpFile) { Remove-Item -LiteralPath $tmpFile -Force -ErrorAction SilentlyContinue }
}

if ($rc -ne 0) { exit 1 }

Write-Output ("[phase-status] Phase " + $Phase + " -> " + $Status + " in " + $planFile)
exit 0
