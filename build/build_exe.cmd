@echo off
setlocal
chcp 65001 >nul
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_exe.ps1" %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%VC_NO_PAUSE%"=="1" pause
exit /b %EXIT_CODE%
