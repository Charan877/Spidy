"""
SPIDY Voice — Silent Windows Auto-Startup Launcher
=================================================
Automates the silent boot of SPIDY Voice backend server and the desktop companion
upon Windows user login (via Windows Task Scheduler or direct execution).

Features:
- Single-Instance Protection (named Windows mutex)
- Console-free execution (using pythonw.exe with CREATE_NO_WINDOW)
- Backend readiness health polling before launching desktop companion
- Diagnostic file logging to logs/startup.log
"""

import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOGS_DIR = os.path.join(BASE_DIR, "logs")
STARTUP_LOG = os.path.join(LOGS_DIR, "startup.log")

_launcher_mutex = None


def log(msg: str):
    """Log to startup.log and stdout."""
    os.makedirs(LOGS_DIR, exist_ok=True)
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] [SPIDY_STARTUP] {msg}\n"
    try:
        with open(STARTUP_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass
    print(line, end="", flush=True)


def acquire_launcher_mutex(name: str = "Local\\SPIDY_Voice_StartupLauncher_Mutex") -> bool:
    """Ensure only one instance of startup launcher runs at a time."""
    global _launcher_mutex
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        _launcher_mutex = kernel32.CreateMutexW(None, False, name)
        last_error = kernel32.GetLastError()
        ERROR_ALREADY_EXISTS = 183
        if last_error == ERROR_ALREADY_EXISTS:
            if _launcher_mutex:
                kernel32.CloseHandle(_launcher_mutex)
                _launcher_mutex = None
            return False
        return True
    except Exception as e:
        log(f"Mutex check warning: {e}")
        return True


def get_configured_port() -> int:
    config_file = os.path.join(BASE_DIR, "config.json")
    if os.path.exists(config_file):
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                return int(cfg.get("port", 8340))
        except Exception:
            pass
    return 8340


def get_pythonw_executable() -> str:
    """Return pythonw.exe path for silent console-free execution."""
    venv_pythonw = os.path.join(BASE_DIR, ".venv", "Scripts", "pythonw.exe")
    if os.path.exists(venv_pythonw):
        return venv_pythonw
    venv_python = os.path.join(BASE_DIR, ".venv", "Scripts", "python.exe")
    if os.path.exists(venv_python):
        return venv_python
    # System fallback
    exe_dir = os.path.dirname(sys.executable)
    pyw = os.path.join(exe_dir, "pythonw.exe")
    if os.path.exists(pyw):
        return pyw
    return sys.executable


def is_backend_healthy(port: int) -> bool:
    """Check if SPIDY backend is responding."""
    url = f"http://127.0.0.1:{port}/health"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SPIDY-StartupLauncher"})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def launch_backend(python_exe: str, port: int) -> bool:
    """Launch backend server.py silently in background."""
    if is_backend_healthy(port):
        log(f"SPIDY backend is already running and healthy on port {port}.")
        return True

    log(f"Launching SPIDY backend server on port {port}...")
    server_script = os.path.join(BASE_DIR, "server.py")

    creationflags = 0
    if sys.platform == "win32":
        # DETACHED_PROCESS (0x00000008) | CREATE_NO_WINDOW (0x08000000)
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    subprocess.Popen(
        [python_exe, server_script, "--host", "127.0.0.1", "--port", str(port)],
        cwd=BASE_DIR,
        creationflags=creationflags,
        close_fds=True,
        env=env,
    )

    # Wait for backend to become healthy
    log("Waiting for SPIDY backend to initialize audio capture and HTTP service...")
    max_wait_seconds = 20
    start_time = time.time()
    while time.time() - start_time < max_wait_seconds:
        if is_backend_healthy(port):
            log(f"SPIDY backend is online and ready (took {round(time.time() - start_time, 2)}s).")
            return True
        time.sleep(0.5)

    log("WARNING: SPIDY backend did not respond within timeout, proceeding anyway.")
    return False


def launch_companion(python_exe: str, port: int):
    """Launch desktop companion window silently."""
    log("Launching SPIDY Desktop Companion...")
    companion_script = os.path.join(BASE_DIR, "desktop_companion", "main.py")

    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    subprocess.Popen(
        [python_exe, companion_script, "--port", str(port)],
        cwd=BASE_DIR,
        creationflags=creationflags,
        close_fds=True,
        env=env,
    )
    log("SPIDY Desktop Companion process started.")


def main():
    log("=== SPIDY Voice Windows Startup Initiated ===")

    if not acquire_launcher_mutex():
        log("Another instance of SPIDY Startup Launcher is currently executing. Exiting.")
        sys.exit(0)

    port = get_configured_port()
    python_exe = get_pythonw_executable()
    log(f"Using executable: {python_exe}, target port: {port}")

    # 1. Start / Verify Backend
    launch_backend(python_exe, port)

    # 2. Start Desktop Companion
    launch_companion(python_exe, port)

    log("=== SPIDY Voice Startup Sequence Completed Successfully ===")


if __name__ == "__main__":
    main()
