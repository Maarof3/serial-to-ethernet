@echo off
rem Wrapper so build.ps1 can be run by double-click or from cmd.exe.
rem Extra arguments are forwarded, e.g.:  build.bat -Clean -SkipTests
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo BUILD SUCCEEDED. Your app is in: %~dp0dist\SerialToEthernetBridge\SerialToEthernetBridge.exe
) else (
    echo BUILD FAILED with exit code %RC%. See the messages above.
)
rem Keep the window open when launched by double-click so the result is visible.
echo.
pause
exit /b %RC%
