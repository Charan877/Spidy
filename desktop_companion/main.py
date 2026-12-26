"""
SPIDY Voice — Desktop Agent Companion Main Entry Point
======================================================
Authoritative single-instance desktop companion lifecycle manager:
1. Single-Instance Named Mutex: Detects running companion and brings existing window to front.
2. Backend Lifecycle Orchestration: If backend is not already running, spawns it as a managed
   subprocess and verifies readiness before connecting.
3. Clean Teardown: On window close, tray quit, or signal exit, issues graceful /shutdown to
   backend, terminates child processes, stops microphone capture, releases port 8340 and mutex.
"""

import argparse
import ctypes
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

# Ensure SPIDY_VOICE root is in sys.path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from desktop_companion.companion_window import DesktopCompanionWindow
from desktop_companion.ws_client import CompanionWebSocketClient

# Prevent garbage collection of mutex handle
_instance_mutex = None
_shutdown_completed = False


def acquire_single_instance_mutex(mutex_name: str = "Local\\SPIDY_Voice_Companion_Mutex"):
    """Acquire a Windows named mutex to prevent multiple companion instances."""
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        mutex = kernel32.CreateMutexW(None, False, mutex_name)
        last_error = kernel32.GetLastError()
        ERROR_ALREADY_EXISTS = 183
        if last_error == ERROR_ALREADY_EXISTS:
            if mutex:
                kernel32.CloseHandle(mutex)
            return None
        return mutex
    except Exception:
        return True


