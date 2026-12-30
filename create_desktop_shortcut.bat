@echo off
rem Double-click to create a Desktop shortcut to the built SerialToEthernetBridge.exe
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\create_desktop_shortcut.ps1" %*
echo.
pause
