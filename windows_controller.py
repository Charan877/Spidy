"""
SPIDY Voice — Unified Windows Desktop Controller
================================================
Comprehensive, reliable Windows computer control abstraction.

Capabilities:
1. Multi-vector application discovery:
   - Built-in canonical alias table
   - Windows Registry App Paths (HKLM & HKCU)
   - Start Menu shortcut enumeration (%APPDATA% & %ProgramData%)
   - System PATH resolution (shutil.which)
   - UWP/protocol handlers
2. Verified application launching:
   - Subprocess / Shell launch
   - Dual-verification: Process existence & Top-level visible interactive HWND
   - Automatic foreground focus and activation
3. Window management:
   - Focus / BringToFront
   - Minimize, Maximize, Restore
   - Window snapping (snap_left, snap_right, center)
   - Dynamic resize and move
   - Graceful window closing (WM_CLOSE)
4. Process management & supervision:
   - Enumerate processes with CPU, memory, PID, HWND
   - Verified process termination (graceful -> forceful fallback)
   - Hung application detection (IsHungAppWindow)
5. Clipboard operations:
   - Get, set, and temporary clipboard preservation
"""

import asyncio
import contextlib
import ctypes
from ctypes import wintypes
import os
import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

try:
    import winreg
except ImportError:
    winreg = None

try:
    import psutil
except ImportError:
    psutil = None

try:
    import pyperclip
except ImportError:
    pyperclip = None

IS_WINDOWS = platform.system() == "Windows"

# Windows API Constants
SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_MAXIMIZE = 3
SW_SHOWNOACTIVATE = 4
SW_SHOW = 5
SW_MINIMIZE = 6
SW_SHOWMINNOACTIVE = 7
SW_SHOWNA = 8
SW_RESTORE = 9

WM_CLOSE = 0x0010
SPI_GETWORKAREA = 0x0030
SWP_NOZORDER = 0x0004
SWP_SHOWWINDOW = 0x0040


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    process_name: str
    rect: Tuple[int, int, int, int]  # (left, top, right, bottom)
    is_minimized: bool = False
    is_maximized: bool = False
    is_active: bool = False


@dataclass
class LaunchResult:
    success: bool
    app_name: str
    app_path: str = ""
    pid: Optional[int] = None
    hwnd: Optional[int] = None
    window_title: str = ""
    verified: bool = False
    already_open: bool = False
    message: str = ""
    error: Optional[str] = None


