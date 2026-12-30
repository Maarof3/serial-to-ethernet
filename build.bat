@echo off
rem Double-click wrapper for build.ps1: builds the exe, creates the Desktop shortcut,
rem launches the GUI (leaving it open), and keeps this console open until a key is pressed.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" -CreateShortcut -Launch %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo ======================================================================
    echo BUILD SUCCEEDED
    echo Executable: %~dp0dist\SerialToEthernetBridge\SerialToEthernetBridge.exe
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
