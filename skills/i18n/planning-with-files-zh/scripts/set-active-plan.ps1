# planning-with-files: set, display, or list the active plan pointer, and
# archive or restore named plans (PowerShell).
#
# Usage:
#   .\set-active-plan.ps1 <plan_id>   - pin .planning\.active_plan to plan_id
#   .\set-active-plan.ps1             - print the current active plan (if any)
#   .\set-active-plan.ps1 -List       - list available named plans and phase counts
#   .\set-active-plan.ps1 --list      - equivalent to -List and -l
#   .\set-active-plan.ps1 -List -Archived          - list archived plans
#   .\set-active-plan.ps1 -List -Json [-Archived]  - agent-readable inventory
#   .\set-active-plan.ps1 -Archive <id> [-Yes]     - move a plan to .planning\.archive\<id>
#   .\set-active-plan.ps1 -Restore <id> [-Yes]     - move it back
#   .\set-active-plan.ps1 -VerifyRoot - check the planning root and pointer only
#   .\set-active-plan.ps1 --verify-root - equivalent to -VerifyRoot
# The double-dash spellings (--archive, --restore, --yes, --archived) bind to
# the same parameters. Archive and restore preview without -Yes, never copy,
# and never delete (#355).
# Exit 2 means a rename succeeded but the result needs inspection.

param(
    [Parameter(Position = 0)]
    [string]$PlanId = "",
    [Alias('l', '-list')]
    [switch]$List,
    [Alias('-json')]
    [switch]$Json,
    [Alias('-limit')]
    [string]$Limit = "20",
    [Alias('-offset')]
    [string]$Offset = "0",
    [Alias('-archived')]
    [switch]$Archived,
    [Alias('-archive')]
    [string]$Archive = "",
    [Alias('-restore')]
    [string]$Restore = "",
    [Alias('-yes')]
    [switch]$Yes,
    [Alias('verify-root')]
    [switch]$VerifyRoot,
    [Alias('h', '-help')]
    [switch]$Help
)

# True only when PowerShell started this script itself through -File, the
# documented command-line entry. Called from a session (& or dot-sourced) the
# script is part of that session and must leave its console and pipeline alone.
function Test-DirectFileInvocation {
    $processArgs = [Environment]::GetCommandLineArgs()
    for ($index = 0; $index -lt ($processArgs.Length - 1); $index++) {
        if ($processArgs[$index] -ieq '-File') {
            $entryScript = $processArgs[$index + 1]
            if (-not [IO.Path]::IsPathRooted($entryScript)) {
                $entryScript = Join-Path ([Environment]::CurrentDirectory) $entryScript
            }
            return [IO.Path]::GetFullPath($entryScript) -eq [IO.Path]::GetFullPath($PSCommandPath)
        }
    }
    return $false
}

$ProjectRoot = (Get-Location).Path
# Windows PowerShell 5.1 can silently change directories when -File inherits
# a cwd containing wildcard characters. Recover that physical cwd only for a
# direct invocation of this script; interactive Set-Location remains primary.
if ($PSVersionTable.PSVersion.Major -eq 5 -and
    [System.Management.Automation.WildcardPattern]::ContainsWildcardCharacters([Environment]::CurrentDirectory) -and
    (Test-DirectFileInvocation)) {
    $ProjectRoot = [Environment]::CurrentDirectory
}
$PlanRoot = Join-Path $ProjectRoot ".planning"
$ActiveFile = Join-Path $PlanRoot ".active_plan"
$ArchiveRoot = Join-Path $PlanRoot ".archive"
$script:IsWindowsHost = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT

