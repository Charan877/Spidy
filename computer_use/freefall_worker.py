"""SPIDY Stage C — Internal Managed Computer-Control Worker Supervisor.

Launches and supervises the native Windows computer-control worker as a hidden
child process over an authenticated loopback WebSocket bridge, with Windows Job
Object process-tree cleanup and bounded restart/backoff behaviour.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any, Dict, List, Optional

from computer_use.freefall_adapter import ALLOWED_MODES, FreefallProtocolBridge

logger = logging.getLogger("spidy.computer_control")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_EXE_CANDIDATES = (
    Path(r"C:\ft\debug\freefall-windows.exe"),
    _PROJECT_ROOT / "integrations" / "freefall" / "clients" / "target" / "release" / "freefall-windows.exe",
    _PROJECT_ROOT / "integrations" / "freefall" / "clients" / "target" / "debug" / "freefall-windows.exe",
)

_USER_STATUS_MESSAGES = {
    "ready": "Computer control is ready.",
    "starting": "Starting computer control...",
    "reconnecting": "Reconnecting...",
    "unavailable": "Computer control is temporarily unavailable.",
    "offline": "Computer control is offline.",
}

# Windows Job Object constants
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _WindowsJobObject:
    """Assigns the child process to a Windows Job Object with KILL_ON_JOB_CLOSE."""

    def __init__(self) -> None:
        self._handle: Optional[int] = None
        if sys.platform != "win32":
            return
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            handle = k32.CreateJobObjectW(None, None)
            if not handle:
                return
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = k32.SetInformationJobObject(
                handle,
                _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok:
                k32.CloseHandle(handle)
                return
            self._handle = int(handle)
        except Exception:
            self._handle = None

    def assign(self, pid: int) -> bool:
        if sys.platform != "win32" or not self._handle or pid <= 0:
            return False
        try:
            k32 = ctypes.windll.kernel32
            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            proc_handle = k32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
            if not proc_handle:
                return False
            try:
                return bool(k32.AssignProcessToJobObject(wintypes.HANDLE(self._handle), proc_handle))
            finally:
                k32.CloseHandle(proc_handle)
        except Exception:
            return False

    def close(self) -> None:
        if sys.platform == "win32" and self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(self._handle))
            except Exception:
                pass
            self._handle = None


def resolve_worker_executable(explicit: Optional[Path] = None) -> Optional[Path]:
    """Locate the compiled Windows computer-control worker executable."""
    if explicit is not None:
        return explicit if explicit.exists() else None
    env_bin = os.environ.get("SPIDY_COMPUTER_CONTROL_BIN", "").strip()
    if env_bin:
        p = Path(env_bin)
        return p if p.exists() else None
    for candidate in _DEFAULT_EXE_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


class FreefallWorkerManager:
    """Supervises SPIDY's internal native computer-control worker."""

    def __init__(
        self,
        executable: Optional[Path] = None,
        mode: str = "background",
        extra_args: Optional[List[str]] = None,
        base_args: Optional[List[str]] = None,
        connect_timeout_sec: float = 5.0,
        max_restarts: int = 3,
        backoff_base_sec: float = 0.5,
        backoff_max_sec: float = 5.0,
    ):
        if mode == "drive" or mode not in ALLOWED_MODES:
            raise ValueError(f"Unsupported or disallowed worker mode '{mode}'. Drive mode is disabled.")
        self._explicit_executable = executable
        self.mode = mode
        self.extra_args = ["--worker"] if extra_args is None else list(extra_args)
        self.base_args = [] if base_args is None else list(base_args)
        self.connect_timeout_sec = float(connect_timeout_sec)
        self.max_restarts = int(max_restarts)
        self.backoff_base_sec = float(backoff_base_sec)
        self.backoff_max_sec = float(backoff_max_sec)

        self.bridge: Optional[FreefallProtocolBridge] = None
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._job: Optional[_WindowsJobObject] = None
        self._supervisor_task: Optional[asyncio.Task] = None
        self._drain_tasks: List[asyncio.Task] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lifecycle_lock: Optional[asyncio.Lock] = None
        self._stopping: bool = False
        self._state: str = "offline"
        self._last_error: Optional[str] = None
        self._restart_count: int = 0
        self._last_spawn_args: Optional[List[str]] = None
        self._started_at: Optional[float] = None

    @property
    def state(self) -> str:
        return self._state

    @property
    def is_ready(self) -> bool:
        return (
            self._state == "ready"
            and self.bridge is not None
            and self.bridge.is_connected
            and self._proc is not None
            and self._proc.returncode is None
        )

    @property
    def restart_count(self) -> int:
        return self._restart_count

    @property
    def last_spawn_args(self) -> Optional[List[str]]:
        return list(self._last_spawn_args) if self._last_spawn_args is not None else None

    @property
    def user_status_message(self) -> str:
        return _USER_STATUS_MESSAGES.get(self._state, _USER_STATUS_MESSAGES["unavailable"])

    def health(self) -> Dict[str, Any]:
        bridge_health = self.bridge.health() if self.bridge else {}
        active_task_info = None
        try:
            from task_orchestrator import task_orchestrator
            for t in reversed(list(task_orchestrator._tasks.values())):
                if not t.status.is_terminal():
                    active_task_info = {
                        "task_id": t.task_id,
                        "status": t.status.value if hasattr(t.status, "value") else str(t.status),
                        "progress": round(float(t.progress), 3),
                    }
                    break
        except Exception:
            active_task_info = None

        return {
            "state": self._state,
            "ready": self.is_ready,
            "running": bool(bridge_health.get("running", False)),
            "connected": bool(bridge_health.get("connected", False)),
            "capture_available": self.is_ready and bool(bridge_health.get("capture_available", False)),
            "uia_available": self.is_ready and bool(bridge_health.get("uia_available", False)),
            "last_capture_at": bridge_health.get("last_capture_at"),
            "pending_requests": int(bridge_health.get("pending_commands", 0)) + int(bridge_health.get("pending_captures", 0)),
            "takeover_active": bool(bridge_health.get("takeover_active", False)),
            "mode": self.mode,
            "restart_count": self._restart_count,
            "failure_reason": self._last_error if self._state == "unavailable" else None,
            "active_task": active_task_info,
            "pid": self._proc.pid if self._proc and self._proc.returncode is None else None,
            "user_message": self.user_status_message,
        }

    def diagnostics(self) -> Dict[str, Any]:
        exe = resolve_worker_executable(self._explicit_executable)
        return {
            **self.health(),
            "executable_found": exe is not None,
            "last_error": self._last_error,
            "uptime_sec": round(time.time() - self._started_at, 2) if self._started_at else 0.0,
        }

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lifecycle_lock is None or self._loop is not loop:
            self._loop = loop
            self._lifecycle_lock = asyncio.Lock()
        return self._lifecycle_lock

    async def start(self) -> bool:
        """Start the authenticated bridge and hidden worker process (serialized via lock)."""
        async with self._get_lock():
            if self.is_ready:
                return True
            self._stopping = False
            self._restart_count = 0
            ok = await self._launch_once()
            if ok and (self._supervisor_task is None or self._supervisor_task.done()):
                self._supervisor_task = asyncio.create_task(self._supervise_loop(), name="spidy-computer-worker-supervisor")
            return ok

    async def _launch_once(self) -> bool:
        exe = resolve_worker_executable(self._explicit_executable)
        if exe is None:
            self._state = "unavailable"
            self._last_error = "Computer-control worker binary not found."
            logger.warning("Computer control worker unavailable: executable missing.")
            return False

        self._state = "reconnecting" if self._restart_count > 0 else "starting"
        await self._cleanup_runtime(preserve_state=True)

        bridge = FreefallProtocolBridge(host="127.0.0.1", port=0, require_token=True)
        await bridge.start()
        self.bridge = bridge

        cmd = [str(exe), *self.base_args, *self.extra_args, "--brain", str(bridge.ws_url), "--mode", self.mode]
        self._last_spawn_args = list(cmd)

        env = dict(os.environ)
        if bridge.session_token:
            env["SPIDY_FREEFALL_TOKEN"] = bridge.session_token

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            self._job = _WindowsJobObject()
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creationflags,
            )
            if self._job and self._proc.pid:
                self._job.assign(self._proc.pid)
        except Exception as exc:
            self._last_error = f"Worker spawn failed: {exc}"
            self._state = "unavailable"
            await self._cleanup_runtime(preserve_state=True)
            return False

        self._drain_tasks = [
            asyncio.create_task(self._drain_stream(self._proc.stdout)),
            asyncio.create_task(self._drain_stream(self._proc.stderr)),
        ]

        deadline = time.monotonic() + self.connect_timeout_sec
        while time.monotonic() < deadline:
            if bridge.is_connected:
                self._state = "ready"
                self._last_error = None
                self._started_at = time.time()
                logger.info("Computer control is ready.")
                return True
            if self._proc.returncode is not None:
                self._last_error = f"Worker exited early with code {self._proc.returncode}."
                self._state = "unavailable"
                await self._cleanup_runtime(preserve_state=True)
                return False
            await asyncio.sleep(0.05)

        self._last_error = f"Worker handshake timed out after {self.connect_timeout_sec}s."
        self._state = "unavailable"
        await self._cleanup_runtime(preserve_state=True)
        return False

    async def _drain_stream(self, stream: Optional[asyncio.StreamReader]) -> None:
        if stream is None:
            return
        try:
            while not stream.at_eof():
                line = await stream.readline()
                if not line:
                    break
        except Exception:
            pass

    async def _supervise_loop(self) -> None:
        while not self._stopping:
            await asyncio.sleep(0.1)
            if self._stopping:
                break
            proc_dead = self._proc is None or self._proc.returncode is not None
            conn_lost = self.bridge is None or not self.bridge.is_connected
            if not (proc_dead or conn_lost):
                continue

            if self._restart_count >= self.max_restarts:
                self._state = "unavailable"
                self._last_error = f"Worker exceeded max restarts ({self.max_restarts})."
                logger.warning("Computer control is temporarily unavailable.")
                await self._cleanup_runtime(preserve_state=True)
                return

            self._restart_count += 1
            self._state = "reconnecting"
            delay = min(self.backoff_base_sec * (2 ** (self._restart_count - 1)), self.backoff_max_sec)
            logger.info("Reconnecting computer control worker (attempt %s/%s).", self._restart_count, self.max_restarts)
            await asyncio.sleep(delay)
            if self._stopping:
                break
            await self._launch_once()

    async def _cleanup_runtime(self, *, preserve_state: bool = False) -> None:
        for t in self._drain_tasks:
            if not t.done():
                t.cancel()
        self._drain_tasks.clear()

        if self.bridge is not None:
            try:
                await self.bridge.stop()
            except Exception:
                pass
            self.bridge = None

        if self._proc is not None:
            if self._proc.returncode is None:
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=1.5)
                except asyncio.TimeoutError:
                    try:
                        self._proc.terminate()
                        await asyncio.wait_for(self._proc.wait(), timeout=1.5)
                    except Exception:
                        try:
                            self._proc.kill()
                        except Exception:
                            pass
            self._proc = None

        if self._job is not None:
            self._job.close()
            self._job = None

        if not preserve_state:
            self._state = "offline"

    async def stop(self) -> None:
        """Cancel active operations, release held inputs, stop bridge, worker process, and Job Object cleanly."""
        self._stopping = True
        cur_loop = asyncio.get_running_loop()
        same_loop = self._loop is None or self._loop is cur_loop
        if same_loop:
            async with self._get_lock():
                await self._stop_locked(same_loop=True)
        else:
            await self._stop_locked(same_loop=False)

    async def _stop_locked(self, *, same_loop: bool) -> None:
        if self._supervisor_task is not None and not self._supervisor_task.done():
            self._supervisor_task.cancel()
            if same_loop:
                try:
                    await self._supervisor_task
                except (asyncio.CancelledError, RuntimeError):
                    pass
            self._supervisor_task = None
        if self.bridge is not None:
            if same_loop and self.bridge.is_connected:
                try:
                    await self.bridge.cancel_active_operations("Shutting down")
                except Exception:
                    pass
            if same_loop:
                await self._cleanup_runtime(preserve_state=False)
            else:
                # Cross-loop fallback: close sockets/process/Job Object synchronously without awaiting foreign loop futures
                try:
                    if self.bridge._server is not None:
                        self.bridge._server.close()
                except Exception:
                    pass
                self.bridge._running = False
                self.bridge._active_ws = None
                self.bridge._session = None
                self.bridge = None
                if self._proc is not None and self._proc.returncode is None:
                    try:
                        self._proc.terminate()
                    except Exception:
                        try:
                            self._proc.kill()
                        except Exception:
                            pass
                self._proc = None
                if self._job is not None:
                    self._job.close()
                    self._job = None
                self._state = "offline"
        else:
            await self._cleanup_runtime(preserve_state=False)
        self._started_at = None


_worker_singleton: Optional[FreefallWorkerManager] = None


def get_computer_control_worker() -> FreefallWorkerManager:
    global _worker_singleton
    if _worker_singleton is None:
        _worker_singleton = FreefallWorkerManager()
    return _worker_singleton


def reset_computer_control_worker() -> None:
    global _worker_singleton
    _worker_singleton = None
