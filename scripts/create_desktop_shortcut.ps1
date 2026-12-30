<#
.SYNOPSIS
  Creates a Desktop shortcut to SerialToEthernetBridge.exe.
.PARAMETER ExePath
  Path to the exe. Defaults to ..\dist\SerialToEthernetBridge.exe (single-file portable),
  falling back to ..\dist\SerialToEthernetBridge\SerialToEthernetBridge.exe (--onedir).
#>
param([string]$ExePath)
$ErrorActionPreference = "Stop"

if (-not $ExePath) {
    $candidates = @(
        (Join-Path $PSScriptRoot "..\dist\SerialToEthernetBridge.exe"),
        (Join-Path $PSScriptRoot "..\dist\SerialToEthernetBridge\SerialToEthernetBridge.exe"),
        (Join-Path $PSScriptRoot "SerialToEthernetBridge.exe")
    )
    $ExePath = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $ExePath -or -not (Test-Path $ExePath)) {
    throw "SerialToEthernetBridge.exe not found. Run build.ps1 first or pass -ExePath."
}
$ExePath = (Resolve-Path $ExePath).Path

$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "Serial-to-Ethernet Bridge.lnk"
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnk)
$sc.TargetPath = $ExePath
$sc.WorkingDirectory = Split-Path $ExePath -Parent
$sc.IconLocation = "$ExePath,0"
$sc.Description = "Serial-to-Ethernet (TCP/UDP) Bridge"
$sc.WindowStyle = 1
$sc.Save()
Write-Host "Shortcut created: $lnk -> $ExePath" -ForegroundColor Green