class WindowsController:
    """Unified desktop management engine for Windows."""

    # Canonical aliases for standard utilities and common desktop apps
    CANONICAL_ALIASES: Dict[str, str] = {
        "notepad": "notepad.exe",
        "notes": "notepad.exe",
        "editor": "notepad.exe",
        "calc": "calc.exe",
        "calculator": "calc.exe",
        "chrome": "chrome.exe",
        "google chrome": "chrome.exe",
        "edge": "msedge.exe",
        "msedge": "msedge.exe",
        "microsoft edge": "msedge.exe",
        "browser": "msedge.exe",
        "terminal": "wt.exe",
        "windows terminal": "wt.exe",
        "wt": "wt.exe",
        "powershell": "powershell.exe",
        "cmd": "cmd.exe",
        "command prompt": "cmd.exe",
        "explorer": "explorer.exe",
        "file explorer": "explorer.exe",
        "files": "explorer.exe",
        "taskmgr": "taskmgr.exe",
        "task manager": "taskmgr.exe",
        "paint": "mspaint.exe",
        "mspaint": "mspaint.exe",
        "wordpad": "write.exe",
        "code": "code.cmd",
        "vscode": "code.cmd",
        "vs code": "code.cmd",
        "clock": "ms-clock:",
        "alarms": "ms-clock:",
        "timer": "ms-clock:",
        "windows clock": "ms-clock:",
        "snipping tool": "snippingtool.exe",
        "control panel": "control.exe",
    }

    def __init__(self):
        self._app_discovery_cache: Dict[str, str] = {}
        self._cache_timestamp: float = 0.0
        self._cache_ttl_sec: float = 300.0  # 5 min cache
        self.user32 = ctypes.windll.user32 if IS_WINDOWS else None

    # =========================================================================
    # APPLICATION DISCOVERY
    # =========================================================================

    def _refresh_discovery_cache_if_needed(self):
        """Populate discovery cache from Registry and Start Menu."""
        now = time.time()
        if self._app_discovery_cache and (now - self._cache_timestamp) < self._cache_ttl_sec:
            return

        self._app_discovery_cache.clear()

        # 1. Start Menu Shortcuts (.lnk)
        start_menu_dirs = []
        appdata = os.environ.get("APPDATA")
        if appdata:
            start_menu_dirs.append(os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs"))
        progdata = os.environ.get("ProgramData")
        if progdata:
            start_menu_dirs.append(os.path.join(progdata, "Microsoft", "Windows", "Start Menu", "Programs"))

        for s_dir in start_menu_dirs:
            if os.path.exists(s_dir):
                for root, _, files in os.walk(s_dir):
                    for file in files:
                        if file.lower().endswith(".lnk"):
                            name = file[:-4].lower().strip()
                            full_path = os.path.join(root, file)
                            self._app_discovery_cache[name] = full_path

        # 2. Windows Registry App Paths
        if winreg and IS_WINDOWS:
            for root_key in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(root_key, r"Software\Microsoft\Windows\CurrentVersion\App Paths") as base_key:
                        num_subkeys = winreg.QueryInfoKey(base_key)[0]
                        for i in range(num_subkeys):
                            try:
                                subkey_name = winreg.EnumKey(base_key, i)
                                with winreg.OpenKey(base_key, subkey_name) as app_key:
                                    val, _ = winreg.QueryValueEx(app_key, "")
                                    if val and os.path.exists(val):
                                        clean_key = subkey_name.lower().replace(".exe", "").strip()
                                        self._app_discovery_cache[clean_key] = val
                                        self._app_discovery_cache[subkey_name.lower()] = val
                            except Exception:
                                continue
                except Exception:
                    continue

        self._cache_timestamp = now

    def discover_application(self, query: str) -> Optional[str]:
        """
        Multi-vector resolution for desktop application:
        1. Canonical alias lookup
        2. System PATH (shutil.which)
        3. Registry App Paths & Start Menu shortcuts
        4. Substring fuzzy match in discovered applications
        """
        if not query or not query.strip():
            return None

        q = query.strip().lower()

        # Vector 1: Canonical Aliases
        if q in self.CANONICAL_ALIASES:
            alias_target = self.CANONICAL_ALIASES[q]
            which_path = shutil.which(alias_target)
            if which_path:
                return which_path
            if os.path.exists(alias_target):
                return alias_target
            # Check discovery cache for the alias target
            self._refresh_discovery_cache_if_needed()
            clean_alias = alias_target.lower().replace(".exe", "").strip()
            if clean_alias in self._app_discovery_cache:
                return self._app_discovery_cache[clean_alias]
            if alias_target.lower() in self._app_discovery_cache:
                return self._app_discovery_cache[alias_target.lower()]
            # Known browser discovery fallbacks
            if clean_alias in ("chrome", "google chrome"):
                try:
                    from browser_tools import find_chrome_executable
                    f_chrome = find_chrome_executable()
                    if f_chrome:
                        return f_chrome
                except Exception:
                    pass
            elif clean_alias in ("edge", "msedge"):
                try:
                    from browser_tools import find_edge_executable
                    f_edge = find_edge_executable()
                    if f_edge:
                        return f_edge
                except Exception:
                    pass

        # Vector 2: System PATH
        direct_path = shutil.which(q) or shutil.which(f"{q}.exe")
        if direct_path:
            return direct_path

        # Vector 3: Registry & Start Menu
        self._refresh_discovery_cache_if_needed()
        if q in self._app_discovery_cache:
            return self._app_discovery_cache[q]

        # Vector 4: Substring matching in discovered cache
        for app_name, target in self._app_discovery_cache.items():
            if q == app_name or q in app_name or app_name in q:
                return target

        return None

    # =========================================================================
    # APPLICATION LAUNCHING & VERIFICATION
    # =========================================================================

    async def launch_application(
        self,
        app_query: str,
        args: Optional[List[str]] = None,
        timeout_sec: float = 5.0,
    ) -> LaunchResult:
        """
        Launches an application and verifies both process and interactive window.
        Brings window into focus if already running or once spawned.
        """
        clean_name = (app_query or "").strip()
        if not clean_name:
            return LaunchResult(success=False, app_name="", error="Application name cannot be empty.")

        resolved_target = self.discover_application(clean_name)
        if not resolved_target:
            resolved_target = clean_name

        # Check if already open and visible
        existing_win = self.find_window_by_name(clean_name)
        if existing_win:
            self.manage_window(existing_win.hwnd, "focus")
            return LaunchResult(
                success=True,
                app_name=clean_name,
                app_path=resolved_target,
                pid=existing_win.pid,
                hwnd=existing_win.hwnd,
                window_title=existing_win.title,
                verified=True,
                already_open=True,
                message=f"'{clean_name}' is already open ('{existing_win.title}') and has been brought to front.",
            )

        # Launch process
        spawned_pid: Optional[int] = None
        try:
            cmd = [resolved_target]
            if args:
                cmd.extend(args)

            if (
                resolved_target.lower().endswith(".lnk")
                or resolved_target.startswith("shell:")
                or resolved_target.endswith(":")
                or (":" in resolved_target and not resolved_target[1:2] == ":")
            ):
                # Shell execute for shortcuts and shell / protocol URIs
                if IS_WINDOWS:
                    os.startfile(resolved_target)
            else:
                creationflags = 0
                startupinfo = None
                if IS_WINDOWS:
                    # Do NOT hide GUI windows; spawn with normal window attributes
                    creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

                proc = subprocess.Popen(
                    cmd,
                    shell=(resolved_target.lower().endswith(".cmd") or resolved_target.lower().endswith(".bat")),
                    close_fds=True,
                    creationflags=creationflags,
                    startupinfo=startupinfo,
                )
                spawned_pid = proc.pid
        except Exception as exc:
            return LaunchResult(
                success=False,
                app_name=clean_name,
                app_path=resolved_target,
                error=f"Failed to spawn application: {exc}",
            )

        # Poll for process existence & interactive visible window HWND
        start_t = time.time()
        poll_interval = 0.25
        while (time.time() - start_t) < timeout_sec:
            await asyncio.sleep(poll_interval)
            win = None
            if spawned_pid:
                win = self.find_window_by_pid(spawned_pid)
            if not win:
                win = self.find_window_by_name(clean_name)

            if win:
                # Successfully verified visible interactive window!
                self.manage_window(win.hwnd, "focus")
                return LaunchResult(
                    success=True,
                    app_name=clean_name,
                    app_path=resolved_target,
                    pid=win.pid,
                    hwnd=win.hwnd,
                    window_title=win.title,
                    verified=True,
                    message=f"Successfully launched and verified '{clean_name}' ('{win.title}').",
                )

        # If window didn't appear but process is running
        if spawned_pid and psutil:
            try:
                p = psutil.Process(spawned_pid)
                if p.is_running():
                    return LaunchResult(
                        success=True,
                        app_name=clean_name,
                        app_path=resolved_target,
                        pid=spawned_pid,
                        verified=False,
                        message=f"Application process started (PID {spawned_pid}), but window HWND took longer than {timeout_sec}s to appear.",
                    )
            except Exception:
                pass

        return LaunchResult(
            success=False,
            app_name=clean_name,
            app_path=resolved_target,
            pid=spawned_pid,
            error=f"Process was invoked, but no interactive window appeared within {timeout_sec}s.",
        )

    # =========================================================================
    # WINDOW ENUMERATION & QUERIES
    # =========================================================================

    def list_windows(self, filter_empty_titles: bool = True) -> List[WindowInfo]:
        """Enumerate all interactive top-level desktop windows."""
        if not IS_WINDOWS or not self.user32:
            return []

        results: List[WindowInfo] = []
        active_hwnd = self.user32.GetForegroundWindow()

        h_input = None
        try:
            h_input = self.user32.OpenInputDesktop(0, False, 0x01FF)
        except Exception:
            pass

        seen_hwnds = set()

        def enum_callback(hwnd, _):
            if hwnd in seen_hwnds:
                return True
            seen_hwnds.add(hwnd)

            if not self.user32.IsWindowVisible(hwnd):
                return True

            length = self.user32.GetWindowTextLengthW(hwnd)
            if filter_empty_titles and length <= 0:
                return True

            buff = ctypes.create_unicode_buffer(length + 1)
            self.user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value.strip()

            if filter_empty_titles and not title:
                return True

            # Exclude background shell and desktop widget/overlay windows
            if title in ("Default IME", "MSCTFIME UI", "Program Manager", "Settings") or title.lower().endswith(".ini"):
                return True

            pid = ctypes.c_ulong()
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            p_name = ""
            if psutil and pid.value:
                try:
                    p_name = psutil.Process(pid.value).name()
                except Exception:
                    pass

            if p_name.lower() in ("rainmeter.exe", "wallpaper32.exe", "wallpaper64.exe"):
                return True

            rect = wintypes.RECT()
            self.user32.GetWindowRect(hwnd, ctypes.byref(rect))

            is_min = bool(self.user32.IsIconic(hwnd))
            is_max = bool(self.user32.IsZoomed(hwnd))
            is_active = (hwnd == active_hwnd)

            results.append(WindowInfo(
                hwnd=hwnd,
                title=title,
                pid=pid.value,
                process_name=p_name,
                rect=(rect.left, rect.top, rect.right, rect.bottom),
                is_minimized=is_min,
                is_maximized=is_max,
                is_active=is_active,
            ))
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        cb = WNDENUMPROC(enum_callback)
        if h_input:
            try:
                self.user32.EnumDesktopWindows(h_input, cb, 0)
            except Exception:
                pass
            finally:
                try:
                    self.user32.CloseDesktop(h_input)
                except Exception:
                    pass
        self.user32.EnumWindows(cb, 0)
        return results

    def find_window_by_name(self, query: str) -> Optional[WindowInfo]:
        """Find interactive window by title or process name substring."""
        if not query:
            return None
        q = query.lower().strip()
        windows = self.list_windows()

        # 1. Exact title match
        for w in windows:
            if w.title.lower() == q:
                return w

        # 2. Process name match (e.g. "notepad" -> "notepad.exe")
        for w in windows:
            if w.process_name.lower().startswith(q) or w.process_name.lower() == f"{q}.exe":
                return w

        # 3. Substring match in title
        for w in windows:
            if q in w.title.lower():
                return w

        return None

    def find_window_by_pid(self, pid: int) -> Optional[WindowInfo]:
        """Find top-level interactive window for a given process ID."""
        for w in self.list_windows():
            if w.pid == pid:
                return w
        return None

    # =========================================================================
    # WINDOW MANAGEMENT & SNAPPING
    # =========================================================================

    def get_work_area(self) -> Tuple[int, int, int, int]:
        """Returns work area rect (left, top, right, bottom) excluding the taskbar."""
        if not IS_WINDOWS or not self.user32:
            return (0, 0, 1920, 1080)

        rect = wintypes.RECT()
        success = self.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
        if success:
            return (rect.left, rect.top, rect.right, rect.bottom)

        # Fallback to total screen metrics
        w = self.user32.GetSystemMetrics(0)
        h = self.user32.GetSystemMetrics(1)
        return (0, 0, w, h)

    def manage_window(
        self,
        target: Union[int, str],
        action: str,
        x: Optional[int] = None,
        y: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute window operation: focus, minimize, maximize, restore, snap_left,
        snap_right, center, resize, move, close.
        """
        if not IS_WINDOWS or not self.user32:
            return {"success": False, "error": "Window management only supported on Windows."}

        hwnd: Optional[int] = None
        target_title = ""

        if isinstance(target, int):
            hwnd = target
        else:
            win = self.find_window_by_name(target)
            if not win:
                return {"success": False, "error": f"No active window found matching '{target}'."}
            hwnd = win.hwnd
            target_title = win.title

        if not self.user32.IsWindow(hwnd):
            return {"success": False, "error": f"Invalid or closed window handle: {hwnd}."}

        act = action.lower().strip()
        work_left, work_top, work_right, work_bottom = self.get_work_area()
        work_w = work_right - work_left
        work_h = work_bottom - work_top

        try:
            if act in ("focus", "activate", "foreground", "front"):
                self.user32.ShowWindowAsync(hwnd, SW_RESTORE)
                self.user32.SetForegroundWindow(hwnd)
                self.user32.BringWindowToTop(hwnd)
                return {"success": True, "action": act, "hwnd": hwnd, "message": f"Window '{target_title or hwnd}' brought to focus."}

            elif act == "minimize":
                self.user32.ShowWindowAsync(hwnd, SW_MINIMIZE)
                return {"success": True, "action": act, "hwnd": hwnd, "message": f"Window '{target_title or hwnd}' minimized."}

            elif act == "maximize":
                self.user32.ShowWindowAsync(hwnd, SW_MAXIMIZE)
                return {"success": True, "action": act, "hwnd": hwnd, "message": f"Window '{target_title or hwnd}' maximized."}

            elif act in ("restore", "unmaximize"):
                self.user32.ShowWindowAsync(hwnd, SW_RESTORE)
                return {"success": True, "action": act, "hwnd": hwnd, "message": f"Window '{target_title or hwnd}' restored."}

            elif act in ("snap_left", "left"):
                self.user32.ShowWindowAsync(hwnd, SW_RESTORE)
                new_w = work_w // 2
                self.user32.MoveWindow(hwnd, work_left, work_top, new_w, work_h, True)
                self.user32.SetForegroundWindow(hwnd)
                return {"success": True, "action": "snap_left", "hwnd": hwnd, "message": f"Snapped window '{target_title or hwnd}' to left half."}

            elif act in ("snap_right", "right"):
                self.user32.ShowWindowAsync(hwnd, SW_RESTORE)
                new_w = work_w // 2
                new_x = work_left + new_w
                self.user32.MoveWindow(hwnd, new_x, work_top, new_w, work_h, True)
                self.user32.SetForegroundWindow(hwnd)
                return {"success": True, "action": "snap_right", "hwnd": hwnd, "message": f"Snapped window '{target_title or hwnd}' to right half."}

            elif act == "center":
                self.user32.ShowWindowAsync(hwnd, SW_RESTORE)
                rect = wintypes.RECT()
                self.user32.GetWindowRect(hwnd, ctypes.byref(rect))
                curr_w = rect.right - rect.left
                curr_h = rect.bottom - rect.top
                target_w = width if width is not None else curr_w
                target_h = height if height is not None else curr_h
                new_x = work_left + max(0, (work_w - target_w) // 2)
                new_y = work_top + max(0, (work_h - target_h) // 2)
                self.user32.MoveWindow(hwnd, new_x, new_y, target_w, target_h, True)
                self.user32.SetForegroundWindow(hwnd)
                return {"success": True, "action": "center", "hwnd": hwnd, "message": f"Centered window '{target_title or hwnd}' on desktop."}

            elif act in ("resize", "move", "set_bounds"):
                self.user32.ShowWindowAsync(hwnd, SW_RESTORE)
                rect = wintypes.RECT()
                self.user32.GetWindowRect(hwnd, ctypes.byref(rect))
                curr_x = rect.left
                curr_y = rect.top
                curr_w = rect.right - rect.left
                curr_h = rect.bottom - rect.top
                final_x = x if x is not None else curr_x
                final_y = y if y is not None else curr_y
                final_w = width if width is not None else curr_w
                final_h = height if height is not None else curr_h
                self.user32.MoveWindow(hwnd, final_x, final_y, final_w, final_h, True)
                return {"success": True, "action": act, "hwnd": hwnd, "bounds": (final_x, final_y, final_w, final_h)}

            elif act == "close":
                self.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                return {"success": True, "action": "close", "hwnd": hwnd, "message": f"Sent close command to window '{target_title or hwnd}'."}

            else:
                return {"success": False, "error": f"Unknown window management action: '{action}'."}

        except Exception as exc:
            return {"success": False, "error": f"Failed to execute window action '{action}': {exc}"}

    def is_hung(self, hwnd: int) -> bool:
        """Check if an application window is unresponsive/hung."""
        if not IS_WINDOWS or not self.user32:
            return False
        return bool(self.user32.IsHungAppWindow(hwnd))

    # =========================================================================
    # PROCESS MANAGEMENT & SUPERVISION
    # =========================================================================

    def list_processes(self, filter_name: Optional[str] = None) -> List[Dict[str, Any]]:
        """List running processes with PID, CPU %, memory MB, and status."""
        if not psutil:
            return []

        q = (filter_name or "").lower().strip()
        results = []
        for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
            try:
                name = p.info["name"] or ""
                if q and q not in name.lower():
                    continue
                mem_mb = round((p.info["memory_info"].rss if p.info["memory_info"] else 0) / (1024 * 1024), 1)
                results.append({
                    "pid": p.info["pid"],
                    "name": name,
                    "memory_mb": mem_mb,
                    "cpu_percent": p.info.get("cpu_percent", 0.0),
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return results

    async def terminate_process(self, target: Union[int, str], force: bool = False) -> Dict[str, Any]:
        """Terminates process by PID or name with verified disappearance."""
        if not psutil:
            return {"success": False, "error": "psutil required for process termination."}

        targets: List[psutil.Process] = []
        if isinstance(target, int):
            try:
                targets.append(psutil.Process(target))
            except psutil.NoSuchProcess:
                return {"success": False, "error": f"Process PID {target} does not exist."}
        else:
            q = str(target).lower().strip()
            for p in psutil.process_iter(["pid", "name"]):
                try:
                    pname = (p.info["name"] or "").lower()
                    if q in pname or q == pname.replace(".exe", ""):
                        targets.append(p)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue

        if not targets:
            return {"success": False, "error": f"No running processes found matching '{target}'."}

        terminated = []
        for p in targets:
            try:
                pid = p.pid
                pname = p.name()
                if force:
                    p.kill()
                else:
                    p.terminate()
                terminated.append((pid, pname, p))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        # Verification polling
        await asyncio.sleep(0.5)
        still_running = []
        for pid, pname, p in terminated:
            try:
                if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                    p.kill()
                    await asyncio.sleep(0.2)
                    if p.is_running():
                        still_running.append(pid)
            except psutil.NoSuchProcess:
                pass

        if still_running:
            return {
                "success": False,
                "verified": False,
                "error": f"Failed to terminate PID(s): {still_running}",
                "terminated": [pid for pid, _, _ in terminated if pid not in still_running],
            }

        return {
            "success": True,
            "verified": True,
            "terminated_count": len(terminated),
            "terminated_pids": [pid for pid, _, _ in terminated],
            "message": f"Successfully terminated {len(terminated)} process(es) matching '{target}'.",
        }

    # =========================================================================
    # CLIPBOARD MANAGEMENT
    # =========================================================================

    def get_clipboard_text(self) -> str:
        """Safely fetch current text from the clipboard."""
        if pyperclip:
            try:
                return pyperclip.paste() or ""
            except Exception:
                pass
        return ""

    def set_clipboard_text(self, text: str) -> bool:
        """Safely update clipboard text."""
        if pyperclip:
            try:
                pyperclip.copy(text)
                return True
            except Exception:
                pass
        return False

    @contextlib.contextmanager
    def preserve_clipboard(self):
        """Context manager to preserve clipboard state during automated copy/paste."""
        prior = self.get_clipboard_text()
        try:
            yield
        finally:
            self.set_clipboard_text(prior)


# Global singleton instance
windows_controller = WindowsController()
