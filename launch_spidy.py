"""
SPIDY Voice — Manual Launch Entry Point
======================================
Authoritative manual launcher for SPIDY Desktop Companion.
Explicitly starts SPIDY companion and managed backend on-demand.
When the companion is closed, all processes and microphone capture are cleanly stopped.
"""

import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_PYTHON = os.path.join(BASE_DIR, ".venv", "Scripts", "python.exe")
VENV_PYTHONW = os.path.join(BASE_DIR, ".venv", "Scripts", "pythonw.exe")

def main():
    # Prefer virtualenv python
    python_exe = VENV_PYTHON if os.path.exists(VENV_PYTHON) else sys.executable
    cmd = [python_exe, "-m", "desktop_companion.main"] + sys.argv[1:]

    print("[spidy:launch] Starting SPIDY Desktop Companion...", flush=True)
    try:
        proc = subprocess.run(cmd, cwd=BASE_DIR)
        sys.exit(proc.returncode)
    except KeyboardInterrupt:
        print("\n[spidy:launch] Launcher interrupted by user.", flush=True)
        sys.exit(0)

if __name__ == "__main__":
    main()
