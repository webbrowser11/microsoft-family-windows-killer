#Requires -Version 5.1
<#
    Removes msfamilymonitor_killer: logon task, PATH entry, installed files.

    Does NOT restore C:\Windows\System32\WpcMon.exe. Run `sfc /scannow` and
    re-enable WpcMonSvc afterwards if you want it back (see README).
#>
[CmdletBinding()]
param(
    [string]$Dest = "$env:LOCALAPPDATA\Programs\msfamilymonitor_killer"
)

$ErrorActionPreference = 'Stop'
$ExeName = 'msfamilymonitor_killer.exe'

$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host 'Elevating...' -ForegroundColor Yellow
    Start-Process powershell.exe -Verb RunAs -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"",
        '-Dest', "`"$Dest`"
    )
    return
}

Write-Host ''
Write-Host '  msfamilymonitor_killer uninstaller' -ForegroundColor Cyan
Write-Host '  ----------------------------------' -ForegroundColor DarkGray

$Installed = Join-Path $Dest $ExeName

# ---------------------------------------------------------------- task

if (Test-Path -LiteralPath $Installed) {
    & $Installed --uninstall
    Write-Host '  [1/4] Logon task removed' -ForegroundColor Green
}
else {
    schtasks /delete /tn 'msfamilymonitor_killer' /f 2>$null | Out-Null
    schtasks /delete /tn 'msfamilymonitor_killer_once' /f 2>$null | Out-Null
    Write-Host '  [1/4] Task removed by name' -ForegroundColor DarkGray
}

# ---------------------------------------------------------------- PATH

$current = [Environment]::GetEnvironmentVariable('Path', 'User')
if ($current) {
    $entries = @($current -split ';' | Where-Object { $_ -ne '' })
    $kept = @($entries | Where-Object { $_ -ne $Dest })
    if ($kept.Count -ne $entries.Count) {
        [Environment]::SetEnvironmentVariable('Path', ($kept -join ';'), 'User')
        Write-Host '  [2/4] Removed from user PATH' -ForegroundColor Green
    }
    else {
        Write-Host '  [2/4] Not on PATH' -ForegroundColor DarkGray
    }
}
else {
    Write-Host '  [2/4] No user PATH to clean' -ForegroundColor DarkGray
}

# ---------------------------------------------------------------- startup strays

$startup = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'
$commonStartup = Join-Path $env:ProgramData 'Microsoft\Windows\Start Menu\Programs\Startup'
$removed = 0
foreach ($dir in @($startup, $commonStartup)) {
    if (Test-Path -LiteralPath $dir) {
        Get-ChildItem -LiteralPath $dir -Filter '*msfamilymonitor*' -ErrorAction SilentlyContinue |
            ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force; $removed++ }
    }
}
if ($removed) { Write-Host "  [3/4] Removed $removed startup-folder entr(y/ies)" -ForegroundColor Green }
else { Write-Host '  [3/4] No startup-folder entries' -ForegroundColor DarkGray }

# ---------------------------------------------------------------- files

if (Test-Path -LiteralPath $Dest) {
    Get-Process -Name 'msfamilymonitor_killer' -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 300
    Remove-Item -LiteralPath $Dest -Recurse -Force
    Write-Host '  [4/4] Files removed' -ForegroundColor Green
}
else {
    Write-Host '  [4/4] Nothing to remove' -ForegroundColor DarkGray
}

Write-Host ''
Write-Host '  To restore WpcMon.exe: sc config WpcMonSvc start= demand ; sfc /scannow' -ForegroundColor Cyan
Write-Host ''
