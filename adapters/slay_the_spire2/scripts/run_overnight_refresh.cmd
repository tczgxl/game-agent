@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "SCRIPT_PATH=%SCRIPT_DIR%run_overnight_refresh.ps1"
set "REPO_ROOT=%SCRIPT_DIR%..\..\.."
for %%I in ("%REPO_ROOT%") do set "REPO_ROOT=%%~fI"
set "LOG_PATH=%REPO_ROOT%\adapters\slay_the_spire2\runtime\run_summary\overnight_refresh\scheduled_refresh.log"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_PATH%" -RepoRoot "%REPO_ROOT%" -LogPath "%LOG_PATH%"
exit /b %ERRORLEVEL%
