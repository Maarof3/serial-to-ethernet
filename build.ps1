<#
.SYNOPSIS
  Builds dist\SerialToEthernetBridge\SerialToEthernetBridge.exe (windowed, onedir).
.PARAMETER Clean
  Recreate the virtual environment from scratch.
.PARAMETER SkipTests
  Do not run the pytest suite before building.
#>
param(
    [switch]$Clean,
    [switch]$SkipTests,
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

Write-Host "==> Building with PyInstaller" -ForegroundColor Cyan
foreach ($d in "build", "dist") { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
& $py -m PyInstaller --noconfirm --clean `
    --windowed --onedir --name SerialToEthernetBridge `
    --paths src `
    --hidden-import serial.tools.list_ports_windows `
    run_app.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$exe = Join-Path $PSScriptRoot "dist\SerialToEthernetBridge\SerialToEthernetBridge.exe"
if (-not (Test-Path $exe)) { throw "Build output not found: $exe" }

Write-Host "==> Smoke test: launching the exe for 5 seconds to verify it starts" -ForegroundColor Cyan
Write-Host "    (the app window will open and then be closed automatically - this is expected)" -ForegroundColor DarkGray
$p = Start-Process -FilePath $exe -PassThru
Start-Sleep -Seconds 5
if ($p.HasExited) { throw "Executable exited prematurely with code $($p.ExitCode)" }
Stop-Process -Id $p.Id -Force
Write-Host "    Smoke test passed - test instance closed." -ForegroundColor DarkGray
Write-Host ""
Write-Host "Build OK: $exe" -ForegroundColor Green
Write-Host "Run .\scripts\create_desktop_shortcut.ps1 to add a Desktop shortcut,"
Write-Host "or double-click the exe above to start the app."
