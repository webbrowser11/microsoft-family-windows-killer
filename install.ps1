#Requires -Version 5.1
<#
    Installer for msfamilymonitor_killer.

    Downloads the exe, validates it, installs it to a stable per-user location,
    adds that location to the user PATH (console convenience only - the task
    always uses the absolute path) and registers the logon task as SYSTEM.

    -LocalExe <path>   use a local binary instead of downloading
    -Sha256 <hex>      pin an exact build; mismatch aborts
    -DownloadDir <p>   where the download lands (default: %TEMP%)
    -KeepDownload      leave the downloaded file in place
    -SkipPath/-SkipTask  leave out either half

    Keep this file pure ASCII. PowerShell 5.1 parses .ps1 as ANSI when there is
    no BOM, so any non-ASCII byte can break string terminators.
#>
[CmdletBinding()]
param(
    [string]$Url = 'https://github.com/webbrowser11/microsoft-family-windows-killer/raw/refs/heads/main/msfm_killer.exe',
    [string]$LocalExe,
    [string]$Sha256,
    [string]$DownloadDir = $env:TEMP,
    [string]$Dest = "$env:LOCALAPPDATA\Programs\msfamilymonitor_killer",
    [switch]$KeepDownload,
    [switch]$SkipPath,
    [switch]$SkipTask
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$ExeName = 'msfamilymonitor_killer.exe'
$MinBytes = 1MB

if (-not $PSCommandPath) {
    throw 'Run this as a file. Copy it to disk first; do not pipe it into iex.'
}

# ---------------------------------------------------------------- elevation

$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host 'Elevating...' -ForegroundColor Yellow
    $reArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"",
                '-Url', "`"$Url`"", '-DownloadDir', "`"$DownloadDir`"", '-Dest', "`"$Dest`"")
    if ($LocalExe) { $reArgs += @('-LocalExe', "`"$LocalExe`"") }
    if ($Sha256)   { $reArgs += @('-Sha256', $Sha256) }
    if ($KeepDownload) { $reArgs += '-KeepDownload' }
    if ($SkipPath) { $reArgs += '-SkipPath' }
    if ($SkipTask) { $reArgs += '-SkipTask' }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $reArgs
    return
}

Write-Host ''
Write-Host '  msfamilymonitor_killer installer' -ForegroundColor Cyan
Write-Host '  --------------------------------' -ForegroundColor DarkGray

# ---------------------------------------------------------------- acquire

$staging = $null
$downloaded = $false

if ($LocalExe) {
    if (-not (Test-Path -LiteralPath $LocalExe)) {
        throw "LocalExe not found: $LocalExe"
    }
    $Source = (Resolve-Path -LiteralPath $LocalExe).Path
    Write-Host "  [1/6] Using local file: $Source" -ForegroundColor DarkGray
}
else {
    $beside = Join-Path $PSScriptRoot $ExeName
    if (Test-Path -LiteralPath $beside) {
        $Source = $beside
        Write-Host '  [1/6] Using file next to this script' -ForegroundColor DarkGray
    }
    else {
        if ($Url -notmatch '^https://') { throw "Url must be https: $Url" }
        if (-not (Test-Path -LiteralPath $DownloadDir)) {
            New-Item -ItemType Directory -Path $DownloadDir -Force | Out-Null
        }
        $staging = Join-Path $DownloadDir $ExeName
        Write-Host "  [1/6] Downloading to $staging" -ForegroundColor DarkGray

        try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

        try {
            Invoke-WebRequest -Uri $Url -OutFile $staging -UseBasicParsing -MaximumRedirection 5
        }
        catch {
            throw "Download failed: $($_.Exception.Message)"
        }
        $Source = $staging
        $downloaded = $true
    }
}

# ---------------------------------------------------------------- validate

$info = Get-Item -LiteralPath $Source

if ($info.Length -lt $MinBytes) {
    throw "Downloaded file is only $($info.Length) bytes - probably an error page, not the exe."
}

$fs = [IO.File]::OpenRead($Source)
try {
    $hdr = New-Object byte[] 2
    [void]$fs.Read($hdr, 0, 2)
}
finally { $fs.Dispose() }

if ($hdr[0] -ne 0x4D -or $hdr[1] -ne 0x5A) {
    throw 'File does not start with MZ. Not a Windows executable.'
}

$hash = (Get-FileHash -LiteralPath $Source -Algorithm SHA256).Hash
Write-Host "  [2/6] Validated PE, $([math]::Round($info.Length / 1MB, 1)) MB" -ForegroundColor Green
Write-Host "        SHA256 $hash" -ForegroundColor DarkGray

if ($Sha256) {
    if ($hash -ne $Sha256.Trim().ToUpperInvariant()) {
        throw "Hash mismatch.`n  expected $($Sha256.Trim().ToUpperInvariant())`n  actual   $hash"
    }
    Write-Host '        Hash matches the pinned value' -ForegroundColor Green
}

$sigcheck = Get-AuthenticodeSignature -LiteralPath $Source
Write-Host "        Signature: $($sigcheck.Status)" -ForegroundColor DarkGray

# ---------------------------------------------------------------- install file

if (-not (Test-Path -LiteralPath $Dest)) {
    New-Item -ItemType Directory -Path $Dest -Force | Out-Null
}
$Installed = Join-Path $Dest $ExeName

Get-Process -Name 'msfamilymonitor_killer' -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300

Copy-Item -LiteralPath $Source -Destination $Installed -Force
Unblock-File -LiteralPath $Installed -ErrorAction SilentlyContinue
Write-Host "  [3/6] Installed to $Dest" -ForegroundColor Green

# ---------------------------------------------------------------- PATH

if ($SkipPath) {
    Write-Host '  [4/6] PATH skipped (-SkipPath)' -ForegroundColor DarkGray
}
else {
    $current = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $current) { $current = '' }
    $entries = @($current -split ';' | Where-Object { $_ -ne '' })

    if ($entries -contains $Dest) {
        Write-Host '  [4/6] Already on PATH' -ForegroundColor DarkGray
    }
    else {
        $newPath = (@($entries) + $Dest) -join ';'
        [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
        Write-Host '  [4/6] Added to user PATH' -ForegroundColor Green

        if ($newPath.Length -gt 1800) {
            Write-Host "        Warning: user PATH is $($newPath.Length) chars. Legacy tools break past ~2047." -ForegroundColor Yellow
        }

        $sig = @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Auto)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam,
    string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
        try {
            $native = Add-Type -MemberDefinition $sig -Name W32 -Namespace Env -PassThru
            $r = [UIntPtr]::Zero
            [void]$native::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero,
                'Environment', 2, 3000, [ref]$r)
        }
        catch {
            Write-Host '        (PATH change applies to new logons only)' -ForegroundColor DarkGray
        }
    }
}

# ---------------------------------------------------------------- task

if ($SkipTask) {
    Write-Host '  [5/6] Logon task skipped (-SkipTask)' -ForegroundColor DarkGray
}
else {
    & $Installed --install
    if ($LASTEXITCODE -ne 0) { throw "Task registration failed (exit $LASTEXITCODE)." }
    Write-Host '  [5/6] Logon task registered' -ForegroundColor Green
}

# ---------------------------------------------------------------- verify

Write-Host ''
& $Installed --check
Write-Host ''

# ---------------------------------------------------------------- cleanup

$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'
$common  = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\Startup'
$strays = @()
foreach ($dir in @($startup, $common)) {
    if (Test-Path -LiteralPath $dir) {
        Get-ChildItem -LiteralPath $dir -Filter '*msfamilymonitor*' -ErrorAction SilentlyContinue |
            ForEach-Object { $strays += $_.FullName }
    }
}
if ($strays.Count -gt 0) {
    Write-Host '  [6/6] Startup-folder copies found - remove these, the task replaces them:' -ForegroundColor Yellow
    $strays | ForEach-Object { Write-Host "        $_" -ForegroundColor Yellow }
}
else {
    Write-Host '  [6/6] No startup-folder duplicates' -ForegroundColor Green
}

if ($downloaded -and -not $KeepDownload -and $staging -and (Test-Path -LiteralPath $staging)) {
    Remove-Item -LiteralPath $staging -Force -ErrorAction SilentlyContinue
    Write-Host "        Removed download from $DownloadDir" -ForegroundColor DarkGray
}

Write-Host ''
Write-Host '  Done. Open a new console and try: msfamilymonitor_killer --check' -ForegroundColor Cyan
Write-Host '  Log: %USERPROFILE%\wpcmon_del.log' -ForegroundColor DarkGray
Write-Host ''
