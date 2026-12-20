$ErrorActionPreference = "Stop"
if (Test-Path ".venv\Scripts\python.exe") {
    $env:PYTHONPATH = "$PWD\src"
    & ".venv\Scripts\python.exe" -m spidy.app @args
} else {
    $env:PYTHONPATH = "$PWD\src"
    python -m spidy.app @args
}
