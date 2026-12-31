#Requires -Version 5.1
<#
    Installer for msfamilymonitor_killer.

    - Copies the exe to a stable per-user location.
    - Adds that location to the *user* PATH (console convenience only; the
      scheduled task always uses the absolute path).
    - Registers the logon task as SYSTEM so it runs silently, with rights.
    - Runs --check and reports.

    Run with -SkipPath or -SkipTask to opt out of either half.
#>
[CmdletBinding()]
param(
    [string]$Dest = "$env:LOCALAPPDATA\Programs\msfamilymonitor_killer",
    [switch]$SkipPath,
    [switch]$SkipTask
)

$ErrorActionPreference = 'Stop'
$ExeName = 'msfamilymonitor_killer.exe'

# ---------------------------------------------------------------- elevation

$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host 'Elevating...' -ForegroundColor Yellow
    $reArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"",
                '-Dest', "`"$Dest`"")
    if ($SkipPath) { $reArgs += '-SkipPath' }
    if ($SkipTask) { $reArgs += '-SkipTask' }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $reArgs
    return
}

# ---------------------------------------------------------------- source

$Source = Join-Path $PSScriptRoot $ExeName
if (-not (Test-Path -LiteralPath $Source)) {
    throw "$ExeName not found next to install.ps1. Both files must be in the same folder."
}

Write-Host ''
Write-Host '  msfamilymonitor_killer installer' -ForegroundColor Cyan
Write-Host '  --------------------------------' -ForegroundColor DarkGray

# ---------------------------------------------------------------- copy

if (-not (Test-Path -LiteralPath $Dest)) {
    New-Item -ItemType Directory -Path $Dest -Force | Out-Null
}
$Installed = Join-Path $Dest $ExeName

# Remove a running copy so the overwrite cannot fail
Get-Process -Name 'msfamilymonitor_killer' -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300

Copy-Item -LiteralPath $Source -Destination $Installed -Force
Write-Host "  [1/4] Installed to $Dest" -ForegroundColor Green

# ---------------------------------------------------------------- PATH

if ($SkipPath) {
    Write-Host '  [2/4] PATH skipped (-SkipPath)' -ForegroundColor DarkGray
}
else {
    $current = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $current) { $current = '' }
    $entries = @($current -split ';' | Where-Object { $_ -ne '' })

    if ($entries -contains $Dest) {
        Write-Host '  [2/4] Already on PATH' -ForegroundColor DarkGray
    }
    else {
        $newPath = (@($entries) + $Dest) -join ';'
        [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
        Write-Host "  [2/4] Added to user PATH" -ForegroundColor Green

        if ($newPath.Length -gt 1800) {
            Write-Host "        Warning: user PATH is $($newPath.Length) chars. Some legacy tools break past ~2047." -ForegroundColor Yellow
        }

        # Tell running Explorer about the change
        $sig = @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Auto)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam,
    string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
        try {
            $native = Add-Type -MemberDefinition $sig -Name W32 -Namespace Env -PassThru
            $result = [UIntPtr]::Zero
            [void]$native::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero,
                'Environment', 2, 3000, [ref]$result)
        }
        catch {
            Write-Host '        (PATH change will apply to new logons only)' -ForegroundColor DarkGray
        }
    }
}

# ---------------------------------------------------------------- task

if ($SkipTask) {
    Write-Host '  [3/4] Logon task skipped (-SkipTask)' -ForegroundColor DarkGray
}
else {
    & $Installed --install
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to register the logon task (exit $LASTEXITCODE)."
    }
    Write-Host '  [3/4] Logon task registered' -ForegroundColor Green
}

# ---------------------------------------------------------------- verify

Write-Host ''
& $Installed --check
Write-Host ''

# ---------------------------------------------------------------- advice

$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'
$commonStartup = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\Startup'
$strays = @()
foreach ($dir in @($startup, $commonStartup)) {
    if (Test-Path -LiteralPath $dir) {
        Get-ChildItem -LiteralPath $dir -Filter '*msfamilymonitor*' -ErrorAction SilentlyContinue |
            ForEach-Object { $strays += $_.FullName }
    }
}
if ($strays.Count -gt 0) {
    Write-Host '  [4/4] Startup-folder copies found — remove these, the task replaces them:' -ForegroundColor Yellow
    $strays | ForEach-Object { Write-Host "        $_" -ForegroundColor Yellow }
}
else {
    Write-Host '  [4/4] No startup-folder duplicates' -ForegroundColor Green
}

Write-Host ''
Write-Host '  Done. Open a new console and try: msfamilymonitor_killer --check' -ForegroundColor Cyan
Write-Host '  Log: %USERPROFILE%\wpcmon_del.log' -ForegroundColor DarkGray
Write-Host ''#Requires -Version 5.1
<#
    Installer for msfamilymonitor_killer.

    - Copies the exe to a stable per-user location.
    - Adds that location to the *user* PATH (console convenience only; the
      scheduled task always uses the absolute path).
    - Registers the logon task as SYSTEM so it runs silently, with rights.
    - Runs --check and reports.

    Run with -SkipPath or -SkipTask to opt out of either half.
#>
[CmdletBinding()]
param(
    [string]$Dest = "$env:LOCALAPPDATA\Programs\msfamilymonitor_killer",
    [switch]$SkipPath,
    [switch]$SkipTask
)

$ErrorActionPreference = 'Stop'
$ExeName = 'msfamilymonitor_killer.exe'

# ---------------------------------------------------------------- elevation

$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host 'Elevating...' -ForegroundColor Yellow
    $reArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"",
                '-Dest', "`"$Dest`"")
    if ($SkipPath) { $reArgs += '-SkipPath' }
    if ($SkipTask) { $reArgs += '-SkipTask' }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $reArgs
    return
}

