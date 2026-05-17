@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_lingxi.ps1"
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo Launch failed. Please check PowerShell, Python, and project dependencies.
    pause
)
exit /b %EXIT_CODE%