def bring_existing_companion_to_front():
    """Restore and bring existing SPIDY companion window to the front."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, "SPIDY Desktop Companion")
        if hwnd:
            SW_RESTORE = 9
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            print("[spidy:companion] Brought existing SPIDY companion window to front.", flush=True)
    except Exception as exc:
        print(f"[spidy:companion] Notice bringing existing window to front: {exc}", flush=True)


def load_configured_port() -> int:
    config_path = os.path.join(BASE_DIR, "config.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
                return int(cfg.get("port", 8340))
        except Exception:
            pass
    return 8340


def get_backend_info(host: str, port: int) -> Optional[dict]:
    """Retrieve structured status from SPIDY backend /health endpoint."""
    check_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
    url = f"http://{check_host}:{port}/health"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SPIDY-Companion"})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                if data.get("app") == "spidy_voice":
                    return data
    except Exception:
        pass
    return None


def is_backend_healthy(host: str, port: int) -> bool:
    """Check if SPIDY backend server is active and responding to /health."""
    info = get_backend_info(host, port)
    return info is not None and info.get("status") == "ok"


_adopted_backend: bool = False


def is_backend_adopted() -> bool:
    """Return whether the current companion session adopted an existing orphaned backend."""
    global _adopted_backend
    return _adopted_backend


def ensure_backend_running(host: str, port: int, app: Optional[QApplication] = None) -> Optional[subprocess.Popen]:
    """Ensure backend server is running; if not, spawn it as a managed child subprocess.

    Returns:
        Optional[subprocess.Popen]: Process object if spawned by this companion, else None.
    """
    global _adopted_backend
    _adopted_backend = False

    info = get_backend_info(host, port)
    if (info and info.get("status") == "ok") or is_backend_healthy(host, port):
        sessions = info.get("companion_sessions", 0) if info else 0
        pid = info.get("pid", "unknown") if info else "unknown"
        if sessions == 0:
            print(f"[spidy:companion] Connected to existing healthy SPIDY backend on port {port} (PID: {pid}, 0 sessions). Adopting backend for session.", flush=True)
            _adopted_backend = True
            return None
        else:
            print(f"[spidy:companion] Backend server is already running and active on port {port} (PID: {pid}, {sessions} sessions).", flush=True)
            _adopted_backend = False
            return None

    # Discover python executable (prefer virtualenv)
    venv_py = os.path.join(BASE_DIR, ".venv", "Scripts", "python.exe")
    python_exe = venv_py if os.path.exists(venv_py) else sys.executable
    server_script = os.path.join(BASE_DIR, "server.py")

    print(f"[spidy:companion] Launching SPIDY backend server (bind: {host}, port: {port})...", flush=True)
    creationflags = 0
    startupinfo = None
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW
        if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
            creationflags |= subprocess.CREATE_NEW_PROCESS_GROUP
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0  # SW_HIDE

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    logs_dir = os.path.join(BASE_DIR, "logs")
    os.makedirs(logs_dir, exist_ok=True)
    backend_log_path = os.path.join(logs_dir, "spidy_backend.log")
    try:
        backend_log_file = open(backend_log_path, "a", encoding="utf-8")
    except Exception:
        backend_log_file = None

    proc = subprocess.Popen(
        [python_exe, server_script, "--host", host, "--port", str(port)],
        cwd=BASE_DIR,
        env=env,
        stdout=backend_log_file or subprocess.DEVNULL,
        stderr=backend_log_file or subprocess.DEVNULL,
        creationflags=creationflags,
        startupinfo=startupinfo,
    )

    # Progressive health polling up to 35 seconds (allows heavy neural model imports on Windows)
    try:
        start_t = time.time()
        while time.time() - start_t < 35.0:
            if app:
                app.processEvents()
            if is_backend_healthy(host, port):
                print(f"[spidy:companion] SPIDY backend is ready ({round(time.time() - start_t, 2)}s).", flush=True)
                return proc
            if proc.poll() is not None:
                print(f"[spidy:companion] SPIDY backend exited prematurely (exit code {proc.returncode}). See {backend_log_path}", flush=True)
                return None
            # Non-blocking slice sleep allowing Qt event loop to breathe and render smoothly
            for _ in range(7):
                if app:
                    app.processEvents()
                time.sleep(0.05)
    except KeyboardInterrupt:
        print("[spidy:companion] Startup interrupted by user during backend launch.", flush=True)
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                proc.kill()
        raise

    print("[spidy:companion] Backend health wait reached threshold, proceeding with connection attempts...", flush=True)
    return proc


def shutdown_spidy(
    backend_proc: Optional[subprocess.Popen],
    host: str,
    port: int,
    ws_client: Optional[CompanionWebSocketClient] = None,
    reason: str = "user_exit",
    adopted_backend: bool = False,
):
    """Gracefully shutdown companion session, backend server, and all owned resources."""
    global _shutdown_completed, _instance_mutex
    if _shutdown_completed:
        return
    _shutdown_completed = True

    print(f"[spidy:companion] Initiating clean SPIDY shutdown (reason: {reason})...", flush=True)

    # 1. Gracefully disconnect WebSocket client
    if ws_client:
        try:
            ws_client.disconnect_from_server()
        except Exception:
            pass

    # 2. Tell backend server to shut down if this companion spawned it OR adopted it
    # AND no other companion sessions are currently active.
    should_shutdown_backend = False
    if backend_proc is not None:
        should_shutdown_backend = True
    elif adopted_backend:
        info = get_backend_info(host, port)
        # If no other companion session is running, shut down the adopted backend so it doesn't leak
        if info is None or info.get("companion_sessions", 0) <= 1:
            should_shutdown_backend = True
            print(f"[spidy:companion] Shutting down adopted backend on port {port} to release microphone and resources.", flush=True)
        else:
            print(f"[spidy:companion] Preserving shared backend on port {port} ({info.get('companion_sessions')} sessions remaining).", flush=True)

    if should_shutdown_backend:
        check_host = "127.0.0.1" if host in ("0.0.0.0", "") else host
        try:
            req = urllib.request.Request(
                f"http://{check_host}:{port}/shutdown",
                data=b"{}",
                headers={"Content-Type": "application/json", "User-Agent": "SPIDY-Companion"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                pass
        except Exception:
            pass

        # 3. If we launched the backend subprocess, wait and terminate if needed
        if backend_proc is not None and backend_proc.poll() is None:
            try:
                backend_proc.wait(timeout=2.0)
            except Exception:
                try:
                    backend_proc.terminate()
                    backend_proc.wait(timeout=1.0)
                except Exception:
                    backend_proc.kill()
    else:
        print(f"[spidy:companion] Preserving independently running backend server on port {port}.", flush=True)

    # 4. Release named mutex
    if _instance_mutex and sys.platform == "win32":
        try:
            ctypes.windll.kernel32.CloseHandle(_instance_mutex)
            _instance_mutex = None
        except Exception:
            pass

    print("[spidy:companion] SPIDY shutdown complete. Port, microphone, and processes released.", flush=True)


def main():
    global _instance_mutex
    _instance_mutex = acquire_single_instance_mutex()
    if _instance_mutex is None:
        print("[spidy:companion] Another instance of SPIDY Desktop Companion is already running. Bringing it to front.", flush=True)
        bring_existing_companion_to_front()
        sys.exit(0)

    parser = argparse.ArgumentParser(description="SPIDY Voice Desktop Agent Companion")
    parser.add_argument("--host", default="127.0.0.1", help="SPIDY WebSocket connection host (default: 127.0.0.1)")
    parser.add_argument("--server-host", default="0.0.0.0", help="SPIDY server bind host (default: 0.0.0.0 — all interfaces)")
    parser.add_argument("--port", type=int, default=None, help="SPIDY server port (default from config or 8340)")
    args = parser.parse_args()

    port = args.port or load_configured_port()
    server_host = args.server_host

    # Enable High DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("SPIDY Voice Companion")
    app.setOrganizationName("SPIDY")
    # Companion is tray-resident: do not exit when companion window is hidden or minimized
    app.setQuitOnLastWindowClosed(False)

    # Resilient WebSocket client
    ws_client = CompanionWebSocketClient(host=args.host, port=port)

    # Window surface - created and presented
    window = DesktopCompanionWindow(ws_client=ws_client)
    window.show()
    window._bring_to_front()
    app.processEvents()

    # Launch or ensure backend is running for this explicit session while keeping UI animated & responsive
    backend_proc = ensure_backend_running(server_host, port, app=app)

    # Wire up clean shutdown with explicit reason logging
    do_shutdown = lambda reason="app_exit": shutdown_spidy(
        backend_proc, args.host, port, ws_client, reason=reason, adopted_backend=_adopted_backend
    )
    window.on_shutdown_requested = lambda: do_shutdown("window_or_tray_close")
    app.aboutToQuit.connect(lambda: do_shutdown("about_to_quit"))

    # Connect to backend; authoritative startup_intro event triggers cinematic intro after client_hello
    ws_client.connect_to_server()

    # Fallback only if backend is unreachable after 4.0s so standalone UI still settles
    QTimer.singleShot(
        4000,
        lambda: window.start_cinematic_intro() if not getattr(window, "_intro_has_played_flag", False) else None,
    )

    # Handle OS termination signals cleanly with accurate reason logging
    def _handle_signal(signum, _frame):
        sig_map = {
            signal.SIGINT: "sigint",
            signal.SIGTERM: "sigterm",
        }
        if hasattr(signal, "SIGBREAK"):
            sig_map[signal.SIGBREAK] = "sigbreak"
        sig_name = sig_map.get(signum, f"sig_{signum}")
        print(f"[spidy:companion] Caught {sig_name.upper()}, exiting...", flush=True)
        do_shutdown(reason=sig_name)
        app.quit()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        try:
            signal.signal(signal.SIGTERM, _handle_signal)
        except Exception:
            pass
    if sys.platform == "win32" and hasattr(signal, "SIGBREAK"):
        try:
            signal.signal(signal.SIGBREAK, _handle_signal)
        except Exception:
            pass

    sig_timer = QTimer()
    sig_timer.setInterval(200)
    sig_timer.timeout.connect(lambda: None)  # Allows Python interpreter to process OS signals
    sig_timer.start()

    exit_code = app.exec()
    do_shutdown("event_loop_exit")
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
