# SPIDY Voice — PowerShell Manual Desktop Companion Launcher
# Starts SPIDY on-demand; cleanly shuts down upon exit.

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

$venvPython = Join-Path $scriptDir ".venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    & $venvPython -m desktop_companion.main @args
} else {
    python -m desktop_companion.main @args
}