# ---------------------------------------------------------------- source

$Source = Join-Path $PSScriptRoot $ExeName
if (-not (Test-Path -LiteralPath $Source)) {
    throw "$ExeName not found next to install.ps1. Both files must be in the same folder."
}

Write-Host ''
Write-Host '  msfamilymonitor_killer installer' -ForegroundColor Cyan
Write-Host '  --------------------------------' -ForegroundColor DarkGray

# ---------------------------------------------------------------- copy

if (-not (Test-Path -LiteralPath $Dest)) {
    New-Item -ItemType Directory -Path $Dest -Force | Out-Null
}
$Installed = Join-Path $Dest $ExeName

# Remove a running copy so the overwrite cannot fail
Get-Process -Name 'msfamilymonitor_killer' -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Milliseconds 300

Copy-Item -LiteralPath $Source -Destination $Installed -Force
Write-Host "  [1/4] Installed to $Dest" -ForegroundColor Green

# ---------------------------------------------------------------- PATH

if ($SkipPath) {
    Write-Host '  [2/4] PATH skipped (-SkipPath)' -ForegroundColor DarkGray
}
else {
    $current = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (-not $current) { $current = '' }
    $entries = @($current -split ';' | Where-Object { $_ -ne '' })

    if ($entries -contains $Dest) {
        Write-Host '  [2/4] Already on PATH' -ForegroundColor DarkGray
    }
    else {
        $newPath = (@($entries) + $Dest) -join ';'
        [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
        Write-Host "  [2/4] Added to user PATH" -ForegroundColor Green

        if ($newPath.Length -gt 1800) {
            Write-Host "        Warning: user PATH is $($newPath.Length) chars. Some legacy tools break past ~2047." -ForegroundColor Yellow
        }

        # Tell running Explorer about the change
        $sig = @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Auto)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam,
    string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
        try {
            $native = Add-Type -MemberDefinition $sig -Name W32 -Namespace Env -PassThru
            $result = [UIntPtr]::Zero
            [void]$native::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero,
                'Environment', 2, 3000, [ref]$result)
        }
        catch {
            Write-Host '        (PATH change will apply to new logons only)' -ForegroundColor DarkGray
        }
    }
}

# ---------------------------------------------------------------- task

if ($SkipTask) {
    Write-Host '  [3/4] Logon task skipped (-SkipTask)' -ForegroundColor DarkGray
}
else {
    & $Installed --install
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to register the logon task (exit $LASTEXITCODE)."
    }
    Write-Host '  [3/4] Logon task registered' -ForegroundColor Green
}

# ---------------------------------------------------------------- verify

Write-Host ''
& $Installed --check
Write-Host ''

# ---------------------------------------------------------------- advice

$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'
$commonStartup = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\Startup'
$strays = @()
foreach ($dir in @($startup, $commonStartup)) {
    if (Test-Path -LiteralPath $dir) {
        Get-ChildItem -LiteralPath $dir -Filter '*msfamilymonitor*' -ErrorAction SilentlyContinue |
            ForEach-Object { $strays += $_.FullName }
    }
}
if ($strays.Count -gt 0) {
    Write-Host '  [4/4] Startup-folder copies found — remove these, the task replaces them:' -ForegroundColor Yellow
    $strays | ForEach-Object { Write-Host "        $_" -ForegroundColor Yellow }
}
else {
    Write-Host '  [4/4] No startup-folder duplicates' -ForegroundColor Green
}

Write-Host ''
Write-Host '  Done. Open a new console and try: msfamilymonitor_killer --check' -ForegroundColor Cyan
Write-Host '  Log: %USERPROFILE%\wpcmon_del.log' -ForegroundColor DarkGray
Write-Host ''
