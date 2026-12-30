<#
.SYNOPSIS
  Builds standalone portable dist\SerialToEthernetBridge.exe (--onefile --windowed --icon).
.PARAMETER Clean
  Recreate the virtual environment from scratch.
.PARAMETER SkipTests
  Do not run the pytest suite before building.
.PARAMETER OneDir
  Build a folder distribution (dist\SerialToEthernetBridge\SerialToEthernetBridge.exe) instead of a single-file exe.
.PARAMETER SmokeTest
  Launch the built exe briefly to verify startup, then close it (for CI).
.PARAMETER Launch
  Launch the built exe after building and leave it running for interactive use.
.PARAMETER CreateShortcut
  Create or update the Desktop shortcut after building.
#>
param(
    [switch]$Clean,
    [switch]$SkipTests,
    [switch]$OneDir,
    [switch]$SmokeTest,
    [switch]$Launch,
    [switch]$CreateShortcut,
    [string]$Python = "py"
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$venv = Join-Path $PSScriptRoot ".venv"
if ($Clean -and (Test-Path $venv)) { Remove-Item -Recurse -Force $venv }

if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    Write-Host "==> Creating virtual environment" -ForegroundColor Cyan
    if (Get-Command $Python -ErrorAction SilentlyContinue) {
        if ($Python -eq "py") { & py -3 -m venv $venv } else { & $Python -m venv $venv }
    } else {
        & python -m venv $venv
    }
    if ($LASTEXITCODE -ne 0) { throw "Failed to create venv (is Python 3.11+ installed?)" }
}
$py = Join-Path $venv "Scripts\python.exe"

Write-Host "==> Installing dependencies" -ForegroundColor Cyan
& $py -m pip install --upgrade pip --quiet
& $py -m pip install -r requirements-dev.txt --quiet
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if (-not $SkipTests) {
    Write-Host "==> Running tests" -ForegroundColor Cyan
    $env:QT_QPA_PLATFORM = "offscreen"
    & $py -m pytest -q
    Remove-Item Env:\QT_QPA_PLATFORM
    if ($LASTEXITCODE -ne 0) { throw "Tests failed - aborting build" }
}

$icon = Join-Path $PSScriptRoot "assets\icon.ico"
if (-not (Test-Path $icon)) {
    Write-Host "==> Generating assets\icon.ico" -ForegroundColor Cyan
    $env:QT_QPA_PLATFORM = "offscreen"
    & $py -c "import sys; from pathlib import Path; sys.path.insert(0, 'src'); from PySide6.QtGui import QGuiApplication; a = QGuiApplication([]); from serial_bridge.icon import write_ico; write_ico(Path('assets/icon.ico'))"
    Remove-Item Env:\QT_QPA_PLATFORM
}

$modeFlag = if ($OneDir) { "--onedir" } else { "--onefile" }
Write-Host "==> Building portable executable with PyInstaller ($modeFlag)" -ForegroundColor Cyan
Get-Process -Name "SerialToEthernetBridge" -ErrorAction SilentlyContinue | Stop-Process -Force
foreach ($d in "build", "dist") { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }

$verFile = Join-Path $PSScriptRoot "assets\version_info.txt"
$verArgs = if (Test-Path $verFile) { @("--version-file", $verFile) } else { @() }

& $py -m PyInstaller --noconfirm --clean `
    --windowed $modeFlag --name SerialToEthernetBridge `
    --icon $icon @verArgs `
    --paths src `
    --hidden-import serial.tools.list_ports_windows `
    run_app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$exe = if ($OneDir) {
    Join-Path $PSScriptRoot "dist\SerialToEthernetBridge\SerialToEthernetBridge.exe"
} else {
    Join-Path $PSScriptRoot "dist\SerialToEthernetBridge.exe"
}
if (-not (Test-Path $exe)) { throw "Build output not found: $exe" }

Write-Host ""
Write-Host "Build OK (standalone portable exe): $exe" -ForegroundColor Green

if ($CreateShortcut) {
    & (Join-Path $PSScriptRoot "scripts\create_desktop_shortcut.ps1") -ExePath $exe
} else {
    Write-Host "You can copy SerialToEthernetBridge.exe directly to your Desktop or USB drive,"
    Write-Host "or run .\scripts\create_desktop_shortcut.ps1 to create a Desktop shortcut."
}

if ($SmokeTest) {
    Write-Host "==> Smoke test: launching the portable exe for 8 seconds, then closing it" -ForegroundColor Cyan
    $p = Start-Process -FilePath $exe -PassThru
    Start-Sleep -Seconds 8
    if ($p.HasExited) { throw "Executable exited prematurely with code $($p.ExitCode)" }
    Stop-Process -Id $p.Id -Force
    Write-Host "Smoke test passed." -ForegroundColor Green
} elseif ($Launch) {
    Write-Host "==> Launching Serial-to-Ethernet Bridge..." -ForegroundColor Cyan
    $p = Start-Process -FilePath $exe -PassThru
    Start-Sleep -Seconds 4
    if ($p.HasExited) { throw "Executable exited prematurely with code $($p.ExitCode)" }
}
