@echo off
rem Double-click wrapper for build.ps1: builds standalone dist\SerialToEthernetBridge.exe,
rem creates the Desktop shortcut, launches the GUI (leaving it open), and pauses the console.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" -CreateShortcut -Launch %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo ======================================================================
    echo BUILD SUCCEEDED
    echo Standalone Portable EXE: %~dp0dist\SerialToEthernetBridge.exe
    echo You can copy this single .exe anywhere (Desktop / USB / any Windows PC).
    echo A shortcut "Serial-to-Ethernet Bridge" was also placed on your Desktop.
    echo ======================================================================
) else (
    echo ======================================================================
    echo BUILD FAILED with exit code %RC%. See the error messages above.
    echo ======================================================================
)
echo.
pause
exit /b %RC%
