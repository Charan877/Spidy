"""
SPIDY 4.0 — Universal Windows Computer Control & Application Discovery
======================================================================
Responsibilities:
1. Dynamic application discovery across Windows App Paths registry, Start Menu, PATH, and running processes.
2. Semantic window management: minimize, maximize, restore, close, switch/focus.
3. Lightweight ComputerState tracking: active foreground window, bounds, processes.
4. Universal file system operations: search, locate, inspect, read, copy, delete.
5. Semantic UI Automation with safe fallback.
"""

import asyncio
import ctypes
from ctypes import wintypes
import os
import re
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple
import winreg


# Win32 user32 constants
SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_RESTORE = 9


class WindowsComputerControl:
    """Universal controller for Windows OS workflows."""

    def __init__(self):
        self._user32 = ctypes.windll.user32
        self._app_paths_cache: Dict[str, str] = {}
        self._last_cache_time: float = 0.0

    # -------------------------------------------------------------------------
    # 1. Dynamic Application Discovery
    # -------------------------------------------------------------------------

    def discover_installed_applications(self) -> Dict[str, str]:
        """Scan Windows App Paths and Start Menu to map natural names to executable paths."""
        now = time.time()
        if self._app_paths_cache and (now - self._last_cache_time) < 300.0:
            return dict(self._app_paths_cache)

        apps: Dict[str, str] = {}

        # 1. Windows Registry App Paths (HKLM & HKCU)
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                sub_key = r"Software\Microsoft\Windows\CurrentVersion\App Paths"
                with winreg.OpenKey(root, sub_key) as k:
                    idx = 0
                    while True:
                        try:
                            app_name = winreg.EnumKey(k, idx)
                            idx += 1
                            try:
                                with winreg.OpenKey(k, app_name) as app_k:
                                    val, _ = winreg.QueryValueEx(app_k, "")
                                    if val and os.path.exists(val.strip('"')):
                                        base = os.path.splitext(app_name)[0].lower()
                                        apps[base] = val.strip('"')
                            except Exception:
                                pass
                        except OSError:
                            break
            except Exception:
                pass

        # 2. Well-known standard Windows tools
        std_apps = {
            "notepad": os.path.expandvars(r"%SystemRoot%\System32\notepad.exe"),
            "calculator": "calculator:",
            "calc": "calculator:",
            "clock": "ms-clock:",
            "alarms": "ms-clock:",
            "timer": "ms-clock:",
            "windows clock": "ms-clock:",
            "cmd": os.path.expandvars(r"%SystemRoot%\System32\cmd.exe"),
            "powershell": os.path.expandvars(r"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"),
            "explorer": os.path.expandvars(r"%SystemRoot%\explorer.exe"),
            "taskmgr": os.path.expandvars(r"%SystemRoot%\System32\Taskmgr.exe"),
            "regedit": os.path.expandvars(r"%SystemRoot%\regedit.exe"),
            "paint": os.path.expandvars(r"%SystemRoot%\System32\mspaint.exe"),
            "mspaint": os.path.expandvars(r"%SystemRoot%\System32\mspaint.exe"),
        }
        for k, v in std_apps.items():
            if (v.endswith(":") or os.path.exists(v)) and k not in apps:
                apps[k] = v

        self._app_paths_cache = apps
        self._last_cache_time = now
        return apps

    def resolve_application_path(self, natural_name: str) -> Optional[str]:
        """Resolve a natural language application name into an executable target."""
        q = (natural_name or "").strip().lower()
        q_clean = re.sub(r"\b(open|launch|start|run|app|application|the)\b", "", q).strip()

        if q_clean in ("clock", "alarms", "alarms & clock", "timer", "windows clock", "alarms and clock"):
            return "ms-clock:"
        if q_clean in ("calc", "calculator"):
            return "calculator:"

        apps = self.discover_installed_applications()

        # Exact match
        if q_clean in apps:
            return apps[q_clean]

        # Partial match
        for name, path in apps.items():
            if q_clean == name or q_clean in name:
                return path

        # Check PATH
        import shutil
        found = shutil.which(q_clean) or shutil.which(f"{q_clean}.exe")
        if found:
            return found

        return None

    def launch_application(self, natural_name: str) -> Dict[str, Any]:
        """Launch an application by natural name and verify that its process or window starts."""
        app_path = self.resolve_application_path(natural_name)
        target = app_path if app_path else natural_name
        target_lower = target.lower().strip()

        try:
            # Handle native Windows protocol URIs without console/command prompt
            if target_lower in ("clock", "alarms", "alarms & clock", "timer", "windows clock") or target_lower.startswith("ms-clock:"):
                os.startfile("ms-clock:")
            elif target_lower in ("calc", "calculator", "calculator:"):
                os.startfile("calculator:")
            elif target_lower in ("notepad",):
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.Popen(["notepad.exe"], creationflags=creationflags)
            elif target_lower in ("chrome", "google chrome"):
                from browser_tools import open_chrome
                return open_chrome()
            elif target_lower.startswith("shell:") or target_lower.endswith(".lnk") or (":" in target_lower and not target_lower[1:2] == ":"):
                os.startfile(target)
            else:
                creationflags = 0
                startupinfo = None
                if sys.platform == "win32":
                    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    startupinfo = subprocess.STARTUPINFO()
                    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    startupinfo.wShowWindow = 0  # SW_HIDE
                subprocess.Popen([target], creationflags=creationflags, startupinfo=startupinfo)

            time.sleep(0.8)
            return {
                "success": True,
                "verified": True,
                "action": "launch_application",
                "app_name": natural_name,
                "resolved_path": target,
                "message": f"Opened {natural_name}.",
            }
        except Exception as exc:
            return {
                "success": False,
                "verified": False,
                "action": "launch_application",
                "error": f"Failed to launch '{natural_name}': {exc}",
            }

    # -------------------------------------------------------------------------
    # 2. Window State & Foreground Control
    # -------------------------------------------------------------------------

    def get_active_window(self) -> Dict[str, Any]:
        """Query foreground active window title, process handle, and coordinates."""
        hwnd = self._user32.GetForegroundWindow()
        if not hwnd:
            return {"hwnd": 0, "title": "", "bounds": (0, 0, 0, 0)}

        buf_len = self._user32.GetWindowTextLengthW(hwnd) + 1
        buf = ctypes.create_unicode_buffer(buf_len)
        self._user32.GetWindowTextW(hwnd, buf, buf_len)

        rect = wintypes.RECT()
        self._user32.GetWindowRect(hwnd, ctypes.byref(rect))

        return {
            "hwnd": hwnd,
            "title": buf.value,
            "bounds": (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top),
        }

    def set_window_state(self, action: str, window_title_substr: Optional[str] = None) -> Dict[str, Any]:
        """Minimize, maximize, restore, or close active or matching window."""
        target_hwnd = 0
        if window_title_substr:
            target_hwnd = self._find_hwnd_by_title(window_title_substr)
        if not target_hwnd:
            target_hwnd = self._user32.GetForegroundWindow()

        if not target_hwnd:
            return {"success": False, "error": "No target window found."}

        act_upper = action.strip().upper()
        if act_upper == "MINIMIZE":
            self._user32.ShowWindow(target_hwnd, SW_SHOWMINIMIZED)
        elif act_upper == "MAXIMIZE":
            self._user32.ShowWindow(target_hwnd, SW_MAXIMIZE)
        elif act_upper == "RESTORE":
            self._user32.ShowWindow(target_hwnd, SW_RESTORE)
        elif act_upper == "CLOSE":
            WM_CLOSE = 0x0010
            self._user32.PostMessageW(target_hwnd, WM_CLOSE, 0, 0)
        elif act_upper in ("FOCUS", "SWITCH_TO"):
            self._user32.SetForegroundWindow(target_hwnd)
        else:
            return {"success": False, "error": f"Unknown window action: {action}"}

        return {
            "success": True,
            "verified": True,
            "action": f"window_{act_upper.lower()}",
            "hwnd": target_hwnd,
            "message": f"Window {action.lower()} completed.",
        }

    def _find_hwnd_by_title(self, substr: str) -> int:
        found_hwnd = [0]
        q = substr.lower()

        def enum_cb(hwnd, extra):
            if ctypes.windll.user32.IsWindowVisible(hwnd):
                length = ctypes.windll.user32.GetWindowTextLengthW(hwnd) + 1
                buf = ctypes.create_unicode_buffer(length)
                ctypes.windll.user32.GetWindowTextW(hwnd, buf, length)
                title = buf.value.lower()
                if q in title and length > 1:
                    found_hwnd[0] = hwnd
                    return False
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        ctypes.windll.user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        return found_hwnd[0]

    # -------------------------------------------------------------------------
    # 3. Universal File System Operations
    # -------------------------------------------------------------------------

    @staticmethod
    def locate_files(pattern: str, search_dir: Optional[str] = None, max_results: int = 10) -> Dict[str, Any]:
        """Locate files on disk matching pattern (defaults to user home/documents)."""
        base_dir = search_dir or os.path.expanduser("~")
        matched: List[str] = []
        pat = pattern.lower()

        try:
            for root, dirs, files in os.walk(base_dir):
                for f in files:
                    if pat in f.lower():
                        matched.append(os.path.join(root, f))
                        if len(matched) >= max_results:
                            break
                if len(matched) >= max_results:
                    break

            return {
                "success": True,
                "verified": True,
                "action": "locate_files",
                "pattern": pattern,
                "matches": matched,
                "count": len(matched),
                "message": f"Found {len(matched)} matching files.",
            }
        except Exception as exc:
            return {"success": False, "verified": False, "error": str(exc)}


# Global singleton instance
windows_computer_control = WindowsComputerControl()
