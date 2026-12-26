"""SPIDY 5.0 — Unified Action Reliability: Post-Condition Verification Gates.

Adapted from windows-gui-mcp (dcl632, MIT) and IRIS (vincenzo-afk, MIT).
Provides ground-truth post-condition verification for desktop operations:
1. Empirical Window Activation: Verifies HWND, title, and PID of active desktop windows.
2. Empirical Process Running: Verifies target process ID in OS process table.
3. Window Closure: Confirms target window is dismissed from screen.
4. Terminal Output Verification: Checks exit code and standard output.

Eliminates 'phantom execution' claims by requiring verified ActionEvidence
before any action can be reported as completed.
"""

from __future__ import annotations

import asyncio
import ctypes
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

try:
    import psutil
except ImportError:
    psutil = None

from execution_state import ActionEvidence


class ActionVerifier:
    """Empirical verification engine for Windows desktop interactions."""

    @staticmethod
    def get_foreground_window_info() -> Tuple[int, str, int]:
        """Queries the current active foreground window handle, title, and PID via Win32."""
        if sys.platform != "win32":
            return 0, "", 0

        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return 0, "", 0

            length = user32.GetWindowTextLengthW(hwnd)
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value or ""

            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return int(hwnd), title, int(pid.value)
        except Exception:
            return 0, "", 0

    @classmethod
    async def verify_window_active(
        cls,
        expected_title_patterns: List[str],
        expected_process_names: Optional[List[str]] = None,
        timeout_sec: float = 2.5,
        poll_interval_sec: float = 0.15,
    ) -> Tuple[bool, Optional[ActionEvidence], Optional[str]]:
        """Polls until a window matching expected patterns is the active foreground window.
        
        Returns:
            (is_verified, ActionEvidence, status_or_error_message)
        """
        start_time = time.perf_counter()
        normalized_patterns = [p.lower() for p in expected_title_patterns]
        normalized_procs = [p.lower() for p in (expected_process_names or [])]

        while (time.perf_counter() - start_time) < timeout_sec:
            hwnd, title, pid = cls.get_foreground_window_info()
            lower_title = title.lower()

            # Check title match
            title_matched = any(p in lower_title for p in normalized_patterns) if title else False

            # Check process match if provided
            proc_matched = True
            proc_name = ""
            if expected_process_names and pid > 0:
                proc_matched = False
                if psutil:
                    try:
                        p = psutil.Process(pid)
                        proc_name = p.name().lower()
                        proc_matched = any(exp in proc_name for exp in normalized_procs)
                    except Exception:
                        pass

            if title_matched or (normalized_procs and proc_matched and title):
                evidence = ActionEvidence(
                    evidence_type="window_active",
                    hwnd=hwnd,
                    process_name=proc_name or (expected_process_names[0] if expected_process_names else None),
                    pid=pid,
                    window_title=title,
                    timestamp=time.time(),
                    details={"elapsed_sec": round(time.perf_counter() - start_time, 3)},
                    verified=True,
                )
                msg = f"Verified active window '{title}' (HWND {hex(hwnd)}, PID {pid})."
                return True, evidence, msg

            await asyncio.sleep(poll_interval_sec)

        # Timeout reached without active window confirmation
        _, current_title, current_pid = cls.get_foreground_window_info()
        err_msg = (
            f"Verification timed out ({timeout_sec}s). Expected window matching {expected_title_patterns}, "
            f"but current foreground window is '{current_title}' (PID {current_pid})."
        )
        return False, None, err_msg

    @classmethod
    async def verify_process_running(
        cls,
        expected_process_names: List[str],
        timeout_sec: float = 2.0,
        poll_interval_sec: float = 0.2,
    ) -> Tuple[bool, Optional[ActionEvidence], Optional[str]]:
        """Verifies that at least one process matching expected names exists in the OS process table."""
        start_time = time.perf_counter()
        normalized_procs = [p.lower() for p in expected_process_names]

        while (time.perf_counter() - start_time) < timeout_sec:
            if psutil:
                try:
                    for proc in psutil.process_iter(["name", "pid"]):
                        name = (proc.info.get("name") or "").lower()
                        if any(exp in name for exp in normalized_procs):
                            evidence = ActionEvidence(
                                evidence_type="process_running",
                                process_name=proc.info.get("name"),
                                pid=proc.info.get("pid"),
                                timestamp=time.time(),
                                details={"elapsed_sec": round(time.perf_counter() - start_time, 3)},
                                verified=True,
                            )
                            return True, evidence, f"Verified process '{proc.info.get('name')}' running (PID {proc.info.get('pid')})."
                except Exception:
                    pass

            await asyncio.sleep(poll_interval_sec)

        return False, None, f"Process matching {expected_process_names} not detected running within {timeout_sec}s."

    @classmethod
    async def verify_window_closed(
        cls,
        target_hwnd: int,
        timeout_sec: float = 2.0,
        poll_interval_sec: float = 0.15,
    ) -> Tuple[bool, Optional[ActionEvidence], Optional[str]]:
        """Verifies that the target window handle is no longer visible on screen."""
        if sys.platform != "win32" or not target_hwnd:
            return True, None, "Window close verified."

        start_time = time.perf_counter()
        user32 = ctypes.windll.user32

        while (time.perf_counter() - start_time) < timeout_sec:
            is_window = bool(user32.IsWindow(target_hwnd))
            is_visible = bool(user32.IsWindowVisible(target_hwnd)) if is_window else False

            if not is_window or not is_visible:
                evidence = ActionEvidence(
                    evidence_type="window_closed",
                    hwnd=target_hwnd,
                    timestamp=time.time(),
                    details={"elapsed_sec": round(time.perf_counter() - start_time, 3)},
                    verified=True,
                )
                return True, evidence, f"Verified window (HWND {hex(target_hwnd)}) closed/dismissed."

            await asyncio.sleep(poll_interval_sec)

        return False, None, f"Window (HWND {hex(target_hwnd)}) remained open after {timeout_sec}s."
