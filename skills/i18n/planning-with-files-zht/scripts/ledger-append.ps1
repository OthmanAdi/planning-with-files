#requires -Version 5.0
<#
.SYNOPSIS
    Append one structured entry to the run-ledger (PowerShell mirror, v3).

.DESCRIPTION
    The run-ledger is the machine layer of progress tracking: an append-only
    JSON-lines file per agent under the active plan dir. Workers append here;
    the orchestrator owns progress.md and task_plan.md. See architecture C3.

    Plan-dir resolution (matches resolve-plan-dir.ps1):
      1. $env:PLAN_ID -> .\.planning\$PLAN_ID\
      2. .\.planning\.active_plan
      3. Newest .\.planning\<dir>\ by LastWriteTime
      4. Legacy: project root (ledger lands beside .\task_plan.md)

    Writes ONE JSON line to <plan-dir>\ledger-<agent>.jsonl. tick = 1 + max tick
    across ALL ledger-*.jsonl in the plan dir so concurrent agents share a
    monotonic counter.

.PARAMETER Event
    One of: progress phase_complete error gate_block attest note.

.PARAMETER Summary
    Free text, truncated to 200 chars, newlines stripped.

.PARAMETER Agent
    Ledger owner (default "main"); sanitized to [A-Za-z0-9_-].

.PARAMETER Phase
    Phase number/name this entry concerns.

.PARAMETER Files
    Comma-separated file list recorded as a JSON array.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string] $Event,

    [Parameter(Mandatory = $true, Position = 1)]
    [string] $Summary,

    [string] $Agent = "main",

    [string] $Phase = "",

    [string] $Files = ""
)

$ErrorActionPreference = "Stop"

$validEvents = @("progress", "phase_complete", "error", "gate_block", "attest", "note")

$windowsHost = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT

function Open-LedgerFile([string]$Path) {
    if ($windowsHost) { return [PwfResolverNative]::OpenLedgerFile($Path) }
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and ($item.LinkType -or $item.PSIsContainer -or
        ($item.UnixStat -and $item.UnixStat.ItemType -ne 'File'))) {
        throw 'Expected a single-link regular ledger file.'
    }
    $mode = if ($item) { [IO.FileMode]::Open } else { [IO.FileMode]::CreateNew }
    return [IO.File]::Open($Path, $mode, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
}

function ConvertTo-JsonString {
    param([string] $Value)
    $sb = New-Object System.Text.StringBuilder
    foreach ($ch in $Value.ToCharArray()) {
        switch ($ch) {
            '"'  { [void]$sb.Append('\"') }
            '\'  { [void]$sb.Append('\\') }
            "`n" { [void]$sb.Append(' ') }
            "`r" { [void]$sb.Append(' ') }
            "`t" { [void]$sb.Append(' ') }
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

function Get-MaxTick {
    param([string] $Dir)
    $max = 0
    $pattern = '"tick"\s*:\s*(\d+)'
    Get-ChildItem -LiteralPath $Dir -Filter "ledger-*.jsonl" -Force | ForEach-Object {
        if ($_.PSIsContainer -or $_.LinkType -or ($_.UnixStat -and $_.UnixStat.ItemType -ne 'File')) {
            throw 'Expected single-link regular ledger files.'
        }
        foreach ($line in (Get-Content -LiteralPath $_.FullName -Encoding UTF8)) {
            $m = [regex]::Match($line, $pattern)
            if ($m.Success) {
                $t = [int]$m.Groups[1].Value
                if ($t -gt $max) { $max = $t }
            }
        }
    }
    return $max
}

# Validate event against the allowlist.
if ($validEvents -notcontains $Event) {
    Write-Error ("[ledger] invalid event '" + $Event + "' (allowed: " + ($validEvents -join ' ') + ")")
    exit 2
}

# Sanitize agent name to [A-Za-z0-9_-]; empty result falls back to "main".
$agentClean = ($Agent -replace '[^A-Za-z0-9_-]', '')
if (-not $agentClean) { $agentClean = "main" }

# Truncate summary to the 200-character budget before escaping, matching the
# sh twin. .NET Substring counts characters, never bytes, so multibyte input
# cannot be clipped mid-codepoint here and no UTF-8 tail repair is needed.
if ($Summary.Length -gt 200) { $Summary = $Summary.Substring(0, 200) }

$planDir = & (Join-Path $PSScriptRoot 'resolve-plan-dir.ps1') -Writer ledger-append
if (-not $planDir) {
    Write-Error "[ledger-append] No safe, unambiguous plan directory. Check PLAN_ID and PWF_PLAN_ROOT. Nothing was written."
    exit 1
}
$ledgerFile = Join-Path $planDir ("ledger-" + $agentClean + ".jsonl")
$lockFile   = Join-Path $planDir ".ledger_lock"

$ts = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ")

# Build the files JSON array from the comma-separated list.
$filesJson = "[]"
if ($Files) {
    $parts = $Files.Split(",") | Where-Object { $_ -ne "" }
    $escaped = $parts | ForEach-Object { '"' + (ConvertTo-JsonString $_) + '"' }
    $filesJson = "[" + ($escaped -join ",") + "]"
}

$summaryEsc = ConvertTo-JsonString $Summary
$phaseEsc   = ConvertTo-JsonString $Phase

# Serialize the scan and append on a persistent lock file. Never unlink the
# shared name: another writer might already own its handle.
$anchors = @()
$lock = $null
$stream = $null
try {
    if ($windowsHost) {
        $root = if ($env:PWF_PLAN_ROOT) { $env:PWF_PLAN_ROOT } else { (Get-Location).Path }
        if ($planDir -cne $root) {
            $anchors += [PwfResolverNative]::WriterDirectory((Join-Path $root '.planning'))
            $anchors += [PwfResolverNative]::WriterDirectory($planDir)
        }
    }
    for ($i = 0; $i -lt 50; $i++) {
        try {
            $lock = Open-LedgerFile $lockFile
            break
        } catch {
            # Only sharing violations are contention. Refuse an invalid lock
            # immediately, including a directory or a redirected file.
            $cause = $_.Exception.GetBaseException()
            if ($windowsHost -and $cause.NativeErrorCode -notin @(32, 33)) { throw }
            if (-not $windowsHost -and $cause -isnot [IO.IOException]) { throw }
            Start-Sleep -Milliseconds 100
        }
    }
    if (-not $lock) { throw 'Timed out waiting for the ledger lock. Nothing was written.' }
    $tick = (Get-MaxTick $planDir) + 1
    $line = '{"tick":' + $tick + ',"ts":"' + $ts + '","agent":"' + $agentClean + '","phase":"' + $phaseEsc + '","event":"' + $Event + '","summary":"' + $summaryEsc + '","files":' + $filesJson + '}'
    $stream = Open-LedgerFile $ledgerFile
    [void]$stream.Seek(0, [IO.SeekOrigin]::End)
    $bytes = [Text.Encoding]::UTF8.GetBytes($line + [Environment]::NewLine)
    $stream.Write($bytes, 0, $bytes.Length)
    $stream.Flush()
} finally {
    if ($stream) { $stream.Dispose() }
    if ($lock) { $lock.Dispose() }
    foreach ($anchor in $anchors) { $anchor.Dispose() }
}

Write-Output ("[ledger] tick " + $tick + " -> " + $ledgerFile + " (event=" + $Event + " agent=" + $agentClean + ")")
exit 0
