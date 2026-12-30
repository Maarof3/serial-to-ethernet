@echo off
rem Wrapper so build.ps1 can be run by double-click or from cmd.exe.
rem Extra arguments are forwarded, e.g.:  build.bat -Clean -SkipTests
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
exit /b %ERRORLEVEL%