# Resolve-Path can retain a junction's spelling. Like resolve-plan-dir.ps1,
# open the actual filesystem object before checking the project boundary.
# The Windows handle supports both directories and task_plan.md files.
function Get-FinalPath {
    param([string]$Path)
    if (-not ("PwfPlanListingNative" -as [type])) {
        Add-Type -ErrorAction Stop -TypeDefinition @'
using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

public static class PwfPlanListingNative {
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFileW(
        string name, uint access, uint share, IntPtr security,
        uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern uint GetFinalPathNameByHandleW(
        SafeFileHandle handle, StringBuilder path, uint length, uint flags);
    [DllImport("libc", SetLastError = true)]
    private static extern IntPtr realpath(string path, IntPtr resolved);
    [DllImport("libc")]
    private static extern void free(IntPtr pointer);

    public static string FinalPath(string path) {
        if (Environment.OSVersion.Platform != PlatformID.Win32NT) {
            IntPtr resolved = realpath(path, IntPtr.Zero);
            if (resolved == IntPtr.Zero) throw new Win32Exception(Marshal.GetLastWin32Error());
            try { return Marshal.PtrToStringAnsi(resolved); }
            finally { free(resolved); }
        }
        // Win32 applies MAX_PATH to unprefixed names in a process that is not
        // long-path aware (pwsh 7): a plan deeper than 260 characters opened
        // on Windows PowerShell 5.1 and sh but failed here. The extended
        // prefix lifts the limit and needs the normalized form GetFullPath
        // returns; the stripping below undoes the prefix again.
        string full = Path.GetFullPath(path);
        if (!full.StartsWith(@"\\?\", StringComparison.Ordinal))
            full = full.StartsWith(@"\\", StringComparison.Ordinal)
                ? @"\\?\UNC\" + full.Substring(2) : @"\\?\" + full;
        // OPEN_EXISTING, FILE_SHARE_READ | WRITE | DELETE, BACKUP_SEMANTICS.
        using (SafeFileHandle handle = CreateFileW(
            full, 0, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero)) {
            if (handle.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
            StringBuilder buffer = new StringBuilder(32768);
            uint length = GetFinalPathNameByHandleW(handle, buffer, (uint)buffer.Capacity, 0);
            if (length == 0 || length >= buffer.Capacity)
                throw new Win32Exception(Marshal.GetLastWin32Error());
            string result = buffer.ToString();
            if (result.StartsWith(@"\\?\UNC\", StringComparison.OrdinalIgnoreCase))
                return @"\\" + result.Substring(8);
            if (result.StartsWith(@"\\?\", StringComparison.OrdinalIgnoreCase))
                return result.Substring(4);
            return result;
        }
    }
}
'@
    }
    return [PwfPlanListingNative]::FinalPath($Path)
}

function Test-WithinRoot {
    param([string]$Path)
    try {
        $rootReal = (Get-FinalPath $ProjectRoot).TrimEnd('\', '/')
        $pathReal = (Get-FinalPath $Path).TrimEnd('\', '/')
        $comparison = [StringComparison]::Ordinal
        if ($script:IsWindowsHost) { $comparison = [StringComparison]::OrdinalIgnoreCase }
        return $pathReal.Equals($rootReal, $comparison) -or
            $pathReal.StartsWith($rootReal + [IO.Path]::DirectorySeparatorChar, $comparison)
    } catch {
        return $false
    }
}

function Test-ValidSlug {
    param([string]$Name)
    return $Name -cmatch '^[A-Za-z0-9_][A-Za-z0-9._-]*\z'
}

function Test-SafeActiveFile {
    param([switch]$AllowLink)
    $item = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
    if (-not $item) { return $false }
    # Reading may follow a verified in-project link; writing must not. A link
    # is a symlink or junction by LinkType, never the bare ReparsePoint
    # attribute: OneDrive Files On-Demand marks every synced file as a
    # reparse point, and the pointer must stay writable there (#275).
    $linked = ([string]$item.LinkType) -in @('SymbolicLink', 'Junction')
    return -not $item.PSIsContainer -and
        ($AllowLink -or -not $linked) -and
        ($AllowLink -or -not $item.IsReadOnly) -and
        (Test-WithinRoot $ActiveFile)
}

function Test-SafeOwnedBackupFile {
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if (-not $item) { return $false }
    $linked = ([string]$item.LinkType) -in @('SymbolicLink', 'Junction')
    return -not $item.PSIsContainer -and -not $linked -and (Test-WithinRoot $Path)
}

function Resolve-OwnedPointerBackup {
    param([string]$BackupFile, [switch]$ReplaceSucceeded)
    # ReplaceFile can move the old destination before failing to move the new
    # file. A caller-named backup makes that intermediate state attributable to
    # this invocation, so recover or delete only this GUID path. Never glob for
    # ~RF*.TMP: a concurrent selector may own those files.
    $maxAttempts = 20
    for ($attempt = 1; $attempt -le $maxAttempts; $attempt++) {
        $backupItem = Get-Item -LiteralPath $BackupFile -Force -ErrorAction SilentlyContinue
        if (-not $backupItem) { return $true }
        # A failed inspection is transient under concurrent writers: retry.
        if (-not (Test-SafeOwnedBackupFile $BackupFile)) { Start-Sleep -Milliseconds 25; continue }

        $currentActive = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
        # After our own successful replacement the backup holds a superseded
        # value: only delete it, never move it back over a newer pointer.
        if ($ReplaceSucceeded -or $currentActive) {
            if (-not $ReplaceSucceeded -and -not (Test-SafeActiveFile)) { Start-Sleep -Milliseconds 25; continue }
            try {
                [IO.File]::Delete($BackupFile)
                return $true
            } catch {
                if ($attempt -eq $maxAttempts) { return $false }
            }
        } else {
            try {
                [IO.File]::Move($BackupFile, $ActiveFile)
                return $true
            } catch {
                # Another selector may have recreated the pointer between the
                # absence check and Move. Reinspect before deciding whether the
                # owned backup is now redundant.
                if ($attempt -eq $maxAttempts) { return $false }
            }
        }
        Start-Sleep -Milliseconds 25
    }
    return $false
}

function Get-CurrentActivePlan {
    if (-not (Test-SafeActiveFile -AllowLink)) { return "" }
    try {
        $current = ([string](Get-Content -LiteralPath $ActiveFile -Raw -Encoding UTF8 -ErrorAction Stop)).Trim([char[]]"`r`n")
        if (Test-ValidSlug $current) { return $current }
    } catch { }
    return ""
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

function Add-PhaseStatus {
    param([hashtable]$Counts, $Phase)
    if ($null -eq $Phase) { return }
    if ($Phase.PrimaryCount -gt 1) { $Counts.malformed = $true }
    $status = $Phase.Inline
    if ($Phase.Primary) { $status = $Phase.Primary }
    if ($status -eq "complete" -and $Phase.HasOpenTask) { $status = "in_progress" }
    if ($status) { $Counts[$status]++ }
}

function Get-PhaseStatus {
    param([string]$PlanFile, [switch]$AsObject)
    $counts = @{ total = 0; complete = 0; in_progress = 0; pending = 0; malformed = $false }
    $phase = $null
    $scan = @{ ListColumns = New-Object 'System.Collections.Generic.Stack[int]'; Fence = ''; FenceLength = 0; FenceBase = 0; OpenTask = $false; InComment = $false; Visible = "" }
    # The shipped translations keep status identifiers in English. Unicode
    # escapes preserve Windows PowerShell 5.1 compatibility without a BOM.
    $phaseLabel = '(?:Phase|Fase|\u0627\u0644\u0645\u0631\u062d\u0644\u0629|\u9636\u6bb5|\u968e\u6bb5)'
    $statusLabel = '(?:Status:|Estado:|\u0627\u0644\u062d\u0627\u0644\u0629:|\u72b6\u6001\uff1a|\u72c0\u614b\uff1a)'
    # Read once; an empty file is a valid plan with zero phases.
    $content = [string](Get-Content -LiteralPath $PlanFile -Raw -Encoding UTF8 -ErrorAction Stop)
    foreach ($line in ($content -split '\r?\n')) {
        if (Test-HiddenPlanLine $line $scan) { continue }
        $line = $scan.Visible
        if ($line -cmatch ('^ {0,3}###[ \t]+' + $phaseLabel + '[ \t]+[0-9]+[A-Za-z]?(?:[^0-9A-Za-z_]|$)')) {
            Add-PhaseStatus $counts $phase
            $phase = @{ Primary = ""; Inline = ""; PrimaryCount = 0; HasOpenTask = $false }
            $counts.total++
            if ($line -cmatch '\[(complete|in_progress|pending)\]') {
                $phase.Inline = $Matches[1]
            }
            continue
        }
        if ($line -match '^ {0,3}#{1,3}(?:[ \t]+|$)') {
            Add-PhaseStatus $counts $phase
            $phase = $null
            continue
        }
        if ($null -ne $phase -and $scan.OpenTask) { $phase.HasOpenTask = $true }
        if ($null -ne $phase -and
            $line -cmatch ('^ {0,3}(?:-[ \t]+)?\*\*' + $statusLabel + '\*\*[ \t]+(complete|in_progress|pending)(?:[ \t]|$)')) {
            $phase.PrimaryCount++
            if (-not $phase.Primary) { $phase.Primary = $Matches[1] }
        } elseif ($null -ne $phase -and $line -cmatch ('^ {0,3}(?:-[ \t]+)?\*\*' + $statusLabel + '\*\*')) {
            $counts.malformed = $true
        }
    }
    Add-PhaseStatus $counts $phase
    if ($AsObject) {
        $state = "parsed"
        if ($counts.total -eq 0) { $state = "empty" }
        elseif ($counts.malformed -or $counts.total -ne ($counts.complete + $counts.in_progress + $counts.pending)) { $state = "malformed" }
        return [ordered]@{ status = $state; total = $counts.total; complete = $counts.complete; in_progress = $counts.in_progress; pending = $counts.pending }
    }
    return "$($counts.complete)/$($counts.total) complete, $($counts.in_progress) in_progress, $($counts.pending) pending"
}

function Get-ListingFileMetadata {
    param([string]$Path)
    $result = [ordered]@{ path = $Path; status = "missing"; modified_at = $null }
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if (-not $item) { return $result }
    if ($item.PSIsContainer -or ([string]$item.LinkType) -in @('SymbolicLink', 'Junction') -or -not (Test-WithinRoot $Path)) {
        $result.status = "excluded"; return $result
    }
    try {
        # Open without reading contents to distinguish missing from unreadable.
        $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete)
        $stream.Dispose()
        $result.status = "readable"
        # A [datetime] literal parses as local time even with a Z suffix, which
        # shifted the epoch by the local UTC offset; DateTimeOffset is exact.
        $result.modified_at = ([DateTimeOffset]$item.LastWriteTimeUtc).ToUnixTimeSeconds()
    } catch { $result.status = "unreadable" }
    return $result
}

function Get-ListingCandidate {
    param([string]$Directory, [string]$Id, [string]$Kind)
    $files = [ordered]@{}
    foreach ($name in @('task_plan', 'findings', 'progress')) {
        $files[$name] = Get-ListingFileMetadata (Join-Path $Directory ($name + '.md'))
    }
    $phases = [ordered]@{ status = "unavailable"; total = 0; complete = 0; in_progress = 0; pending = 0 }
    if ($files.task_plan.status -eq "readable") {
        try {
            $item = Get-Item -LiteralPath $files.task_plan.path -Force -ErrorAction Stop
            if ($item.Length -gt 262144) { $phases.status = "too_large" }
            else { $phases = Get-PhaseStatus -PlanFile $item.FullName -AsObject }
        } catch { $phases.status = "unavailable" }
    }
    $planId = $null
    if ($Kind -ne "root") { $planId = $Id }
    return [ordered]@{ kind = $Kind; plan_id = $planId; ownership = "unknown"; files = $files; phases = $phases }
}

function Test-RealDirectory {
    param([string]$Path)
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    return [bool]($item -and $item.PSIsContainer -and
        ([string]$item.LinkType) -notin @('SymbolicLink', 'Junction') -and (Test-WithinRoot $Path))
}

# Listing and moving require a contained directory and a regular, contained file.
function Test-RealPlanDirectory {
    param([string]$Path)
    if (-not (Test-RealDirectory $Path)) { return $false }
    $planItem = Get-Item -LiteralPath (Join-Path $Path 'task_plan.md') -Force -ErrorAction SilentlyContinue
    return [bool]($planItem -and -not $planItem.PSIsContainer -and
        ([string]$planItem.LinkType) -notin @('SymbolicLink', 'Junction') -and
        (Test-WithinRoot $planItem.FullName))
}

# A plan ID must match its directory entry exactly. NTFS and default APFS
# find alpha for ALPHA and Win32 drops a trailing dot, which would archive
# under another name and slip past the guards below.
function Test-ExactEntry {
    param([string]$Parent, [string]$Name)
    return [bool](Get-ChildItem -LiteralPath $Parent -Force -Directory -ErrorAction SilentlyContinue |
        Where-Object Name -ceq $Name)
}

# True when a slug names the source directory itself, not merely the same
# string: the resolver would select alpha for ALPHA or alpha. there.
function Test-NamesSource {
    param([string]$Slug, [string]$Source)
    if (-not (Test-ValidSlug $Slug)) { return $false }
    try {
        $comparison = [StringComparison]::Ordinal
        if ($script:IsWindowsHost) { $comparison = [StringComparison]::OrdinalIgnoreCase }
        return (Get-FinalPath (Join-Path $PlanRoot $Slug)).Equals((Get-FinalPath $Source), $comparison)
    } catch { return $false }
}

# Read the pointer as the resolver does and keep its spelling across a move.
function Get-PointerSlug {
    $pointerItem = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
    if (-not $pointerItem -or $pointerItem.PSIsContainer -or
        ([string]$pointerItem.LinkType) -in @('SymbolicLink', 'Junction') -or -not (Test-WithinRoot $ActiveFile)) { return $null }
    # Operators only: Get-Content -Raw yields $null for a zero-byte pointer.
    try { $content = Get-Content -LiteralPath $ActiveFile -Raw -Encoding UTF8 -ErrorAction Stop } catch { return $null }
    return "$content" -replace ('^' + [char]0xFEFF + '|\s'), ''
}

# Moves and selectors on both shells share one exclusive creation claim.
# DeleteOnClose removes only our claim. Never steal an existing lock.
function Enter-PointerLock {
    $lockPath = Join-Path $PlanRoot '.active_plan.lock'
    for ($i = 0; $i -lt 40; $i++) {
        try {
            return [IO.FileStream]::new($lockPath, [IO.FileMode]::CreateNew,
                [IO.FileAccess]::Write, [IO.FileShare]::None, 1, [IO.FileOptions]::DeleteOnClose)
        } catch [IO.IOException] {
            Start-Sleep -Milliseconds 50
        }
    }
    throw 'Error: Cannot claim .planning/.active_plan.lock. Check for an active writer before recovering a stale lock.'
}

# Archived plans with the listing filters; no entry is canonicalized.
function Get-ArchivedCount {
    if (-not (Test-RealDirectory $ArchiveRoot)) { return 0 }
    $count = 0
    foreach ($entry in (Get-ChildItem -LiteralPath $ArchiveRoot -Directory -Force -ErrorAction SilentlyContinue)) {
        if (([string]$entry.LinkType) -in @('SymbolicLink', 'Junction') -or -not (Test-ValidSlug $entry.Name)) { continue }
        $planItem = Get-Item -LiteralPath (Join-Path $entry.FullName 'task_plan.md') -Force -ErrorAction SilentlyContinue
        if ($planItem -and -not $planItem.PSIsContainer -and ([string]$planItem.LinkType) -notin @('SymbolicLink', 'Junction')) { $count++ }
    }
    return $count
}

function Get-ListingSelection {
    $result = [ordered]@{ status = "unknown"; plan_id = $null }
    if ($env:PWF_PLAN_ROOT) {
        $pin = $env:PWF_PLAN_ROOT
        if ($pin -match '^(?:\\\\|//)' -or $pin -notmatch '^(?:/|[A-Za-z]:[\\/])' -or -not (Test-Path -LiteralPath $pin -PathType Container)) {
            $result.status = "rejected"; return $result
        }
        try {
            $comparison = [StringComparison]::Ordinal
            if ($script:IsWindowsHost) { $comparison = [StringComparison]::OrdinalIgnoreCase }
            if (-not (Get-FinalPath $pin).TrimEnd('\', '/').Equals((Get-FinalPath $ProjectRoot).TrimEnd('\', '/'), $comparison)) {
                $result.status = "outside_scope"; return $result
            }
        } catch { $result.status = "rejected"; return $result }
    }
    $planningItem = Get-Item -LiteralPath $PlanRoot -Force -ErrorAction SilentlyContinue
    if ($planningItem -and (([string]$planningItem.LinkType) -in @('SymbolicLink', 'Junction') -or -not (Test-WithinRoot $PlanRoot))) {
        if ($env:PLAN_ID) { $result.status = "rejected" }
        return $result
    }
    $resolver = Join-Path $PSScriptRoot 'resolve-plan-dir.ps1'
    if (-not (Test-Path -LiteralPath $resolver -PathType Leaf)) { return $result }
    $pointerItem = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
    if (-not $env:PLAN_ID -and $pointerItem -and -not $pointerItem.PSIsContainer -and $pointerItem.Length -gt 256) { return $result }
    $resolved = & $resolver 2>$null
    if ($resolved) {
        $result.status = "selected"
        $result.plan_id = Split-Path -Leaf ([string]$resolved).TrimEnd('\', '/')
    } elseif ((& $resolver -CheckAmbiguity 2>$null) -eq 'PWF_PLAN_AMBIGUOUS_V1') { $result.status = "ambiguous" }
    elseif ($env:PLAN_ID) { $result.status = "rejected" }
    elseif ((Get-ListingFileMetadata (Join-Path $ProjectRoot 'task_plan.md')).status -eq 'readable') { $result.status = "legacy_root" }
    elseif ($env:PWF_PLAN_ROOT) { $result.status = "rejected" }
    else { $result.status = "none" }
    return $result
}

# Every non-ASCII character as \uXXXX, one escape per UTF-16 code unit, so
# the text is pure ASCII and decodes the same under every console code page.
function ConvertTo-AsciiJson {
    param([string]$Text)
    return [regex]::Replace($Text, '[^\x00-\x7F]', [Text.RegularExpressions.MatchEvaluator]{
        param($match) '\u{0:x4}' -f [int][char]$match.Value
    })
}

function Show-PlanListJson {
    param([switch]$ArchivedOnly)
    $displayRoot = Get-FinalPath $ProjectRoot
    $pointer = [ordered]@{ plan_id = $null; status = "missing" }
    $pointerItem = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
    if ($pointerItem) {
        $pointer.status = "invalid"
        if (([string]$pointerItem.LinkType) -in @('SymbolicLink', 'Junction')) { $pointer.status = "excluded" }
        elseif (-not $pointerItem.PSIsContainer -and $pointerItem.Length -le 256 -and (Test-WithinRoot $ActiveFile)) {
            $active = Get-CurrentActivePlan
            if ($active) {
                $pointer.plan_id = $active; $pointer.status = "dangling"
                $activeDir = Join-Path $PlanRoot $active
                $activeItem = Get-Item -LiteralPath $activeDir -Force -ErrorAction SilentlyContinue
                $activeMetadata = Get-ListingFileMetadata (Join-Path $activeDir 'task_plan.md')
                if ($activeItem -and ([string]$activeItem.LinkType) -notin @('SymbolicLink', 'Junction') -and $activeMetadata.status -eq "readable") { $pointer.status = "present" }
            }
        }
    }
    $report = [ordered]@{ schema_version = 1; scope = [ordered]@{ project_root = $displayRoot; source = "cwd" }; shared_default = $pointer; selection = (Get-ListingSelection); host_session = $null; archived_count = (Get-ArchivedCount); candidates = @(); limits = [ordered]@{ limit = [int]$Limit; offset = [int]$Offset; returned = 0; truncated = $false; next_offset = $null; skipped = 0 }; warnings = @() }
    $entries = New-Object 'System.Collections.Generic.List[object]'
    # -Archived lists .planning\.archive with the same filters and no root candidate.
    $scanRoot = $PlanRoot; $kind = 'named'
    if ($ArchivedOnly) { $scanRoot = $ArchiveRoot; $kind = 'archived' }
    if (-not $ArchivedOnly) {
        foreach ($name in @('task_plan.md', 'findings.md', 'progress.md')) {
            if (Get-Item -LiteralPath (Join-Path $ProjectRoot $name) -Force -ErrorAction SilentlyContinue) {
                $entries.Add(@{ Directory = $displayRoot; Id = ''; Kind = 'root' }); break
            }
        }
    }
    if (Test-Path -LiteralPath $scanRoot -PathType Container) {
        $planningItem = Get-Item -LiteralPath $PlanRoot -Force -ErrorAction SilentlyContinue
        $scanItem = Get-Item -LiteralPath $scanRoot -Force -ErrorAction SilentlyContinue
        if (([string]$planningItem.LinkType) -in @('SymbolicLink', 'Junction') -or ([string]$scanItem.LinkType) -in @('SymbolicLink', 'Junction') -or -not (Test-WithinRoot $scanRoot)) { $report.limits.skipped++ }
        else {
            # -Force: a plan directory carrying the Hidden attribute is a plan to
            # every other route; slug validation still drops dot-prefixed names.
            $names = [string[]]@(Get-ChildItem -LiteralPath $scanRoot -Directory -Force -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
            [Array]::Sort($names, [StringComparer]::Ordinal)
            foreach ($name in $names) {
                if (-not (Test-ValidSlug $name)) { continue }
                $directory = Join-Path $scanRoot $name
                $item = Get-Item -LiteralPath $directory -Force -ErrorAction SilentlyContinue
                $planFile = Join-Path $directory 'task_plan.md'
                $planItem = Get-Item -LiteralPath $planFile -Force -ErrorAction SilentlyContinue
                if (([string]$item.LinkType) -in @('SymbolicLink', 'Junction') -or ($planItem -and ([string]$planItem.LinkType) -in @('SymbolicLink', 'Junction')) -or -not (Test-WithinRoot $directory)) { $report.limits.skipped++; continue }
                if ($planItem -and -not $planItem.PSIsContainer) { $entries.Add(@{ Directory = $directory; Id = $name; Kind = $kind }) }
            }
        }
    }
    $encoding = New-Object Text.UTF8Encoding($false)
    # Measure the form that is written: UTF-8 bytes for a direct -File run,
    # the escaped ASCII text otherwise (escaping can triple non-ASCII paths).
    $direct = Test-DirectFileInvocation
    $measure = { param([string]$Text) if ($direct) { $encoding.GetByteCount($Text) } else { (ConvertTo-AsciiJson $Text).Length } }
    for ($index = [int]$Offset; $index -lt $entries.Count; $index++) {
        if ($report.limits.returned -ge [int]$Limit) { $report.limits.truncated = $true; $report.limits.next_offset = $index; break }
        $entry = $entries[$index]
        $candidate = Get-ListingCandidate -Directory $entry.Directory -Id $entry.Id -Kind $entry.Kind
        $report.candidates += $candidate
        if ((& $measure ($report | ConvertTo-Json -Depth 10 -Compress)) -gt 15800) {
            $report.candidates = @($report.candidates | Select-Object -SkipLast 1)
            $report.limits.truncated = $true; $report.limits.next_offset = $index
            if ($report.limits.returned -eq 0) { $report.limits.skipped++; $report.limits.next_offset = $index + 1 }
            break
        }
        $report.limits.returned++
    }
    if ($report.limits.skipped) { $report.warnings = @('linked_unsafe_or_oversized_entries_skipped') }
    $serialized = $report | ConvertTo-Json -Depth 10 -Compress
    if ((& $measure $serialized) -gt 16383) { $serialized = '{"schema_version":1,"error":"project_path_exceeds_output_limit"}' }
    if ($direct) {
        # The command-line entry writes one UTF-8 line ending in LF, whatever
        # the console code page; the console setting is restored afterwards.
        $previousEncoding = [Console]::OutputEncoding
        try {
            [Console]::OutputEncoding = $encoding
            [Console]::Write($serialized + [char]10)
        } finally { [Console]::OutputEncoding = $previousEncoding }
    } else {
        # Every other entry (a session, -Command, a positional script path)
        # hands the document to the pipeline, whose host encodes it with the
        # console code page; ASCII-only text survives that unchanged.
        Write-Output (ConvertTo-AsciiJson $serialized)
    }
}

function Show-PlanList {
    if (-not (Test-Path -LiteralPath $PlanRoot -PathType Container)) {
        Write-Output "No planning directory found."
        return
    }
    if (-not (Test-WithinRoot $PlanRoot)) {
        Write-Error "Error: planning directory is outside the project or cannot be verified."
        exit 1
    }
    $active = Get-CurrentActivePlan
    Write-Output "Available plans:"
    Write-Output "[active] marks the shared .active_plan pointer; listing does not bind this session."
    $found = $false
    foreach ($plan in (Get-ChildItem -LiteralPath $PlanRoot -Directory -Force -ErrorAction SilentlyContinue | Sort-Object Name)) {
        if (-not (Test-ValidSlug $plan.Name) -or -not (Test-RealPlanDirectory $plan.FullName)) { continue }
        $planFile = Join-Path $plan.FullName "task_plan.md"
        try { $status = Get-PhaseStatus $planFile } catch { continue }
        $marker = ""
        if ($plan.Name -ceq $active) { $marker = " [active]" }
        Write-Output "- $($plan.Name)$marker - $status"
        $found = $true
    }
    if (-not $found) { Write-Output "No named plans found." }
    else { Write-Output "Archive a finished plan with -Archive <id> (preview first; nothing is deleted)." }
    $archivedCount = Get-ArchivedCount
    if ($archivedCount -gt 0) { Write-Output "$archivedCount archived plan(s): -List -Archived" }
}

function Show-ArchivedList {
    if (-not (Test-Path -LiteralPath $PlanRoot -PathType Container)) {
        Write-Output "No planning directory found."
        return
    }
    if (-not (Test-RealDirectory $PlanRoot)) {
        Write-Error "Error: planning directory is outside the project or cannot be verified."
        exit 1
    }
    $found = $false
    if (Test-RealDirectory $ArchiveRoot) {
        foreach ($entry in (Get-ChildItem -LiteralPath $ArchiveRoot -Directory -Force -ErrorAction SilentlyContinue | Sort-Object Name)) {
            if (-not (Test-ValidSlug $entry.Name) -or -not (Test-RealPlanDirectory $entry.FullName)) { continue }
            try { $status = Get-PhaseStatus (Join-Path $entry.FullName 'task_plan.md') } catch { continue }
            if (-not $found) { Write-Output "Archived plans:" }
            Write-Output "- $($entry.Name) - $status"
            $found = $true
        }
    }
    if ($found) { Write-Output "Restore with -Restore <id>." } else { Write-Output "No archived plans found." }
}

# Archive and restore (#355): a finished plan moves to .planning\.archive\<id>
# with one rename and comes back the same way. Dot-prefixed names are never
# plans on any route, so an archived plan is invisible to every resolver and
# the remaining named plans select automatically again. Refuse invalid inputs
# before renaming. After the rename, any uncertainty is a partial success.
function Invoke-PlanMove {
    param([string]$Operation, [string]$Id, [switch]$Apply)
    $archive = $Operation -eq 'archive'
    if (-not (Test-ValidSlug $Id)) { throw "Error: invalid plan ID. Use a named directory under .planning." }
    if (-not (Test-Path -LiteralPath $PlanRoot -PathType Container)) { throw "Error: planning directory not found: $PlanRoot" }
    if (-not (Test-RealDirectory $PlanRoot)) { throw "Error: planning directory is outside the project, is a link, or cannot be verified." }
    if ($archive) {
        $source = Join-Path $PlanRoot $Id
        $parent = $ArchiveRoot
        if (-not (Test-RealPlanDirectory $source) -or -not (Test-ExactEntry $PlanRoot $Id)) { throw "Error: no plan to archive at $source (needs a real directory inside the project with a regular task_plan.md)." }
        if (Test-NamesSource -Slug $env:PLAN_ID -Source $source) { throw "Error: PLAN_ID selects this plan in the current environment; unset it before archiving." }
        if ((Get-Item -LiteralPath $ArchiveRoot -Force -ErrorAction SilentlyContinue) -and -not (Test-RealDirectory $ArchiveRoot)) {
            throw "Error: archive directory is not a real directory inside the project: $ArchiveRoot"
        }
    } else {
        $source = Join-Path $ArchiveRoot $Id
        $parent = $PlanRoot
        if (-not (Test-RealDirectory $ArchiveRoot)) { throw "Error: no archive directory inside the project at $ArchiveRoot" }
        if (-not (Test-RealPlanDirectory $source) -or -not (Test-ExactEntry $ArchiveRoot $Id)) { throw "Error: no archived plan at $source (needs a real directory inside the project with a regular task_plan.md)." }
    }
    $destination = Join-Path $parent $Id
    if (Get-Item -LiteralPath $destination -Force -ErrorAction SilentlyContinue) {
        $remedy = 'restore'; if (-not $archive) { $remedy = 'archive' }
        throw "Error: $destination already exists; $remedy or rename it first."
    }
    # Resolve aliases before the move and re-read the pointer afterwards.
    $pointerBefore = if ($archive) { Get-PointerSlug }
    $namesPointer = $archive -and (Test-NamesSource -Slug $pointerBefore -Source $source)
    if (-not $Apply) {
        $planFile = Join-Path $source 'task_plan.md'
        try { $phases = Get-PhaseStatus -PlanFile $planFile -AsObject } catch { throw "Error: cannot read $planFile" }
        $summary = "$($phases.complete)/$($phases.total) complete, $($phases.in_progress) in_progress, $($phases.pending) pending"
        if ($archive) {
            Write-Output "Would archive plan: $Id ($summary)"
            Write-Output "  from: $source"
            Write-Output "  to:   $destination"
            if ($phases.total -eq 0 -or $phases.complete -ne $phases.total) { Write-Output "  Note: not all phases are complete." }
            if ($namesPointer) { Write-Output "  The shared default (.active_plan) names this plan and will be cleared." }
            Write-Output "The plan is moved, never deleted. Restore with: set-active-plan.ps1 -Restore $Id"
        } else {
            Write-Output "Would restore plan: $Id ($summary)"
            Write-Output "  from: $source"
            Write-Output "  to:   $destination"
            Write-Output "The plan is moved, never deleted."
        }
        Write-Output "Run again with -Yes to apply."
        return
    }
    $archiveMarker = $null
    if ($archive -and -not (Test-Path -LiteralPath $ArchiveRoot -PathType Container)) {
        # CreateDirectory alone also succeeds for an existing directory.
        # Publish a private directory by rename, so cleanup never claims an
        # archive created by another writer between inspection and creation.
        $token = [guid]::NewGuid().ToString('N')
        $staging = Join-Path $PlanRoot ('.archive.' + $token)
        $ownerName = '.owner.' + $token
        $stagedMarker = Join-Path $staging $ownerName
        $archiveMarker = Join-Path $ArchiveRoot $ownerName
        try {
            [IO.Directory]::CreateDirectory($stagedMarker) | Out-Null
            [IO.Directory]::Move($staging, $ArchiveRoot)
        } catch {
            try {
                [IO.Directory]::Delete($stagedMarker, $false)
                [IO.Directory]::Delete($staging, $false)
            } catch { }
            throw "Error: could not create $ArchiveRoot"
        }
        if (-not (Test-RealDirectory $ArchiveRoot)) { throw "Error: archive directory cannot be verified after creation: $ArchiveRoot" }
    }
    # One rename only: Directory.Move never copies across volumes and never
    # overwrites, so a concurrent destination fails instead of nesting.
    $renamed = $false
    $problem = ''
    try {
        [IO.Directory]::Move($source, $destination)
        $renamed = $true
    } catch {
        throw "Error: could not move $source to ${destination}: $($_.Exception.Message)"
    } finally {
        # A competing writer may have replaced our new archive. Require our
        # marker before removing the empty directory after a failed rename.
        if ($archiveMarker) {
            try {
                if (-not (Test-RealDirectory $ArchiveRoot)) { throw 'archive root changed' }
                [IO.Directory]::Delete($archiveMarker, $false)
                if (-not $renamed) { [IO.Directory]::Delete($ArchiveRoot, $false) }
            } catch { $problem = 'could not reconcile the archive marker' }
        }
    }
    # The rename committed. Reconcile only the same safe selection, even if
    # task_plan.md is temporarily unavailable at the destination.
    $pointerState = 'unchanged'
    $sourceGone = $false
    try {
        $sourceGone = -not (Test-Path -LiteralPath $source -ErrorAction Stop)
        if (-not $sourceGone -or -not (Test-RealPlanDirectory $destination)) {
            $problem = 'could not verify both locations'
        }
    } catch { $problem = 'could not verify both locations' }
    if ($namesPointer -and $sourceGone) {
        try {
            $current = Get-PointerSlug
            if ($null -eq $current) {
                $pointerState = 'could not verify'
                $problem = 'inspection required'
            } elseif ($current -ceq $pointerBefore) {
                [IO.File]::Delete($ActiveFile)
                $pointerState = 'cleared'
            } else {
                $pointerState = 'new selection kept'
            }
        } catch {
            $pointerState = 'could not clear'
            $problem = 'inspection required'
        }
    }
    if ($problem) {
        [Console]::Error.WriteLine("Partial success: $Operation rename succeeded, but $problem. .active_plan: $pointerState. Inspect both paths before retrying.")
        [Console]::Error.WriteLine("  from: $source")
        [Console]::Error.WriteLine("  to:   $destination")
        exit 2
    }
    if ($archive) {
        Write-Output "Archived plan: $Id"
        Write-Output "  to: $destination"
        if ($pointerState -eq 'cleared') {
            Write-Output "  Cleared the shared default (.active_plan), which named this plan."
        }
        Write-Output "Restore with: set-active-plan.ps1 -Restore $Id"
    } else {
        Write-Output "Restored plan: $Id"
        Write-Output "  to: $destination"
        Write-Output "To make it the default: set-active-plan.ps1 $Id   To pin a session: `$env:PLAN_ID = '$Id'"
    }
}

if ($Help -or $PlanId -eq "--help" -or $PlanId -eq "-h") {
    Write-Output "Usage: set-active-plan.ps1 [-List [-Archived]|-l|--list|-VerifyRoot|PLAN_ID]"
    Write-Output "       set-active-plan.ps1 -Archive <id> [-Yes] | -Restore <id> [-Yes]"
    Write-Output "-List -Json [-Archived] [-Limit 1..100] [-Offset N] emits bounded metadata, including root files."
    Write-Output "-Archive moves a named plan to .planning\.archive\<id>; -Restore moves it back."
    Write-Output "Both preview until -Yes is given, never copy, and never delete."
    exit 0
}

if ($PSBoundParameters.ContainsKey('Archive') -or $PSBoundParameters.ContainsKey('Restore')) {
    $operation = 'archive'; $switchName = '-Archive'; $target = $Archive
    if ($PSBoundParameters.ContainsKey('Restore')) { $operation = 'restore'; $switchName = '-Restore'; $target = $Restore }
    if (($PSBoundParameters.ContainsKey('Archive') -and $PSBoundParameters.ContainsKey('Restore')) -or
        $List -or $Json -or $VerifyRoot -or $Archived -or $PlanId -or
        $PSBoundParameters.ContainsKey('Limit') -or $PSBoundParameters.ContainsKey('Offset')) {
        Write-Error "Error: archive or restore one plan in its own call: -Archive <id> [-Yes] or -Restore <id> [-Yes]."
        exit 1
    }
    if (-not $target) {
        Write-Error "Error: $switchName needs a plan ID: $switchName <id> [-Yes]"
        exit 1
    }
    $moveLock = $null
    try {
        if ($Yes) {
            if (-not (Test-RealDirectory $PlanRoot)) { throw "Error: planning directory missing or unsafe: $PlanRoot" }
            $moveLock = Enter-PointerLock
        }
        Invoke-PlanMove -Operation $operation -Id $target -Apply:$Yes
    } catch { Write-Error $_.Exception.Message; exit 1 }
    finally { if ($moveLock) { $moveLock.Dispose() } }
    exit 0
}
if ($Yes) {
    Write-Error "Error: -Yes is only valid with -Archive or -Restore."
    exit 1
}
if ($Archived -and -not $List) {
    Write-Error "Error: -Archived is a listing option: -List -Archived or -List -Json -Archived."
    exit 1
}

# Read-only preflight for callers that are about to create a plan. Allow
# a bounded wait for another writer before publishing anything.
if ($VerifyRoot) {
    if ($List -or $PlanId) {
        Write-Error "Error: verify the planning root in a separate call."
        exit 1
    }
    if ((Test-Path -LiteralPath $PlanRoot -PathType Container) -and -not (Test-WithinRoot $PlanRoot)) {
        Write-Error "Error: planning directory is outside the project or cannot be verified."
        exit 1
    }
    $lockPath = Join-Path $PlanRoot '.active_plan.lock'
    for ($i = 0; Get-Item -LiteralPath $lockPath -Force -ErrorAction SilentlyContinue; $i++) {
        if ($i -ge 40) {
            Write-Error 'Error: Cannot claim .planning/.active_plan.lock. Check for an active writer before recovering a stale lock.'
            exit 1
        }
        Start-Sleep -Milliseconds 50
    }
    $existingPointer = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
    if ($existingPointer -and -not (Test-SafeActiveFile)) {
        Write-Error "Error: the active plan pointer must be a regular file within the project."
        exit 1
    }
    exit 0
}

if ($Json -or $PSBoundParameters.ContainsKey('Limit') -or $PSBoundParameters.ContainsKey('Offset')) {
    if (-not $List -or $PlanId -or -not $Json -or $Limit -cnotmatch '^(?:0|[1-9][0-9]{0,5})$' -or $Offset -cnotmatch '^(?:0|[1-9][0-9]{0,5})$' -or [int]$Limit -lt 1 -or [int]$Limit -gt 100) {
        Write-Error 'Error: use -List -Json with limit 1..100 and nonnegative offset; selection is a separate operation.'
        exit 1
    }
    Show-PlanListJson -ArchivedOnly:$Archived
    exit 0
}

if ($List -or $PlanId -eq "--list" -or $PlanId -eq "-l") {
    if ($List -and $PlanId) {
        Write-Error "Error: list plans or set PLAN_ID in separate calls."
        exit 1
    }
    if ($Archived) { Show-ArchivedList } else { Show-PlanList }
    exit 0
}

if ($PlanId -eq "") {
    $current = ""
    if ((Test-Path -LiteralPath $PlanRoot -PathType Container) -and -not (Test-WithinRoot $PlanRoot)) {
        Write-Error "Error: planning directory is outside the project or cannot be verified."
        exit 1
    }
    if (Test-WithinRoot $PlanRoot) { $current = Get-CurrentActivePlan }
    if ($current) {
        $planDir = Join-Path $PlanRoot $current
        if ((Test-Path -LiteralPath $planDir -PathType Container) -and (Test-WithinRoot $planDir)) {
            Write-Output "Active plan: $current"
            Write-Output "Path: $planDir"
        } else {
            Write-Output "Active plan pointer: $current (directory not found or outside project - stale pointer)"
        }
    } else {
        Write-Output "No active plan set."
    }
    exit 0
}

if (-not (Test-ValidSlug $PlanId)) {
    Write-Error "Error: invalid plan ID. Use letters, numbers, underscores, dots, or hyphens; start with a letter, number, or underscore."
    exit 1
}
$PlanDir = Join-Path $PlanRoot $PlanId
if (-not (Test-Path -LiteralPath $PlanDir -PathType Container)) {
    Write-Error "Error: plan directory not found: $PlanDir"
    Write-Error "Run: init-session.sh `"$PlanId`" to create it, or check .planning\ for available plans."
    exit 1
}
$planDirItem = Get-Item -LiteralPath $PlanDir -Force -ErrorAction SilentlyContinue
if ($planDirItem -and (([string]$planDirItem.LinkType) -in @('SymbolicLink', 'Junction'))) {
    Write-Error "Error: plan directory is a symlink or junction and no route selects it: $PlanDir"
    exit 1
}
if (-not (Test-WithinRoot $PlanRoot) -or -not (Test-WithinRoot $PlanDir)) {
    Write-Error "Error: plan directory must remain within the project."
    exit 1
}
$activeItem = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
if ($activeItem -and -not (Test-SafeActiveFile)) {
    Write-Error "Error: the active plan pointer must be a regular file within the project."
    exit 1
}

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
# Replace the directory entry instead of truncating an existing inode: a
# hardlinked pointer must not overwrite another file. The exclusive temporary
# file and caller-owned backup live beside the pointer, keeping replacement on
# the same filesystem. Naming the backup prevents ReplaceFile from inventing
# an unowned ~RF*.TMP path if its final rename fails.
$operationId = [guid]::NewGuid().ToString('N')
$tempFile = Join-Path $PlanRoot ('.active_plan.' + $operationId + '.tmp')
$backupFile = Join-Path $PlanRoot ('.active_plan.' + $operationId + '.replace-backup')
$createdTemp = $false
$failureMessage = ""
$backupResolved = $true
$replaced = $false
$pointerLock = $null
try {
    $pointerLock = Enter-PointerLock
    if (-not (Test-RealDirectory $PlanDir)) { throw 'plan directory changed during selection' }
    $stream = [IO.File]::Open($tempFile, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    $createdTemp = $true
    try {
        $bytes = $utf8NoBom.GetBytes($PlanId)
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush()
    } finally { $stream.Dispose() }
    $maxAttempts = 20
    for ($attempt = 1; $attempt -le $maxAttempts; $attempt++) {
        try {
            $currentActive = Get-Item -LiteralPath $ActiveFile -Force -ErrorAction SilentlyContinue
            if ($currentActive) {
                if (-not (Test-SafeActiveFile)) {
                    throw [InvalidOperationException]::new("the active plan pointer became unsafe during replacement")
                }
                [IO.File]::Replace($tempFile, $ActiveFile, $backupFile)
            } else {
                [IO.File]::Move($tempFile, $ActiveFile)
            }
            $replaced = $true
            break
        } catch [IO.IOException] {
            if (-not (Resolve-OwnedPointerBackup -BackupFile $backupFile)) {
                throw [IO.IOException]::new("could not safely recover the active plan pointer after replacement failure")
            }
            if ($attempt -eq $maxAttempts) { throw }
            Start-Sleep -Milliseconds 25
        }
    }
} catch {
    $failureMessage = $_.Exception.Message
} finally {
    if (-not (Resolve-OwnedPointerBackup -BackupFile $backupFile -ReplaceSucceeded:$replaced)) {
        # The pointer was written; a leftover backup is clutter, not failure.
        if ($replaced) { Write-Warning "could not remove the replacement backup $backupFile" }
        else { $backupResolved = $false }
    }
    if ($createdTemp -and (Test-Path -LiteralPath $tempFile)) {
        Remove-Item -LiteralPath $tempFile -Force -ErrorAction SilentlyContinue
    }
    if ($pointerLock) { $pointerLock.Dispose() }
}
if (-not $backupResolved) {
    Write-Error "Error: could not safely recover the active plan pointer backup."
    exit 1
}
if ($failureMessage) {
    Write-Error "Error: could not set the active plan pointer: $failureMessage"
    exit 1
}
Write-Output "Active plan set to: $PlanId"
Write-Output "Path: $PlanDir"
Write-Output ""
Write-Output "To pin this terminal session only:"
Write-Output "`$env:PLAN_ID = '$PlanId'"
