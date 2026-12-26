@echo off
REM SPIDY Voice — One-Click Manual Desktop Companion Launcher
REM Starts SPIDY on-demand; cleanly shuts down upon exit.

cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m desktop_companion.main %*
) else (
    python -m desktop_companion.main %*
)
