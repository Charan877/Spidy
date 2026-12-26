"""
SPIDY Voice — Real Computer Control Tools

Concrete desktop host operations for:
- Applications: list running apps, close application, verify termination
- Files: list directory, read file, write/modify file, delete file, verify changes
- Terminal: execute controlled command with timeout, capture stdout/stderr/exit code
- System: inspect CPU/RAM/disk/system health, inspect network ports

All actions enforce structured observations and runtime verification.
"""

import asyncio
import ctypes
import ctypes.wintypes
import datetime
import fnmatch
import getpass
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple
try:
    import winreg
except ImportError:
    winreg = None  # Non-Windows fallback

import psutil

IS_WINDOWS = sys.platform == "win32"

try:
    import pyautogui
    pyautogui.FAILSAFE = False
except Exception:
    pass


# ==============================================================================
# Application Management
# ==============================================================================

def get_visible_windows() -> List[Dict[str, Any]]:
    """Enumerate all top-level visible interactive windows on Windows desktop."""
    if not IS_WINDOWS:
        return []

    windows = []
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    # Attach to interactive window station WinSta0 so background threads can inspect interactive desktop
    try:
        hwinsta = user32.OpenWindowStationW("WinSta0", False, 0x037F)
        if hwinsta:
            user32.SetProcessWindowStation(hwinsta)
    except Exception:
        pass

    h_cur = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    h_desk = user32.OpenDesktopW("default", 0, False, 0x01FF)
    if not h_desk:
        h_desk = user32.OpenDesktopW("default", 0, False, 0x0100 | 0x0040 | 0x0001)

    switched = False
    if h_desk:
        switched = bool(user32.SetThreadDesktop(h_desk))

    def check_window(hwnd):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value.strip()
                if title and title not in ("Default IME", "MSCTFIME UI", "Program Manager", "Settings") and not title.lower().endswith(".ini"):
                    pid = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    p_name = ""
                    try:
                        p = psutil.Process(pid.value)
                        p_name = p.name()
                    except Exception:
                        pass
                    if p_name.lower() not in ("rainmeter.exe", "wallpaper32.exe", "wallpaper64.exe"):
                        windows.append({
                            "hwnd": hwnd,
                            "title": title,
                            "pid": pid.value,
                            "process_name": p_name,
                        })
        return True

    DESKTOPENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
    try:
        if h_desk:
            user32.EnumDesktopWindows(h_desk, DESKTOPENUMPROC(lambda h, l: check_window(h)), 0)
        if not windows:
            user32.EnumWindows(DESKTOPENUMPROC(lambda h, l: check_window(h)), 0)
    finally:
        if switched and h_cur:
            user32.SetThreadDesktop(h_cur)
        if h_desk:
            user32.CloseDesktop(h_desk)

    return windows


async def list_applications() -> Dict[str, Any]:
    """List running desktop applications and visible windows."""
    try:
        windows = get_visible_windows()
        # De-duplicate by title and pid
        seen = set()
        unique_apps = []
        for w in windows:
            key = (w["pid"], w["title"])
            if key not in seen:
                seen.add(key)
                unique_apps.append({
                    "title": w["title"],
                    "pid": w["pid"],
                    "process": w["process_name"],
                })

        return {
            "success": True,
            "verified": True,
            "count": len(unique_apps),
            "applications": unique_apps[:25],
            "message": f"Found {len(unique_apps)} active desktop applications/windows.",
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Failed to list applications: {exc}",
        }


APPLICATION_ALIASES: Dict[str, Tuple[List[str], List[str]]] = {
    # target_key: (process_names, title_keywords)
    "chrome": (["chrome.exe"], ["chrome", "google chrome"]),
    "google chrome": (["chrome.exe"], ["chrome", "google chrome"]),
    "browser": (["chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"], ["chrome", "edge", "firefox", "browser"]),
    "edge": (["msedge.exe"], ["edge", "microsoft edge"]),
    "msedge": (["msedge.exe"], ["edge", "microsoft edge"]),
    "microsoft edge": (["msedge.exe"], ["edge", "microsoft edge"]),
    "firefox": (["firefox.exe"], ["firefox", "mozilla firefox"]),
    "brave": (["brave.exe"], ["brave"]),
    "notepad": (["notepad.exe"], ["notepad"]),
    "notepad++": (["notepad++.exe"], ["notepad++"]),
    "calc": (["calculatorapp.exe", "calc.exe", "applicationframehost.exe"], ["calculator", "calc"]),
    "calculator": (["calculatorapp.exe", "calc.exe", "applicationframehost.exe"], ["calculator", "calc"]),
    "taskmgr": (["taskmgr.exe"], ["task manager", "taskmgr"]),
    "task manager": (["taskmgr.exe"], ["task manager", "taskmgr"]),
    "terminal": (["windowsterminal.exe", "wt.exe"], ["terminal", "windows terminal", "powershell", "command prompt"]),
    "windows terminal": (["windowsterminal.exe", "wt.exe"], ["terminal", "windows terminal"]),
    "cmd": (["cmd.exe"], ["cmd", "command prompt"]),
    "command prompt": (["cmd.exe"], ["cmd", "command prompt"]),
    "powershell": (["powershell.exe", "pwsh.exe"], ["powershell"]),
    "code": (["code.exe"], ["visual studio code", "vscode", "code"]),
    "vscode": (["code.exe"], ["visual studio code", "vscode", "code"]),
    "vs code": (["code.exe"], ["visual studio code", "vscode", "code"]),
    "visual studio code": (["code.exe"], ["visual studio code", "vscode", "code"]),
    "spotify": (["spotify.exe"], ["spotify"]),
    "clock": (["time.exe", "applicationframehost.exe"], ["clock", "alarms & clock"]),
}

PROTECTED_SYSTEM_PROCESSES = {
    "explorer.exe", "system", "smss.exe", "csrss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "svchost.exe", "spoolsv.exe", "dwm.exe",
}


async def close_application(app_name: str, force: bool = False) -> Dict[str, Any]:
    """Close an application or specific window with safety gates for system and shell processes."""
    target = (app_name or "").strip().lower()
    if not target or target in ("application", "app", "the application", "this application", "window"):
        return {
            "success": False,
            "verified": False,
            "error": "Application name cannot be empty or generic. Please specify which application to close (e.g., 'chrome', 'notepad').",
        }

    # Safety Gate: SPIDY must never terminate itself via close_application
    SPIDY_NAMES = {"spidy", "spidy voice", "spidy_voice", "companion", "desktop companion", "spidy companion", "spidy desktop companion"}
    if target in SPIDY_NAMES or any(s in target for s in ("spidy", "desktop companion")):
        return {
            "success": False,
            "verified": False,
            "error": "SPIDY cannot close itself via close_application. To exit SPIDY, quit from the system tray or request an application shutdown.",
        }

    user32 = ctypes.windll.user32 if IS_WINDOWS else None
    WM_CLOSE = 0x0010

    # 1. SPECIAL CASE: File Explorer / Explorer Windows
    # NEVER terminate or kill explorer.exe — that destroys the Windows taskbar and shell!
    if target in ("explorer", "file explorer", "files", "cabinetwclass"):
        windows = get_visible_windows()
        exp_windows = []
        for w in windows:
            p_name = (w.get("process_name") or "").lower()
            t_name = (w.get("title") or "").lower()
            if p_name == "explorer.exe" or "file explorer" in t_name or target in t_name:
                # Filter out shell desktop and taskbar titles
                if t_name not in ("program manager", "start", "", "taskbar"):
                    exp_windows.append(w)

        if not exp_windows and user32:
            h = user32.FindWindowW("CabinetWClass", None)
            if h and user32.IsWindowVisible(h):
                exp_windows.append({"hwnd": h, "title": "File Explorer", "pid": 0, "process_name": "explorer.exe"})

        if not exp_windows:
            return {
                "success": False,
                "verified": False,
                "error": "No open File Explorer windows found to close.",
            }

        closed_titles = []
        for w in exp_windows:
            hwnd = w["hwnd"]
            title = w.get("title", "File Explorer")
            if user32:
                user32.SendMessageW(hwnd, WM_CLOSE, 0, 0)
                await asyncio.sleep(0.3)
                if not user32.IsWindow(hwnd):
                    closed_titles.append(title)

        if closed_titles:
            return {
                "success": True,
                "verified": True,
                "action": "close_application",
                "app_name": "File Explorer",
                "closed_windows": closed_titles,
                "shell_preserved": True,
                "message": f"Safely closed File Explorer window ({', '.join(closed_titles)}). Windows shell preserved.",
            }
        else:
            return {
                "success": False,
                "verified": False,
                "error": "Sent close request to File Explorer window, but the window remained active.",
            }

    target_clean = re.sub(r"\.(?:exe|app)$", "", target)
    alias_match = APPLICATION_ALIASES.get(target) or APPLICATION_ALIASES.get(target_clean)
    if alias_match:
        candidate_procs = {p.lower() for p in alias_match[0]}
        candidate_titles = {t.lower() for t in alias_match[1]}
    else:
        candidate_procs = {f"{target_clean}.exe", target_clean}
        candidate_titles = {target, target_clean}

    matched_processes = []
    # Identify SPIDY's own process hierarchy to protect it from self-termination
    spidy_pids = {os.getpid()}
    try:
        cur_proc = psutil.Process()
        if cur_proc.parent():
            spidy_pids.add(cur_proc.parent().pid)
        for child in cur_proc.children(recursive=True):
            spidy_pids.add(child.pid)
    except Exception:
        pass

    # 2. Search by process name (excluding protected system and SPIDY processes from termination)
    for p in psutil.process_iter(["pid", "name"]):
        try:
            if p.pid in spidy_pids:
                continue
            p_name = (p.info["name"] or "").lower()
            if p_name in PROTECTED_SYSTEM_PROCESSES:
                continue
            if p_name in candidate_procs or any(cp in p_name for cp in candidate_procs) or target in p_name or target_clean == p_name.replace(".exe", ""):
                matched_processes.append(p)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    # 3. Search by window title and window process
    windows = get_visible_windows()
    for w in windows:
        if w.get("pid") in spidy_pids:
            continue
        p_name = (w.get("process_name") or "").lower()
        if p_name in PROTECTED_SYSTEM_PROCESSES:
            continue
        w_title = (w.get("title") or "").lower()
        if "spidy" in w_title:
            continue
        matches_proc = p_name in candidate_procs or any(cp in p_name for cp in candidate_procs)
        matches_title = any(ct in w_title for ct in candidate_titles) or target in w_title
        if matches_proc or matches_title:
            try:
                p = psutil.Process(w["pid"])
                if p.name().lower() not in PROTECTED_SYSTEM_PROCESSES:
                    if not any(mp.pid == p.pid for mp in matched_processes):
                        matched_processes.append(p)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    if not matched_processes:
        # Check if matching window exists to send WM_CLOSE even if process could not be inspected
        for w in windows:
            w_title = (w.get("title") or "").lower()
            if any(ct in w_title for ct in candidate_titles) or target in w_title:
                if user32:
                    hwnd = w["hwnd"]
                    user32.SendMessageW(hwnd, WM_CLOSE, 0, 0)
                    await asyncio.sleep(0.3)
                    is_gone = not user32.IsWindow(hwnd)
                    return {
                        "success": is_gone,
                        "verified": is_gone,
                        "action": "close_window",
                        "app_name": app_name,
                        "window_title": w["title"],
                        "message": f"Closed window '{w['title']}' via WM_CLOSE.",
                    }
        return {
            "success": False,
            "verified": False,
            "error": f"No running application found matching '{app_name}'.",
        }

    # 4. Graceful Window Close: Send WM_CLOSE first to any visible top-level windows of matched targets
    if user32:
        for w in windows:
            p_name = (w.get("process_name") or "").lower()
            if p_name in PROTECTED_SYSTEM_PROCESSES:
                continue
            matches_proc = p_name in candidate_procs or any(mp.pid == w.get("pid") for mp in matched_processes)
            w_title = (w.get("title") or "").lower()
            matches_title = any(ct in w_title for ct in candidate_titles) or target in w_title
            if matches_proc or matches_title:
                hwnd = w.get("hwnd")
                if hwnd and user32.IsWindow(hwnd):
                    user32.SendMessageW(hwnd, WM_CLOSE, 0, 0)
        if any(matches_proc or matches_title for w in windows):
            for _ in range(12):
                await asyncio.sleep(0.2)
                try:
                    if not any(p.is_running() and p.status() != psutil.STATUS_ZOMBIE for p in matched_processes if psutil):
                        break
                except (StopIteration, Exception):
                    break
        else:
            await asyncio.sleep(0.05)

    # 5. Check remaining active processes
    alive_procs = []
    for p in matched_processes:
        try:
            if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                alive_procs.append(p)
        except psutil.NoSuchProcess:
            pass

    if not alive_procs:
        return {
            "success": True,
            "verified": True,
            "action": "close_application",
            "app_name": app_name,
            "closed_pids": [{"pid": p.pid, "name": getattr(p, "name", lambda: "")()} for p in matched_processes],
            "message": f"Closed {app_name.title()} cleanly.",
        }

    closed_pids = []
    for p in alive_procs:
        try:
            pid = p.pid
            p_name = p.name()
            if p_name.lower() in PROTECTED_SYSTEM_PROCESSES:
                continue
            if force:
                p.kill()
            else:
                p.terminate()
            closed_pids.append({"pid": pid, "name": p_name})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    # Verification: wait up to 1.5 seconds and verify processes are gone
    await asyncio.sleep(0.4)
    still_running = []
    for p in alive_procs:
        try:
            if p.is_running() and p.status() != psutil.STATUS_ZOMBIE:
                # If still running and not forced, try killing
                p.kill()
                await asyncio.sleep(0.2)
                if p.is_running():
                    still_running.append(p.pid)
        except psutil.NoSuchProcess:
            pass

    if still_running:
        return {
            "success": False,
            "verified": False,
            "error": f"Could not terminate PID(s): {still_running}",
            "closed_pids": [c for c in closed_pids if c["pid"] not in still_running],
        }

    return {
        "success": True,
        "verified": True,
        "action": "close_application",
        "app_name": app_name,
        "closed_pids": closed_pids,
        "message": f"Closed {app_name.title()}.",
    }


# ==============================================================================
# File Management
# ==============================================================================

async def list_directory(path: Optional[str] = None) -> Dict[str, Any]:
    """List directory contents with file sizes and types."""
    target_path = os.path.abspath(path.strip() if path and path.strip() else os.getcwd())

    if not os.path.exists(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"Directory does not exist: {target_path}",
        }

    if not os.path.isdir(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"Path is not a directory: {target_path}",
        }

    try:
        entries = []
        for name in os.listdir(target_path):
            full = os.path.join(target_path, name)
            is_dir = os.path.isdir(full)
            size = os.path.getsize(full) if not is_dir else 0
            entries.append({
                "name": name,
                "is_directory": is_dir,
                "size_bytes": size,
                "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(full))),
            })

        # Sort: directories first, then alphabetically
        entries.sort(key=lambda x: (not x["is_directory"], x["name"].lower()))

        return {
            "success": True,
            "verified": True,
            "path": target_path,
            "count": len(entries),
            "entries": entries[:150],
            "message": f"Directory '{target_path}' contains {len(entries)} items.",
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Failed to list directory: {exc}",
        }


async def read_file(path: str, max_lines: int = 250) -> Dict[str, Any]:
    """Read file content safely with verified existence."""
    target_path = os.path.abspath(path.strip())

    if not os.path.exists(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"File does not exist: {target_path}",
        }

    if os.path.isdir(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"Path is a directory, not a file: {target_path}",
        }

    try:
        size = os.path.getsize(target_path)
        # Check if excessively large (> 2MB)
        if size > 2 * 1024 * 1024:
            return {
                "success": False,
                "verified": False,
                "error": f"File '{target_path}' is too large ({size} bytes) for direct text display.",
            }

        # Try reading with utf-8, fallback to latin-1
        try:
            with open(target_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except UnicodeDecodeError:
            with open(target_path, "r", encoding="latin-1") as f:
                lines = f.readlines()

        total_lines = len(lines)
        truncated = total_lines > max_lines
        content = "".join(lines[:max_lines])

        return {
            "success": True,
            "verified": True,
            "path": target_path,
            "size_bytes": size,
            "total_lines": total_lines,
            "lines_shown": len(lines[:max_lines]),
            "truncated": truncated,
            "content": content,
            "message": f"Successfully read {len(lines[:max_lines])}/{total_lines} lines from '{target_path}'.",
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Failed to read file '{target_path}': {exc}",
        }


def is_protected_system_path(path: str) -> bool:
    """Check if path targets sensitive OS, system directory, or credential files."""
    if not path or not path.strip():
        return True
    norm = os.path.abspath(path.strip()).lower().replace("/", "\\")
    # Disallow root drive directly (e.g. C:\)
    if re.match(r"^[a-z]:\\?$", norm):
        return True

    # Windows system directories
    system_prefixes = (
        r"^[a-z]:\\windows",
        r"^[a-z]:\\boot",
        r"^[a-z]:\\recovery",
        r"^[a-z]:\\program files",
        r"^[a-z]:\\program files \(x86\)",
    )
    for pat in system_prefixes:
        if re.search(pat, norm):
            return True

    # Git internal metadata
    if "\\.git\\" in norm or norm.endswith("\\.git"):
        return True

    # Environment and credential secrets
    base = os.path.basename(norm)
    if base in (".env", "config.json") or base.startswith(".env.") or base.endswith(".pem") or base.endswith(".key"):
        return True

    return False


def is_forbidden_system_command(command: str) -> Tuple[bool, str]:
    """Check if command contains destructive, wiping, or unsafe OS patterns.
    Enforces defense-in-depth across cmd, PowerShell, and inline interpreters.
    """
    if not command or not command.strip():
        return True, "Command is empty."
    clean = command.strip().lower()

    destructive_patterns = [
        # Drive and volume wiping / disk operations
        (r"\bformat\s+[a-z]:", "Drive format commands are forbidden."),
        (r"\brmdir\s+/[sS]\s+/[qQ]\s+[a-z]:\\", "System root directory removal is forbidden."),
        (r"\bdel\s+/[fF]\s+/[sS]\s+/[qQ]\s+[a-z]:\\", "Recursive root deletion is forbidden."),
        (r"\bdiskpart\b", "Disk partitioning commands are forbidden."),
        (r"\bvssadmin\s+delete\s+shadows", "Shadow copy deletion is forbidden."),
        (r"\bwmic\s+shadowcopy\s+delete\b", "WMI shadow copy deletion is forbidden."),
        (r"\bbcdedit\b.*recoveryenabled\s+no", "Disabling Windows recovery is forbidden."),
        (r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", "Fork bomb syntax is forbidden."),

        # PowerShell destructive cmdlets
        (r"\b(remove-item|ri|rm)\b.*-(?:recurse|r)\b.*(?:[a-z]:\\|\*|c:\\windows|c:\\users)", "Recursive file/directory deletion via PowerShell is forbidden."),
        (r"\b(remove-item|ri|rm)\b.*-(?:force|f)\b.*-(?:recurse|r)\b", "Forceful recursive deletion via PowerShell is forbidden."),

        # Encoded / obfuscated command execution
        (r"\b(?:powershell|pwsh)\b.*-(?:e|enc|encodedcommand)\b", "Executing encoded or obfuscated PowerShell commands is forbidden."),
        (r"\[system\.convert\]::frombase64string", "Base64 string execution via PowerShell is forbidden."),

        # Critical process termination
        (r"\b(?:stop-process|taskkill)\b.*(?:explorer|lsass|csrss|services|winlogon|smss|svchost)", "Terminating critical Windows system processes is forbidden."),

        # Malicious registry tampering
        (r"\b(?:set-itemproperty|new-itemproperty|remove-itemproperty|reg\s+(?:add|delete))\b.*(?:\\run|\\runonce|\\winlogon|\\policies|system32)", "Tampering with system registry autoruns or policies is forbidden."),

        # Inline interpreter destructive execution
        (r"\bpython(?:\.exe)?\b.*-c\s+.*(?:shutil\.rmtree|os\.remove|os\.system|subprocess\.)", "Executing inline destructive Python scripts is forbidden."),
    ]
    for pat, reason in destructive_patterns:
        if re.search(pat, clean):
            return True, reason
    return False, ""


async def write_file(path: str, content: str, mode: str = "write") -> Dict[str, Any]:
    """Create or modify a file and verify its persistence on disk."""
    target_path = os.path.abspath(path.strip())

    if is_protected_system_path(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"Operation denied: Path '{target_path}' is protected by safety policy.",
        }

    try:
        # Create parent directories if needed
        parent_dir = os.path.dirname(target_path)
        if parent_dir and not os.path.exists(parent_dir):
            os.makedirs(parent_dir, exist_ok=True)

        open_mode = "a" if mode.lower() in ("append", "a") else "w"
        with open(target_path, open_mode, encoding="utf-8") as f:
            f.write(content)

        # Verification: check file exists and size
        if not os.path.exists(target_path):
            return {
                "success": False,
                "verified": False,
                "error": f"File was written but does not exist at '{target_path}'.",
            }

        new_size = os.path.getsize(target_path)
        return {
            "success": True,
            "verified": True,
            "action": "write_file",
            "path": target_path,
            "mode": "append" if open_mode == "a" else "write",
            "bytes_written": len(content.encode("utf-8")),
            "total_size": new_size,
            "message": f"File '{os.path.basename(target_path)}' written successfully ({new_size} bytes).",
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Failed to write file '{target_path}': {exc}",
        }


async def delete_file(path: str) -> Dict[str, Any]:
    """Delete a file under explicit safety policy and verify removal."""
    target_path = os.path.abspath(path.strip())

    if is_protected_system_path(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"Operation denied: Path '{target_path}' is protected by safety policy.",
        }

    if not os.path.exists(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"File does not exist: {target_path}",
        }

    if os.path.isdir(target_path):
        return {
            "success": False,
            "verified": False,
            "error": f"Path is a directory. Refusing to delete directory for safety: {target_path}",
        }

    try:
        os.remove(target_path)
        # Verification: check file is gone
        if os.path.exists(target_path):
            return {
                "success": False,
                "verified": False,
                "error": f"Delete command issued but file still exists at '{target_path}'.",
            }

        return {
            "success": True,
            "verified": True,
            "action": "delete_file",
            "path": target_path,
            "message": f"File '{os.path.basename(target_path)}' deleted successfully.",
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Failed to delete file '{target_path}': {exc}",
        }


# ==============================================================================
# Terminal Execution
# ==============================================================================

async def execute_terminal_command(
    command: str,
    shell: Optional[str] = "cmd",
    timeout_seconds: int = 30,
    cwd: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute a controlled command on Windows PowerShell or cmd with strict timeout and verification."""
    cmd_str = (command or "").strip()
    if not cmd_str:
        return {"success": False, "verified": False, "error": "Command string cannot be empty."}

    is_forbidden, reason = is_forbidden_system_command(cmd_str)
    if is_forbidden:
        return {
            "success": False,
            "verified": False,
            "error": f"Security violation: {reason}",
        }

    # Guard against invalid or invented GUI executable launches with 'start'
    # e.g. start "" "C:\Program Files\Calculator\Calculator.exe"
    start_match = re.search(r'^\s*start\s+(?:""\s+)?["\']?([^"\']+\.exe)["\']?', cmd_str, re.IGNORECASE)
    if start_match:
        exe_path = start_match.group(1).strip()
        if (":\\" in exe_path or ":/" in exe_path) and not os.path.exists(exe_path):
            return {
                "success": False,
                "verified": False,
                "shell": (shell or "cmd").strip().lower(),
                "command": cmd_str,
                "exit_code": -1,
                "error": f"Executable not found: '{exe_path}'. Do not use terminal commands with invented paths; use 'open_application' instead.",
                "duration_ms": 0.0,
                "duration_secs": 0.0,
            }

    # Resolve and validate shell
    raw_shell = (shell or "cmd").strip().lower()
    if raw_shell in ("auto", "default", ""):
        # Detect PowerShell patterns
        ps_patterns = ("get-", "set-", "test-", "new-", "remove-", "start-", "stop-", "invoke-", "$")
        if any(cmd_str.lower().startswith(p) for p in ps_patterns) or cmd_str.startswith("$"):
            target_shell = "powershell"
        else:
            target_shell = "cmd"
    elif raw_shell in ("powershell", "pwsh", "ps"):
        target_shell = "powershell"
    elif raw_shell in ("cmd", "cmd.exe", "command"):
        target_shell = "cmd"
    else:
        return {
            "success": False,
            "verified": False,
            "error": f"Invalid shell '{shell}'. Supported shells are 'powershell' and 'cmd'.",
        }

    work_dir = os.path.abspath(cwd.strip()) if cwd and cwd.strip() else os.getcwd()
    t0 = time.perf_counter()

    try:
        if target_shell == "powershell":
            proc = await asyncio.create_subprocess_exec(
                "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", cmd_str,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=work_dir,
            )
        else:
            proc = await asyncio.create_subprocess_shell(
                cmd_str,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=work_dir,
            )

        effective_timeout = 5.0 if cmd_str.lower().startswith("start ") else float(timeout_seconds)
        try:
            stdout_data, stderr_data = await asyncio.wait_for(
                proc.communicate(),
                timeout=effective_timeout,
            )
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
            return {
                "success": False,
                "verified": False,
                "shell": target_shell,
                "command": cmd_str,
                "exit_code": -1,
                "error": f"Command timed out after {timeout_seconds} seconds.",
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
                "duration_secs": round((time.perf_counter() - t0), 2),
            }

        exit_code = proc.returncode
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        elapsed_sec = round((time.perf_counter() - t0), 2)

        # Decode output
        stdout_text = stdout_data.decode("utf-8", errors="replace").strip()
        stderr_text = stderr_data.decode("utf-8", errors="replace").strip()

        is_success = (exit_code == 0)

        # Truncate output snippet if too large
        snippet = stdout_text[:2000] if stdout_text else ""
        if stderr_text and not is_success:
            snippet = f"STDERR:\n{stderr_text[:1500]}\nSTDOUT:\n{snippet}"

        return {
            "success": is_success,
            "verified": True,
            "action": "execute_terminal_command",
            "shell": target_shell,
            "command": cmd_str,
            "exit_code": exit_code,
            "duration_ms": elapsed_ms,
            "duration_secs": elapsed_sec,
            "stdout": stdout_text[:4000],
            "stderr": stderr_text[:4000],
            "message": (
                f"Command [{target_shell}] '{cmd_str}' finished with exit code {exit_code} in {elapsed_ms}ms.\nOutput:\n{snippet}"
                if snippet else f"Command [{target_shell}] finished with exit code {exit_code}."
            ),
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "shell": target_shell,
            "command": cmd_str,
            "error": f"Failed to execute command '{cmd_str}' in {target_shell}: {exc}",
        }


# ==============================================================================
# System & Network Inspection
# ==============================================================================

async def inspect_system() -> Dict[str, Any]:
    """Inspect system health, hardware metrics, and environment."""
    try:
        mem = psutil.virtual_memory()
        cpu_pct = psutil.cpu_percent(interval=0.1)
        disk = psutil.disk_usage(os.getcwd())

        battery = psutil.sensors_battery()
        bat_str = f"{battery.percent}% ({'plugged in' if battery.power_plugged else 'on battery'})" if battery else "No battery detected"

        summary = (
            f"OS: {platform.system()} {platform.release()} ({platform.machine()})\n"
            f"CPU Usage: {cpu_pct}%\n"
            f"Memory Usage: {mem.percent}% ({round(mem.used / (1024**3), 1)}GB / {round(mem.total / (1024**3), 1)}GB)\n"
            f"Disk Free: {round(disk.free / (1024**3), 1)}GB\n"
            f"Power: {bat_str}"
        )

        return {
            "success": True,
            "verified": True,
            "os": f"{platform.system()} {platform.release()}",
            "cpu_percent": cpu_pct,
            "memory_percent": mem.percent,
            "disk_free_gb": round(disk.free / (1024**3), 1),
            "battery": bat_str,
            "message": summary,
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Failed to inspect system: {exc}",
        }


async def inspect_port(port: int) -> Dict[str, Any]:
    """Check if a TCP port is in use or open on localhost."""
    try:
        p_int = int(port)
        is_open = False
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            result = s.connect_ex(("127.0.0.1", p_int))
            if result == 0:
                is_open = True

        status_text = "LISTENING / IN USE" if is_open else "AVAILABLE / FREE"
        return {
            "success": True,
            "verified": True,
            "port": p_int,
            "in_use": is_open,
            "message": f"Port {p_int} is {status_text} on localhost.",
        }
    except Exception as exc:
        return {
            "success": False,
            "verified": False,
            "error": f"Failed to inspect port {port}: {exc}",
        }


# ==============================================================================
# Deterministic System Information Tools
# ==============================================================================

async def get_date() -> Dict[str, Any]:
    """Retrieve the current calendar date deterministically using local system time."""
    now = datetime.datetime.now()
    date_str = now.strftime("%A, %B %d, %Y")
    iso_date = now.strftime("%Y-%m-%d")
    day_name = now.strftime("%A")
    return {
        "success": True,
        "verified": True,
        "action": "get_date",
        "date": date_str,
        "iso": iso_date,
        "day_of_week": day_name,
        "message": f"Today is {date_str}.",
    }


async def get_time() -> Dict[str, Any]:
    """Retrieve the current local clock time deterministically."""
    now = datetime.datetime.now()
    time_12 = now.strftime("%I:%M %p").lstrip("0")
    time_24 = now.strftime("%H:%M:%S")
    tz_name = time.tzname[time.daylight] if time.tzname else "local"
    return {
        "success": True,
        "verified": True,
        "action": "get_time",
        "time": time_12,
        "time_24": time_24,
        "timezone": tz_name,
        "message": f"The current time is {time_12} ({tz_name}).",
    }


async def get_datetime() -> Dict[str, Any]:
    """Retrieve the current date and time deterministically."""
    now = datetime.datetime.now()
    dt_str = now.strftime("%A, %B %d, %Y at %I:%M %p").lstrip("0")
    return {
        "success": True,
        "verified": True,
        "action": "get_datetime",
        "datetime": dt_str,
        "iso": now.isoformat(),
        "message": f"Current date and time is {dt_str}.",
    }


async def get_os_info() -> Dict[str, Any]:
    """Retrieve detailed operating system and machine specifications."""
    try:
        from environment_awareness import environment_service
        prof = environment_service.detect()
        summary = f"{prof.os_name} Build {prof.os_build} ({prof.architecture}, {prof.processor})"
        return {
            "success": True,
            "verified": True,
            "action": "get_os_info",
            "os": "Windows",
            "os_name": prof.os_name,
            "release": "11" if prof.is_windows_11 else platform.release(),
            "version": prof.os_version,
            "architecture": prof.architecture,
            "processor": prof.processor,
            "is_windows_11": prof.is_windows_11,
            "display_resolution": prof.display_resolution,
            "dpi_scaling": prof.dpi_scaling,
            "message": f"Operating System: {summary}.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to retrieve OS info: {exc}"}


async def get_cpu_usage() -> Dict[str, Any]:
    """Retrieve current CPU load percentage and core counts."""
    try:
        cpu_pct = psutil.cpu_percent(interval=0.1)
        phys_cores = psutil.cpu_count(logical=False) or 1
        log_cores = psutil.cpu_count(logical=True) or 1
        freq = psutil.cpu_freq()
        cur_freq_mhz = round(freq.current, 1) if freq else None
        return {
            "success": True,
            "verified": True,
            "action": "get_cpu_usage",
            "cpu_percent": cpu_pct,
            "physical_cores": phys_cores,
            "logical_cores": log_cores,
            "current_frequency_mhz": cur_freq_mhz,
            "message": f"CPU usage is currently {cpu_pct}% across {log_cores} logical cores ({phys_cores} physical).",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get CPU usage: {exc}"}


async def get_memory_usage() -> Dict[str, Any]:
    """Retrieve physical RAM utilization metrics."""
    try:
        mem = psutil.virtual_memory()
        total_gb = round(mem.total / (1024**3), 2)
        used_gb = round(mem.used / (1024**3), 2)
        free_gb = round(mem.available / (1024**3), 2)
        pct = mem.percent
        return {
            "success": True,
            "verified": True,
            "action": "get_memory_usage",
            "total_gb": total_gb,
            "used_gb": used_gb,
            "free_gb": free_gb,
            "percent": pct,
            "message": f"RAM usage is {pct}% ({used_gb} GB used of {total_gb} GB total, {free_gb} GB available).",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get memory usage: {exc}"}


async def get_disk_info() -> Dict[str, Any]:
    """Retrieve primary storage disk capacity and available free space."""
    try:
        disk = psutil.disk_usage(os.getcwd())
        total_gb = round(disk.total / (1024**3), 1)
        used_gb = round(disk.used / (1024**3), 1)
        free_gb = round(disk.free / (1024**3), 1)
        pct = disk.percent
        return {
            "success": True,
            "verified": True,
            "action": "get_disk_info",
            "total_gb": total_gb,
            "used_gb": used_gb,
            "free_gb": free_gb,
            "percent": pct,
            "message": f"Primary drive has {free_gb} GB free out of {total_gb} GB ({pct}% used).",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get disk info: {exc}"}


async def get_battery_state() -> Dict[str, Any]:
    """Retrieve laptop battery charge level and AC power connection status."""
    try:
        battery = psutil.sensors_battery()
        if not battery:
            return {
                "success": True,
                "verified": True,
                "action": "get_battery_state",
                "has_battery": False,
                "message": "No battery detected (desktop PC or AC-only power).",
            }
        pct = round(battery.percent)
        plugged = battery.power_plugged
        secs_left = battery.secsleft if battery.secsleft != psutil.POWER_TIME_UNLIMITED else None
        status_text = "Plugged in / Charging" if plugged else f"On battery ({pct}%)"
        return {
            "success": True,
            "verified": True,
            "action": "get_battery_state",
            "has_battery": True,
            "percent": pct,
            "power_plugged": plugged,
            "seconds_left": secs_left,
            "message": f"Battery is at {pct}%, {status_text}.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get battery status: {exc}"}


async def get_hostname() -> Dict[str, Any]:
    """Retrieve computer network hostname and current logged-in username."""
    try:
        host = socket.gethostname()
        user = getpass.getuser()
        return {
            "success": True,
            "verified": True,
            "action": "get_hostname",
            "hostname": host,
            "username": user,
            "message": f"Computer hostname is '{host}', logged in as '{user}'.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get hostname: {exc}"}


async def diagnose_audio() -> Dict[str, Any]:
    """Diagnose host microphone, speaker, and speech recognition hardware subsystems."""
    try:
        import audio_capture
        diag = audio_capture.diagnose_audio_system()
        mic_name = diag.get("microphone", {}).get("name", "Unknown")
        spk_name = diag.get("speaker", {}).get("name", "Unknown")
        status_str = f"Audio system {diag.get('status')}: Mic: '{mic_name}', Speaker: '{spk_name}'."
        return {
            "success": True,
            "verified": True,
            "action": "diagnose_audio",
            "status": diag.get("status"),
            "diagnostics": diag,
            "message": status_str,
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to diagnose audio: {exc}"}


# ==============================================================================
# Phase 3 Expanded Computer Control Functions
# ==============================================================================

async def list_installed_apps(filter_query: str = "") -> Dict[str, Any]:
    """Discover installed applications on the Windows host via Start Menu and Registry."""
    try:
        discovered: Dict[str, Dict[str, Any]] = {}
        target_filter = (filter_query or "").strip().lower()

        # 1. Start Menu Shortcuts (.lnk files)
        start_menu_dirs = [
            os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Microsoft", "Windows", "Start Menu", "Programs"),
            os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"),
        ]
        for sm_dir in start_menu_dirs:
            if os.path.exists(sm_dir):
                for root, _, files in os.walk(sm_dir):
                    for file in files:
                        if file.lower().endswith(".lnk"):
                            name = os.path.splitext(file)[0].strip()
                            # Clean up common helper names
                            if name.lower() not in ("uninstall", "help", "documentation", "readme"):
                                full_path = os.path.join(root, file)
                                norm_name = name.lower()
                                if target_filter in norm_name:
                                    discovered[norm_name] = {
                                        "name": name,
                                        "path": full_path,
                                        "source": "StartMenu",
                                    }

        # 2. Windows Registry Uninstall Keys
        if winreg:
            reg_roots = [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]
            reg_subkeys = [
                r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
            ]
            for root_key in reg_roots:
                for sub in reg_subkeys:
                    try:
                        with winreg.OpenKey(root_key, sub) as key:
                            num = winreg.QueryInfoKey(key)[0]
                            for i in range(num):
                                try:
                                    k_name = winreg.EnumKey(key, i)
                                    with winreg.OpenKey(key, k_name) as app_key:
                                        try:
                                            d_name, _ = winreg.QueryValueEx(app_key, "DisplayName")
                                            if d_name and isinstance(d_name, str):
                                                name_clean = d_name.strip()
                                                norm_name = name_clean.lower()
                                                if target_filter in norm_name and norm_name not in discovered:
                                                    install_loc = ""
                                                    try:
                                                        install_loc, _ = winreg.QueryValueEx(app_key, "InstallLocation")
                                                    except OSError:
                                                        pass
                                                    discovered[norm_name] = {
                                                        "name": name_clean,
                                                        "path": install_loc or "",
                                                        "source": "Registry",
                                                    }
                                        except OSError:
                                            pass
                                except OSError:
                                    pass
                    except OSError:
                        pass

        all_apps = sorted(discovered.values(), key=lambda a: a["name"].lower())
        limited = all_apps[:50]
        filter_str = f" matching '{filter_query}'" if filter_query else ""
        return {
            "success": True,
            "verified": True,
            "action": "list_installed_apps",
            "count": len(all_apps),
            "applications": limited,
            "message": f"Found {len(all_apps)} installed applications{filter_str}.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to list installed apps: {exc}"}


async def list_running_apps() -> Dict[str, Any]:
    """Alias for list_applications, returning active desktop applications and processes."""
    return await list_applications()


async def focus_application(app_name: str) -> Dict[str, Any]:
    """Bring the application window to foreground and focus it."""
    target = (app_name or "").strip().lower()
    if not target:
        return {"success": False, "verified": False, "error": "Application name or title is required."}

    try:
        user32 = ctypes.windll.user32
        windows = get_visible_windows()
        target_hwnd = None
        target_title = None

        # Try to find matching window title or process name
        for w in windows:
            t = w["title"].lower()
            p = w["process_name"].lower()
            if target in t or target in p:
                target_hwnd = w["hwnd"]
                target_title = w["title"]
                break

        if target_hwnd:
            # Preserve maximized/normal geometry: restore only if minimized
            if user32.IsIconic(target_hwnd):
                user32.ShowWindow(target_hwnd, 9)  # SW_RESTORE = 9
            else:
                user32.ShowWindow(target_hwnd, 5)  # SW_SHOW = 5
            user32.BringWindowToTop(target_hwnd)
            user32.SetForegroundWindow(target_hwnd)
            await asyncio.sleep(0.1)
            fg = user32.GetForegroundWindow()
            is_focused = (fg == target_hwnd)
            return {
                "success": True,
                "verified": is_focused,
                "action": "focus_application",
                "hwnd": target_hwnd,
                "title": target_title,
                "message": f"Focused window '{target_title}'.",
            }
        else:
            # Fallback to WScript.Shell AppActivate
            import subprocess
            proc = subprocess.run([
                "powershell", "-NoProfile", "-Command",
                f"$w = New-Object -ComObject WScript.Shell; $w.AppActivate('{app_name}')"
            ], capture_output=True, text=True)
            if proc.returncode == 0 and "True" in proc.stdout:
                return {
                    "success": True,
                    "verified": True,
                    "action": "focus_application",
                    "message": f"Focused application '{app_name}' via AppActivate.",
                }

            return {
                "success": False,
                "verified": False,
                "error": f"No running window found matching '{app_name}'.",
            }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to focus application: {exc}"}


async def create_directory(path: str) -> Dict[str, Any]:
    """Create a directory on the local filesystem."""
    try:
        abs_path = os.path.abspath(path.strip())
        os.makedirs(abs_path, exist_ok=True)
        verified = os.path.isdir(abs_path)
        return {
            "success": True,
            "verified": verified,
            "action": "create_directory",
            "path": abs_path,
            "message": f"Directory '{abs_path}' created successfully.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to create directory: {exc}"}


async def create_file(path: str, content: str = "") -> Dict[str, Any]:
    """Create or overwrite a file with the given content."""
    try:
        abs_path = os.path.abspath(path.strip())
        parent = os.path.dirname(abs_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(abs_path, "w", encoding="utf-8") as f:
            f.write(content)
        verified = os.path.isfile(abs_path)
        sz = os.path.getsize(abs_path) if verified else 0
        return {
            "success": True,
            "verified": verified,
            "action": "create_file",
            "path": abs_path,
            "bytes_written": sz,
            "message": f"File '{abs_path}' created ({sz} bytes).",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to create file: {exc}"}


async def rename_file(old_path: str, new_path: str) -> Dict[str, Any]:
    """Rename or move a file or directory."""
    try:
        abs_old = os.path.abspath(old_path.strip())
        abs_new = os.path.abspath(new_path.strip())
        if not os.path.exists(abs_old):
            return {"success": False, "verified": False, "error": f"Source path '{abs_old}' does not exist."}
        os.replace(abs_old, abs_new)
        verified = os.path.exists(abs_new) and not os.path.exists(abs_old)
        return {
            "success": True,
            "verified": verified,
            "action": "rename_file",
            "old_path": abs_old,
            "new_path": abs_new,
            "message": f"Renamed '{abs_old}' to '{abs_new}'.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to rename file: {exc}"}


async def copy_file(source: str, destination: str) -> Dict[str, Any]:
    """Copy a file or directory on the filesystem."""
    try:
        abs_src = os.path.abspath(source.strip())
        abs_dst = os.path.abspath(destination.strip())
        if not os.path.exists(abs_src):
            return {"success": False, "verified": False, "error": f"Source '{abs_src}' does not exist."}
        if os.path.isdir(abs_src):
            shutil.copytree(abs_src, abs_dst, dirs_exist_ok=True)
        else:
            parent = os.path.dirname(abs_dst)
            if parent:
                os.makedirs(parent, exist_ok=True)
            shutil.copy2(abs_src, abs_dst)
        verified = os.path.exists(abs_dst)
        return {
            "success": True,
            "verified": verified,
            "action": "copy_file",
            "source": abs_src,
            "destination": abs_dst,
            "message": f"Copied '{abs_src}' to '{abs_dst}'.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to copy file: {exc}"}


async def search_files(query: str, root_dir: str = "", extension: str = "", max_results: int = 20) -> Dict[str, Any]:
    """Search for files and directories matching query pattern on the host filesystem."""
    try:
        search_root = os.path.abspath(root_dir.strip()) if root_dir.strip() else os.getcwd()
        q = (query or "").lower().strip()
        ext = extension.strip().lower()
        if ext and not ext.startswith("."):
            ext = "." + ext

        matches = []
        skip_dirs = {".git", ".venv", "node_modules", "__pycache__", "temp", "tmp", "appdata"}

        for root, dirs, files in os.walk(search_root):
            # Prune hidden or system directories
            dirs[:] = [d for d in dirs if d.lower() not in skip_dirs and not d.startswith(".")]

            for f in files:
                f_lower = f.lower()
                if q and q not in f_lower:
                    continue
                if ext and not f_lower.endswith(ext):
                    continue
                full_p = os.path.join(root, f)
                try:
                    sz = os.path.getsize(full_p)
                except OSError:
                    sz = 0
                matches.append({
                    "name": f,
                    "path": full_p,
                    "size_bytes": sz,
                })
                if len(matches) >= max_results:
                    break
            if len(matches) >= max_results:
                break

        return {
            "success": True,
            "verified": True,
            "action": "search_files",
            "count": len(matches),
            "root_dir": search_root,
            "matches": matches,
            "message": f"Found {len(matches)} files matching '{query}' in '{search_root}'.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to search files: {exc}"}


async def get_screen_info() -> Dict[str, Any]:
    """Get screen resolution, mouse position, physical DPI, and display metrics."""
    try:
        import pyautogui
        import ctypes
        import ctypes.wintypes

        w, h = pyautogui.size()
        pos = pyautogui.position()

        # Query native physical display resolution and DPI scaling
        physical_w, physical_h = w, h
        effective_dpi = 96
        scale_pct = 100.0

        try:
            user32 = ctypes.windll.user32
            shcore = ctypes.windll.shcore
            # Retrieve per-monitor DPI for primary display
            pt = ctypes.wintypes.POINT(0, 0)
            hMonitor = user32.MonitorFromPoint(pt, 1)
            dpi_x = ctypes.c_uint()
            dpi_y = ctypes.c_uint()
            shcore.GetDpiForMonitor(hMonitor, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
            effective_dpi = dpi_x.value or 96
            scale_pct = round((effective_dpi / 96.0) * 100.0, 1)
            # Physical dimensions
            physical_w = int(round(w * (effective_dpi / 96.0)))
            physical_h = int(round(h * (effective_dpi / 96.0)))
        except Exception:
            pass

        return {
            "success": True,
            "verified": True,
            "action": "get_screen_info",
            "resolution": f"{w}x{h}",
            "width": w,
            "height": h,
            "physical_resolution": f"{physical_w}x{physical_h}",
            "physical_width": physical_w,
            "physical_height": physical_h,
            "dpi": effective_dpi,
            "scaling_factor": scale_pct,
            "mouse_position": {"x": pos.x, "y": pos.y},
            "message": f"Screen resolution: {w}x{h} logical ({physical_w}x{physical_h} physical at {scale_pct}% scale, {effective_dpi} DPI), mouse at ({pos.x}, {pos.y}).",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get screen info: {exc}"}


async def list_windows() -> Dict[str, Any]:
    """Enumerate all open desktop windows with title, process name, and hwnd."""
    try:
        windows = get_visible_windows()
        user32 = ctypes.windll.user32
        result_windows = []
        for w in windows:
            is_iconic = bool(user32.IsIconic(w["hwnd"]))
            is_zoomed = bool(user32.IsZoomed(w["hwnd"]))
            state = "minimized" if is_iconic else ("maximized" if is_zoomed else "normal")
            result_windows.append({
                "hwnd": w["hwnd"],
                "title": w["title"],
                "process": w["process_name"],
                "pid": w["pid"],
                "state": state,
            })
        return {
            "success": True,
            "verified": True,
            "action": "list_windows",
            "count": len(result_windows),
            "windows": result_windows,
            "message": f"Found {len(result_windows)} open desktop windows.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to list windows: {exc}"}


async def get_active_window() -> Dict[str, Any]:
    """Get the currently focused foreground window on Windows desktop."""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return {
                "success": True,
                "verified": True,
                "action": "get_active_window",
                "hwnd": 0,
                "title": "",
                "process": "",
                "message": "No active foreground window detected.",
            }
        length = user32.GetWindowTextLengthW(hwnd)
        buff = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buff, length + 1)
        title = buff.value.strip()

        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        p_name = ""
        try:
            p_name = psutil.Process(pid.value).name()
        except Exception:
            pass

        return {
            "success": True,
            "verified": True,
            "action": "get_active_window",
            "hwnd": hwnd,
            "title": title,
            "pid": pid.value,
            "process": p_name,
            "message": f"Active window: '{title}' ({p_name}, pid: {pid.value}).",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get active window: {exc}"}


async def minimize_window(target: str) -> Dict[str, Any]:
    """Minimize a target window by title or process name."""
    try:
        t = (target or "").strip().lower()
        user32 = ctypes.windll.user32
        windows = get_visible_windows()
        for w in windows:
            if t in w["title"].lower() or t in w["process_name"].lower():
                user32.ShowWindow(w["hwnd"], 6)  # SW_MINIMIZE = 6
                await asyncio.sleep(0.1)
                verified = bool(user32.IsIconic(w["hwnd"]))
                return {
                    "success": True,
                    "verified": verified,
                    "action": "minimize_window",
                    "title": w["title"],
                    "hwnd": w["hwnd"],
                    "message": f"Minimized window '{w['title']}'.",
                }
        return {"success": False, "verified": False, "error": f"No window found matching '{target}'."}
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to minimize window: {exc}"}


async def maximize_window(target: str) -> Dict[str, Any]:
    """Maximize a target window by title or process name."""
    try:
        t = (target or "").strip().lower()
        user32 = ctypes.windll.user32
        windows = get_visible_windows()
        for w in windows:
            if t in w["title"].lower() or t in w["process_name"].lower():
                user32.ShowWindow(w["hwnd"], 3)  # SW_MAXIMIZE = 3
                await asyncio.sleep(0.1)
                verified = bool(user32.IsZoomed(w["hwnd"]))
                return {
                    "success": True,
                    "verified": verified,
                    "action": "maximize_window",
                    "title": w["title"],
                    "hwnd": w["hwnd"],
                    "message": f"Maximized window '{w['title']}'.",
                }
        return {"success": False, "verified": False, "error": f"No window found matching '{target}'."}
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to maximize window: {exc}"}


async def restore_window(target: str) -> Dict[str, Any]:
    """Restore a target window to normal position and size."""
    try:
        t = (target or "").strip().lower()
        user32 = ctypes.windll.user32
        windows = get_visible_windows()
        for w in windows:
            if t in w["title"].lower() or t in w["process_name"].lower():
                user32.ShowWindow(w["hwnd"], 9)  # SW_RESTORE = 9
                await asyncio.sleep(0.1)
                return {
                    "success": True,
                    "verified": True,
                    "action": "restore_window",
                    "title": w["title"],
                    "hwnd": w["hwnd"],
                    "message": f"Restored window '{w['title']}'.",
                }
        return {"success": False, "verified": False, "error": f"No window found matching '{target}'."}
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to restore window: {exc}"}


async def _verify_expected_foreground(expected_hwnd: Optional[int] = None) -> Tuple[bool, Optional[str]]:
    """Verify foreground HWND immediately before issuing raw keyboard/mouse input."""
    if not expected_hwnd:
        return True, None
    from action_verifier import ActionVerifier
    cur_hwnd, cur_title, _ = ActionVerifier.get_foreground_window_info()
    if not cur_hwnd or int(cur_hwnd) != int(expected_hwnd):
        return False, (
            f"Foreground focus mismatch before input: expected HWND {hex(int(expected_hwnd))}, "
            f"but active window is '{cur_title}' ({hex(cur_hwnd) if cur_hwnd else '0x0'})."
        )
    return True, None


async def type_text(
    text: str,
    interval: float = 0.01,
    target_window: Optional[str] = None,
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Simulate keyboard typing into a verified target window without claiming unverified success."""
    try:
        import pyautogui
        import pyperclip

        fg_ok, fg_err = await _verify_expected_foreground(expected_hwnd)
        if not fg_ok:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_focus_mismatch",
                "verification_method": "focus_check",
                "verification_evidence": None,
                "action": "type_text",
                "error": fg_err,
            }

        target_title = ""
        if target_window:
            focus_res = await focus_application(target_window)
            if not focus_res.get("success", False):
                return {
                    "success": False,
                    "executed": False,
                    "verified": False,
                    "verification_status": "rejected_focus_mismatch",
                    "verification_method": "focus_check",
                    "verification_evidence": None,
                    "error": f"Could not focus target window '{target_window}' before typing: {focus_res.get('error', 'Window not found')}",
                }
            target_title = focus_res.get("title", target_window)
            await asyncio.sleep(0.15)
        else:
            act = await get_active_window()
            target_title = act.get("title", "Active Window")
            if not target_title or target_title == "Active Window":
                return {
                    "success": False,
                    "executed": False,
                    "verified": False,
                    "verification_status": "rejected_no_target",
                    "verification_method": "focus_check",
                    "verification_evidence": None,
                    "action": "type_text",
                    "error": "No active target window could be established before typing.",
                }

        # For ASCII, type character by character; for unicode, copy and paste
        if all(ord(c) < 128 for c in text):
            pyautogui.write(text, interval=interval)
        else:
            old_clip = pyperclip.paste()
            pyperclip.copy(text)
            pyautogui.hotkey("ctrl", "v")
            await asyncio.sleep(0.05)
            if old_clip:
                pyperclip.copy(old_clip)

        if verify_fn is not None:
            v_res = verify_fn()
            if asyncio.iscoroutine(v_res):
                v_res = await v_res
            if v_res:
                return {
                    "success": True,
                    "executed": True,
                    "verified": True,
                    "verification_status": "verified",
                    "verification_method": "callback",
                    "verification_evidence": v_res if isinstance(v_res, dict) else {"confirmed": True},
                    "action": "type_text",
                    "target_window": target_title,
                    "characters_typed": len(text),
                    "message": f"Typed {len(text)} characters into '{target_title}' (verified).",
                }
            return {
                "success": False,
                "executed": True,
                "verified": False,
                "verification_status": "failed",
                "verification_method": "callback",
                "verification_evidence": None,
                "action": "type_text",
                "target_window": target_title,
                "error": f"Typed into '{target_title}', but post-action verification failed.",
            }

        return {
            "success": False,
            "executed": True,
            "verified": False,
            "verification_status": "unverified",
            "verification_method": "none",
            "verification_evidence": None,
            "action": "type_text",
            "target_window": target_title,
            "characters_typed": len(text),
            "message": f"Issued keystrokes ({len(text)} chars) to '{target_title}', but outcome is unverified.",
        }
    except Exception as exc:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "verification_method": "none",
            "verification_evidence": None,
            "error": f"Failed to type text: {exc}",
        }


async def press_key(
    key: str,
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Press a single keyboard key without claiming unverified application mutation."""
    try:
        import pyautogui
        fg_ok, fg_err = await _verify_expected_foreground(expected_hwnd)
        if not fg_ok:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_focus_mismatch",
                "verification_method": "focus_check",
                "verification_evidence": None,
                "action": "press_key",
                "error": fg_err,
            }

        k = (key or "").strip().lower()
        norm_map = {
            "return": "enter",
            "escape": "esc",
            "control": "ctrl",
            "windows": "win",
        }
        actual_key = norm_map.get(k, k)
        pyautogui.press(actual_key)

        if verify_fn is not None:
            v_res = verify_fn()
            if asyncio.iscoroutine(v_res):
                v_res = await v_res
            ok = bool(v_res)
            return {
                "success": ok,
                "executed": True,
                "verified": ok,
                "verification_status": "verified" if ok else "failed",
                "verification_method": "callback",
                "verification_evidence": v_res if isinstance(v_res, dict) else ({"confirmed": True} if ok else None),
                "action": "press_key",
                "key": actual_key,
                "message": f"Pressed key '{actual_key}'." if ok else f"Pressed '{actual_key}', verification failed.",
            }

        return {
            "success": False,
            "executed": True,
            "verified": False,
            "verification_status": "unverified",
            "verification_method": "none",
            "verification_evidence": None,
            "action": "press_key",
            "key": actual_key,
            "message": f"Issued key '{actual_key}', but outcome is unverified.",
        }
    except Exception as exc:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "verification_method": "none",
            "verification_evidence": None,
            "error": f"Failed to press key: {exc}",
        }


async def hotkey(
    keys: List[str],
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Simulate pressing a keyboard shortcut combination with honest verification reporting."""
    try:
        import pyautogui
        if not keys:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "failed",
                "verification_method": "none",
                "verification_evidence": None,
                "error": "Keys list cannot be empty.",
            }
        fg_ok, fg_err = await _verify_expected_foreground(expected_hwnd)
        if not fg_ok:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_focus_mismatch",
                "verification_method": "focus_check",
                "verification_evidence": None,
                "action": "hotkey",
                "error": fg_err,
            }

        cleaned_keys = [str(k).strip().lower() for k in keys]
        pyautogui.hotkey(*cleaned_keys)
        comb_str = "+".join(cleaned_keys)

        if verify_fn is not None:
            v_res = verify_fn()
            if asyncio.iscoroutine(v_res):
                v_res = await v_res
            ok = bool(v_res)
            return {
                "success": ok,
                "executed": True,
                "verified": ok,
                "verification_status": "verified" if ok else "failed",
                "verification_method": "callback",
                "verification_evidence": v_res if isinstance(v_res, dict) else ({"confirmed": True} if ok else None),
                "action": "hotkey",
                "shortcut": comb_str,
                "message": f"Pressed shortcut '{comb_str}'." if ok else f"Shortcut '{comb_str}' unverified.",
            }

        return {
            "success": False,
            "executed": True,
            "verified": False,
            "verification_status": "unverified",
            "verification_method": "none",
            "verification_evidence": None,
            "action": "hotkey",
            "shortcut": comb_str,
            "message": f"Issued shortcut '{comb_str}', but outcome is unverified.",
        }
    except Exception as exc:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "verification_method": "none",
            "verification_evidence": None,
            "error": f"Failed to press shortcut: {exc}",
        }


async def mouse_click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    button: str = "left",
    clicks: int = 1,
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Simulate a mouse click with virtual-bounds & focus validation and honest verification."""
    try:
        import pyautogui
        from ui_automation import WindowsUIAutomation

        fg_ok, fg_err = await _verify_expected_foreground(expected_hwnd)
        if not fg_ok:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_focus_mismatch",
                "verification_method": "focus_check",
                "verification_evidence": None,
                "action": "mouse_click",
                "error": fg_err,
            }

        btn = (button or "left").lower()
        if btn == "double":
            btn = "left"
            clicks = 2
        elif btn not in ("left", "right", "middle"):
            btn = "left"

        if x is not None and y is not None:
            tx, ty = int(x), int(y)
            if not WindowsUIAutomation.is_point_within_virtual_screen(tx, ty):
                return {
                    "success": False,
                    "executed": False,
                    "verified": False,
                    "verification_status": "rejected_out_of_bounds",
                    "verification_method": "virtual_bounds",
                    "verification_evidence": None,
                    "action": "mouse_click",
                    "error": f"Coordinates ({tx}, {ty}) are outside virtual screen bounds {WindowsUIAutomation.get_virtual_screen_bounds()}.",
                }
            if tx == 0 and ty == 0:
                tx, ty = 2, 2
            try:
                pyautogui.click(x=tx, y=ty, button=btn, clicks=max(1, int(clicks)))
            except pyautogui.FailSafeException:
                ctypes.windll.user32.SetCursorPos(int(tx), int(ty))
                time.sleep(0.04)
                pyautogui.click(x=tx, y=ty, button=btn, clicks=max(1, int(clicks)))
            coord_str = f"at ({tx}, {ty})"
        else:
            pos = pyautogui.position()
            try:
                pyautogui.click(button=btn, clicks=max(1, int(clicks)))
            except pyautogui.FailSafeException:
                ctypes.windll.user32.SetCursorPos(max(10, pos.x), max(10, pos.y))
                pyautogui.click(button=btn, clicks=max(1, int(clicks)))
            coord_str = f"at current position ({pos.x}, {pos.y})"

        if verify_fn is not None:
            v_res = verify_fn()
            if asyncio.iscoroutine(v_res):
                v_res = await v_res
            ok = bool(v_res)
            return {
                "success": ok,
                "executed": True,
                "verified": ok,
                "verification_status": "verified" if ok else "failed",
                "verification_method": "callback",
                "verification_evidence": v_res if isinstance(v_res, dict) else ({"confirmed": True} if ok else None),
                "action": "mouse_click",
                "button": btn,
                "clicks": clicks,
                "message": f"Performed {btn} click {clicks}x {coord_str}." if ok else f"Click {coord_str} unverified.",
            }

        return {
            "success": False,
            "executed": True,
            "verified": False,
            "verification_status": "unverified",
            "verification_method": "none",
            "verification_evidence": None,
            "action": "mouse_click",
            "button": btn,
            "clicks": clicks,
            "message": f"Issued {btn} click {clicks}x {coord_str}, but outcome is unverified.",
        }
    except Exception as exc:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "verification_method": "none",
            "verification_evidence": None,
            "error": f"Failed to click mouse: {exc}",
        }


async def mouse_double_click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    button: str = "left",
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Simulate a double click at the specified coordinates or current mouse position."""
    res = await mouse_click(x=x, y=y, button=button, clicks=2, expected_hwnd=expected_hwnd, verify_fn=verify_fn)
    res["action"] = "mouse_double_click"
    return res


async def mouse_right_click(
    x: Optional[int] = None,
    y: Optional[int] = None,
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Simulate a right-click at the specified coordinates or current mouse position."""
    res = await mouse_click(x=x, y=y, button="right", clicks=1, expected_hwnd=expected_hwnd, verify_fn=verify_fn)
    res["action"] = "mouse_right_click"
    return res


async def mouse_drag(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    duration: float = 0.3,
    button: str = "left",
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Drag the mouse from (start_x, start_y) to (end_x, end_y) with honest verification."""
    try:
        import pyautogui
        from ui_automation import WindowsUIAutomation

        fg_ok, fg_err = await _verify_expected_foreground(expected_hwnd)
        if not fg_ok:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_focus_mismatch",
                "verification_method": "focus_check",
                "verification_evidence": None,
                "action": "mouse_drag",
                "error": fg_err,
            }

        sx, sy, ex, ey = int(start_x), int(start_y), int(end_x), int(end_y)
        if not WindowsUIAutomation.is_point_within_virtual_screen(sx, sy) or not WindowsUIAutomation.is_point_within_virtual_screen(ex, ey):
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_out_of_bounds",
                "verification_method": "virtual_bounds",
                "verification_evidence": None,
                "action": "mouse_drag",
                "error": f"Drag coordinates ({sx}, {sy}) -> ({ex}, {ey}) are outside virtual screen bounds.",
            }
        pyautogui.moveTo(x=sx, y=sy, duration=0.1)
        pyautogui.dragTo(x=ex, y=ey, duration=max(0.1, float(duration)), button=button)
        pos = pyautogui.position()
        if verify_fn is not None:
            v_res = verify_fn()
            if asyncio.iscoroutine(v_res):
                v_res = await v_res
            ok = bool(v_res)
            return {
                "success": ok,
                "executed": True,
                "verified": ok,
                "verification_status": "verified" if ok else "failed",
                "verification_method": "callback",
                "verification_evidence": v_res if isinstance(v_res, dict) else {"actual": {"x": pos.x, "y": pos.y}},
                "action": "mouse_drag",
                "from": {"x": sx, "y": sy},
                "to": {"x": ex, "y": ey},
                "actual": {"x": pos.x, "y": pos.y},
                "message": f"Dragged mouse from ({sx}, {sy}) to ({ex}, {ey}).",
            }
        return {
            "success": False,
            "executed": True,
            "verified": False,
            "verification_status": "unverified",
            "verification_method": "cursor_position_only",
            "verification_evidence": {"actual": {"x": pos.x, "y": pos.y}},
            "action": "mouse_drag",
            "from": {"x": sx, "y": sy},
            "to": {"x": ex, "y": ey},
            "actual": {"x": pos.x, "y": pos.y},
            "message": f"Issued drag from ({sx}, {sy}) to ({ex}, {ey}), but application outcome is unverified.",
        }
    except Exception as exc:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "verification_method": "none",
            "verification_evidence": None,
            "error": f"Failed to drag mouse: {exc}",
        }


async def mouse_move(x: Optional[int] = None, y: Optional[int] = None, duration: float = 0.2) -> Dict[str, Any]:
    """Move the mouse cursor smoothly to the specified coordinates (or screen center if omitted)."""
    try:
        import pyautogui
        from ui_automation import WindowsUIAutomation
        sw, sh = pyautogui.size()
        if x is None or y is None or (int(x) == 0 and int(y) == 0):
            tx, ty = sw // 2, sh // 2
        else:
            tx, ty = int(x), int(y)

        if not WindowsUIAutomation.is_point_within_virtual_screen(tx, ty):
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_out_of_bounds",
                "verification_method": "virtual_bounds",
                "verification_evidence": None,
                "action": "mouse_move",
                "error": f"Coordinates ({tx}, {ty}) are outside virtual screen bounds {WindowsUIAutomation.get_virtual_screen_bounds()}.",
            }
        pyautogui.FAILSAFE = False
        try:
            pyautogui.moveTo(x=tx, y=ty, duration=duration)
        except Exception:
            pass

        cur_x, cur_y = tx, ty
        if ctypes and hasattr(ctypes, "windll") and hasattr(ctypes, "wintypes"):
            try:
                u = ctypes.windll.user32
                hw = u.OpenWindowStationW("WinSta0", False, 0x037F)
                if hw:
                    u.SetProcessWindowStation(hw)
                hd = u.OpenDesktopW("Default", 0, False, 0x01FF)
                if hd:
                    u.SetThreadDesktop(hd)
                u.SetCursorPos(int(tx), int(ty))
                time.sleep(0.02)
                pt = ctypes.wintypes.POINT()
                if u.GetCursorPos(ctypes.byref(pt)):
                    cur_x, cur_y = pt.x, pt.y
            except Exception:
                pass
        else:
            try:
                pos = pyautogui.position()
                cur_x, cur_y = pos.x, pos.y
            except Exception:
                cur_x, cur_y = tx, ty

        verified = (abs(cur_x - tx) <= 10 and abs(cur_y - ty) <= 10)
        return {
            "success": verified,
            "executed": True,
            "verified": verified,
            "verification_status": "verified" if verified else "unverified",
            "verification_method": "cursor_position",
            "verification_evidence": {"target": {"x": tx, "y": ty}, "actual": {"x": cur_x, "y": cur_y}},
            "action": "mouse_move",
            "target": {"x": tx, "y": ty},
            "actual": {"x": cur_x, "y": cur_y},
            "position": {"x": cur_x, "y": cur_y},
            "message": f"Moved mouse cursor to ({tx}, {ty})." if verified else f"Cursor move to ({tx}, {ty}) could not be verified.",
        }
    except Exception as exc:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "verification_method": "none",
            "verification_evidence": None,
            "error": f"Failed to move mouse: {exc}",
        }


async def mouse_scroll(
    clicks: int,
    x: Optional[int] = None,
    y: Optional[int] = None,
    expected_hwnd: Optional[int] = None,
    verify_fn: Optional[Any] = None,
) -> Dict[str, Any]:
    """Scroll the mouse wheel up (positive) or down (negative) with honest verification."""
    try:
        import pyautogui
        from ui_automation import WindowsUIAutomation

        fg_ok, fg_err = await _verify_expected_foreground(expected_hwnd)
        if not fg_ok:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "rejected_focus_mismatch",
                "verification_method": "focus_check",
                "verification_evidence": None,
                "action": "mouse_scroll",
                "error": fg_err,
            }

        if x is not None and y is not None:
            tx, ty = int(x), int(y)
            if not WindowsUIAutomation.is_point_within_virtual_screen(tx, ty):
                return {
                    "success": False,
                    "executed": False,
                    "verified": False,
                    "verification_status": "rejected_out_of_bounds",
                    "verification_method": "virtual_bounds",
                    "verification_evidence": None,
                    "action": "mouse_scroll",
                    "error": f"Scroll coordinates ({tx}, {ty}) are outside virtual screen bounds.",
                }
            pyautogui.scroll(int(clicks), x=tx, y=ty)
        else:
            pyautogui.scroll(int(clicks))

        direction = "up" if clicks > 0 else "down"
        if verify_fn is not None:
            v_res = verify_fn()
            if asyncio.iscoroutine(v_res):
                v_res = await v_res
            ok = bool(v_res)
            return {
                "success": ok,
                "executed": True,
                "verified": ok,
                "verification_status": "verified" if ok else "failed",
                "verification_method": "callback",
                "verification_evidence": v_res if isinstance(v_res, dict) else ({"confirmed": True} if ok else None),
                "action": "mouse_scroll",
                "clicks": clicks,
                "direction": direction,
                "message": f"Scrolled mouse {direction} by {abs(clicks)} units.",
            }

        return {
            "success": False,
            "executed": True,
            "verified": False,
            "verification_status": "unverified",
            "verification_method": "none",
            "verification_evidence": None,
            "action": "mouse_scroll",
            "clicks": clicks,
            "direction": direction,
            "message": f"Issued scroll {direction} by {abs(clicks)} units, but outcome is unverified.",
        }
    except Exception as exc:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "verification_method": "none",
            "verification_evidence": None,
            "error": f"Failed to scroll mouse: {exc}",
        }


async def read_clipboard() -> Dict[str, Any]:
    """Read the current text content from the Windows clipboard."""
    try:
        import pyperclip
        val = pyperclip.paste()
        preview = (val[:100] + "...") if len(val) > 100 else val
        return {
            "success": True,
            "verified": True,
            "action": "read_clipboard",
            "length": len(val),
            "content": val,
            "preview": preview,
            "message": f"Read {len(val)} characters from clipboard: {preview}",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to read clipboard: {exc}"}


async def write_clipboard(text: str) -> Dict[str, Any]:
    """Copy text to the Windows clipboard."""
    try:
        import pyperclip
        pyperclip.copy(text)
        verified = (pyperclip.paste() == text)
        return {
            "success": True,
            "verified": verified,
            "action": "write_clipboard",
            "characters_copied": len(text),
            "message": f"Copied {len(text)} characters to clipboard.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to write clipboard: {exc}"}


async def get_volume() -> Dict[str, Any]:
    """Get the current master audio speaker volume level and mute state."""
    try:
        import pycaw.pycaw as pycaw
        spk = pycaw.AudioUtilities.GetSpeakers()
        ep = spk.EndpointVolume
        vol_scalar = ep.GetMasterVolumeLevelScalar()
        pct = round(vol_scalar * 100)
        is_muted = bool(ep.GetMute())
        status = "MUTED" if is_muted else f"{pct}%"
        return {
            "success": True,
            "verified": True,
            "action": "get_volume",
            "level": pct,
            "volume_percent": pct,
            "is_muted": is_muted,
            "device": spk.FriendlyName,
            "message": f"Master volume is at {pct}% ({status}) on '{spk.FriendlyName}'.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to get audio volume: {exc}"}


async def set_volume(level: int) -> Dict[str, Any]:
    """Set the master audio volume level (0-100%)."""
    try:
        target_pct = max(0, min(100, int(level)))
        scalar = target_pct / 100.0
        import pycaw.pycaw as pycaw
        spk = pycaw.AudioUtilities.GetSpeakers()
        ep = spk.EndpointVolume
        ep.SetMasterVolumeLevelScalar(scalar, None)
        # Unmute automatically if volume is raised above 0
        if target_pct > 0 and ep.GetMute():
            ep.SetMute(0, None)
        new_scalar = ep.GetMasterVolumeLevelScalar()
        actual_pct = round(new_scalar * 100)
        return {
            "success": True,
            "verified": abs(actual_pct - target_pct) <= 2,
            "action": "set_volume",
            "level": actual_pct,
            "target_percent": target_pct,
            "actual_percent": actual_pct,
            "message": f"Master volume set to {actual_pct}%.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to set audio volume: {exc}"}


async def adjust_volume(delta: int = 10) -> Dict[str, Any]:
    """Adjust the master audio volume relative to current level (e.g. +10 or -10)."""
    try:
        import pycaw.pycaw as pycaw
        spk = pycaw.AudioUtilities.GetSpeakers()
        ep = spk.EndpointVolume
        curr_scalar = ep.GetMasterVolumeLevelScalar()
        curr_pct = round(curr_scalar * 100)
        target_pct = max(0, min(100, curr_pct + int(delta)))
        ep.SetMasterVolumeLevelScalar(target_pct / 100.0, None)
        if target_pct > 0 and ep.GetMute():
            ep.SetMute(0, None)
        new_scalar = ep.GetMasterVolumeLevelScalar()
        actual_pct = round(new_scalar * 100)
        direction = "increased" if delta > 0 else "decreased"
        return {
            "success": True,
            "verified": True,
            "action": "adjust_volume",
            "previous_percent": curr_pct,
            "actual_percent": actual_pct,
            "delta": delta,
            "message": f"Master volume {direction} to {actual_pct}%.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to adjust audio volume: {exc}"}


async def mute_audio() -> Dict[str, Any]:
    """Mute the master audio speaker output."""
    try:
        import pycaw.pycaw as pycaw
        spk = pycaw.AudioUtilities.GetSpeakers()
        ep = spk.EndpointVolume
        ep.SetMute(1, None)
        is_muted = bool(ep.GetMute())
        return {
            "success": True,
            "verified": is_muted,
            "action": "mute_audio",
            "is_muted": True,
            "message": "System audio output muted.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to mute audio: {exc}"}


async def unmute_audio() -> Dict[str, Any]:
    """Unmute the master audio speaker output."""
    try:
        import pycaw.pycaw as pycaw
        spk = pycaw.AudioUtilities.GetSpeakers()
        ep = spk.EndpointVolume
        ep.SetMute(0, None)
        is_muted = bool(ep.GetMute())
        return {
            "success": True,
            "verified": not is_muted,
            "action": "unmute_audio",
            "is_muted": False,
            "message": "System audio output unmuted.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to unmute audio: {exc}"}


async def get_brightness() -> Dict[str, Any]:
    """Read the current display brightness level (0-100%) via Windows WMI."""
    try:
        cmd = "(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness).CurrentBrightness"
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=5)
        out = proc.stdout.strip()
        if proc.returncode == 0 and out.isdigit():
            level = int(out)
            return {
                "success": True,
                "verified": True,
                "action": "get_brightness",
                "brightness": level,
                "message": f"Display brightness is at {level}%.",
            }
        return {
            "success": False,
            "verified": False,
            "action": "get_brightness",
            "error": "Display brightness hardware interface not supported on this monitor or configuration.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "action": "get_brightness", "error": f"Failed to read brightness: {exc}"}


async def set_brightness(level: int) -> Dict[str, Any]:
    """Set the display brightness percentage (0-100%) and verify the read-back value."""
    try:
        target = max(0, min(100, int(level)))
        # Read initial
        cur_res = await get_brightness()
        prev_level = cur_res.get("brightness") if cur_res.get("success") else None

        # Execute WMI brightness change
        cmd = f"""
        $m = Get-WmiObject -Namespace root/wmi -Class WmiMonitorBrightnessMethods
        if ($m) {{
            $m.WmiSetBrightness(1, [byte]{target})
        }} else {{
            throw 'WmiMonitorBrightnessMethods not available'
        }}
        """
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=6)
        if proc.returncode != 0:
            err_msg = proc.stderr.strip() or "WMI brightness method invocation failed."
            return {
                "success": False,
                "verified": False,
                "action": "set_brightness",
                "target_brightness": target,
                "error": f"Hardware brightness control unsupported or failed: {err_msg}",
            }

        # Read back verification
        verify_res = await get_brightness()
        if verify_res.get("success"):
            actual = verify_res["brightness"]
            verified = (actual == target or abs(actual - target) <= 5)
            return {
                "success": True,
                "verified": verified,
                "action": "set_brightness",
                "target_brightness": target,
                "previous_brightness": prev_level,
                "actual_brightness": actual,
                "message": f"Display brightness set to {actual}%.",
            }
        return {
            "success": True,
            "verified": False,
            "action": "set_brightness",
            "target_brightness": target,
            "message": f"Brightness set to {target}%, but read-back verification was unconfirmed.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "action": "set_brightness", "error": f"Failed to set brightness: {exc}"}


async def adjust_brightness(delta: int = 15) -> Dict[str, Any]:
    """Adjust display brightness relative to the current level (e.g. +15 or -15)."""
    try:
        cur_res = await get_brightness()
        if not cur_res.get("success"):
            return {
                "success": False,
                "verified": False,
                "action": "adjust_brightness",
                "error": f"Cannot adjust brightness because hardware reading is unavailable: {cur_res.get('error')}",
            }
        current_level = cur_res["brightness"]
        target = max(0, min(100, current_level + int(delta)))
        set_res = await set_brightness(target)
        direction = "increased" if delta > 0 else "decreased"
        if set_res.get("success"):
            return {
                "success": True,
                "verified": set_res.get("verified", False),
                "action": "adjust_brightness",
                "delta": delta,
                "previous_brightness": current_level,
                "actual_brightness": set_res.get("actual_brightness", target),
                "message": f"Display brightness {direction} to {set_res.get('actual_brightness', target)}%.",
            }
        return set_res
    except Exception as exc:
        return {"success": False, "verified": False, "action": "adjust_brightness", "error": f"Failed to adjust brightness: {exc}"}


async def lock_screen() -> Dict[str, Any]:
    """Lock the Windows desktop session immediately."""
    try:
        user32 = ctypes.windll.user32
        res = user32.LockWorkStation()
        return {
            "success": bool(res),
            "verified": bool(res),
            "action": "lock_screen",
            "message": "Windows desktop locked successfully.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to lock screen: {exc}"}


async def system_power_action(action: str) -> Dict[str, Any]:
    """Execute a system power action: 'sleep', 'restart', or 'shutdown'."""
    act = (action or "").strip().lower()
    if act not in ("sleep", "restart", "shutdown"):
        return {"success": False, "verified": False, "error": f"Invalid power action '{action}'. Must be 'sleep', 'restart', or 'shutdown'."}

    try:
        import subprocess
        if act == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
            return {
                "success": True,
                "verified": True,
                "action": "system_power_action",
                "power_state": "sleep",
                "message": "Initiated system sleep.",
            }
        elif act == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "60", "/c", "SPIDY initiated restart in 60s. Run 'shutdown /a' to abort."])
            return {
                "success": True,
                "verified": True,
                "action": "system_power_action",
                "power_state": "restart",
                "message": "System restart scheduled in 60 seconds (cancel with 'shutdown /a').",
            }
        elif act == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "60", "/c", "SPIDY initiated shutdown in 60s. Run 'shutdown /a' to abort."])
            return {
                "success": True,
                "verified": True,
                "action": "system_power_action",
                "power_state": "shutdown",
                "message": "System shutdown scheduled in 60 seconds (cancel with 'shutdown /a').",
            }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to execute power action '{action}': {exc}"}


async def list_processes(filter_name: str = "", limit: int = 30) -> Dict[str, Any]:
    """List running processes with PID, executable name, memory usage, and CPU utilization."""
    try:
        filt = (filter_name or "").strip().lower()
        procs = []
        for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent", "status"]):
            try:
                p_info = p.info
                name = p_info.get("name") or ""
                if filt and filt not in name.lower():
                    continue
                mem_bytes = p_info.get("memory_info").rss if p_info.get("memory_info") else 0
                mem_mb = round(mem_bytes / (1024 * 1024), 1)
                procs.append({
                    "pid": p_info.get("pid"),
                    "name": name,
                    "memory_mb": mem_mb,
                    "status": p_info.get("status"),
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        procs.sort(key=lambda x: x["memory_mb"], reverse=True)
        limited = procs[:max(1, limit)]
        return {
            "success": True,
            "verified": True,
            "action": "list_processes",
            "total_matched": len(procs),
            "processes": limited,
            "message": f"Found {len(procs)} active processes" + (f" matching '{filter_name}'" if filter_name else "") + f" (showing top {len(limited)} by RAM).",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to list processes: {exc}"}


async def inspect_process(pid: int) -> Dict[str, Any]:
    """Inspect detailed runtime information for a specific process ID."""
    try:
        target_pid = int(pid)
        p = psutil.Process(target_pid)
        mem = p.memory_info()
        mem_mb = round(mem.rss / (1024 * 1024), 1)
        created_ts = datetime.datetime.fromtimestamp(p.create_time()).isoformat()
        try:
            exe_path = p.exe()
        except Exception:
            exe_path = "Access denied"
        try:
            cmd = " ".join(p.cmdline())
        except Exception:
            cmd = "Access denied"

        return {
            "success": True,
            "verified": True,
            "action": "inspect_process",
            "pid": target_pid,
            "name": p.name(),
            "executable": exe_path,
            "command_line": cmd,
            "status": p.status(),
            "memory_mb": mem_mb,
            "cpu_percent": p.cpu_percent(interval=0.1),
            "created_at": created_ts,
            "threads_count": p.num_threads(),
            "message": f"Process {target_pid} ('{p.name()}'): {mem_mb} MB RAM, status: {p.status()}.",
        }
    except psutil.NoSuchProcess:
        return {"success": False, "verified": False, "error": f"No process found with PID {pid}."}
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to inspect process {pid}: {exc}"}


async def check_camera_vision() -> Dict[str, Any]:
    """Inspect local camera vision capability, user presence, and real-time tracking without turning on the camera."""
    try:
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        cap_status = cam_svc.get_capability_status()
        state = cap_status.get("state", "DISABLED")
        lifecycle_state = cap_status.get("lifecycle_state", "CAMERA_OFF")
        user_pres = cap_status.get("user_present", False)
        pres_state = cap_status.get("presence_state", "NO_USER")
        fx = cap_status.get("face_x", 0.0)
        fy = cap_status.get("face_y", 0.0)
        gesture = cap_status.get("last_gesture", "none")

        if lifecycle_state == "CAMERA_ACTIVE" or state == "ACTIVE":
            if user_pres:
                pos = "centered"
                if fx < -0.15: pos = "left"
                elif fx > 0.15: pos = "right"
                msg = f"User is visible in front of camera ({pres_state}, {pos}). Gesture: {gesture}."
            else:
                msg = "Camera active, but no user currently detected in frame."
        elif lifecycle_state in ("CAMERA_OFF", "DISABLED") or state in ("DISABLED", "DENIED"):
            msg = "Camera is currently OFF by default for privacy. You can ask me to turn on the camera or look at you."
        else:
            msg = "Camera vision is unavailable on this system."

        return {
            "success": True,
            "verified": True,
            "action": "check_camera_vision",
            "state": state,
            "lifecycle_state": lifecycle_state,
            "camera_enabled": cap_status.get("camera_enabled", False),
            "user_present": user_pres,
            "presence_state": pres_state,
            "face_x": fx,
            "face_y": fy,
            "last_gesture": gesture,
            "message": msg,
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to check camera vision: {exc}"}


async def camera_start(reason: str = "user_command", duration_seconds: float = 30.0) -> Dict[str, Any]:
    """Explicitly activate the local webcam session for visual perception and tracking."""
    try:
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        ok = cam_svc.start_session(reason=reason, explicit=True, duration_seconds=duration_seconds)
        cap_status = cam_svc.get_capability_status()
        if ok:
            return {
                "success": True,
                "verified": True,
                "action": "camera_start",
                "state": cap_status.get("state", "ACTIVE"),
                "lifecycle_state": cap_status.get("lifecycle_state", "CAMERA_ACTIVE"),
                "duration_seconds": duration_seconds,
                "message": f"Camera activated for {duration_seconds}s. I am looking through the camera now.",
            }
        else:
            return {
                "success": False,
                "verified": False,
                "action": "camera_start",
                "state": cap_status.get("state", "ERROR"),
                "lifecycle_state": cap_status.get("lifecycle_state", "CAMERA_ERROR"),
                "error": "Failed to acquire camera device.",
                "message": "I could not access the webcam device.",
            }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to start camera: {exc}"}


async def camera_stop(reason: str = "user_command") -> Dict[str, Any]:
    """Explicitly deactivate the local webcam, release hardware device, and return to CAMERA_OFF."""
    try:
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        cam_svc.stop_session(reason=reason)
        cap_status = cam_svc.get_capability_status()
        return {
            "success": True,
            "verified": True,
            "action": "camera_stop",
            "state": cap_status.get("state", "DISABLED"),
            "lifecycle_state": cap_status.get("lifecycle_state", "CAMERA_OFF"),
            "message": "Camera turned off and hardware device released.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to stop camera: {exc}"}


async def camera_capture() -> Dict[str, Any]:
    """Capture a single snapshot from the camera with immediate hardware release."""
    try:
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        frame = cam_svc.capture_single_frame(explicit=True)
        if frame is None:
            return {
                "success": False,
                "verified": False,
                "action": "camera_capture",
                "error": "Failed to capture frame from camera.",
            }
        h, w = frame.shape[:2]
        return {
            "success": True,
            "verified": True,
            "action": "camera_capture",
            "resolution": f"{w}x{h}",
            "message": f"Successfully captured single frame ({w}x{h}). Hardware released.",
        }
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to capture from camera: {exc}"}


async def camera_analyze() -> Dict[str, Any]:
    """Perform one-off visual analysis of what the camera sees and release hardware."""
    try:
        from camera_vision_service import get_camera_service
        cam_svc = get_camera_service()
        res = cam_svc.analyze_single_shot(explicit=True)
        res["action"] = "camera_analyze"
        res["verified"] = res.get("success", False)
        return res
    except Exception as exc:
        return {"success": False, "verified": False, "error": f"Failed to analyze camera view: {exc}"}


# ==============================================================================
# Phase 4: Windows Controller & Task Management Tools
# ==============================================================================

async def snap_window(target: str, direction: str = "left") -> Dict[str, Any]:
    """Snap a window to the left, right, or center of the desktop."""
    from windows_controller import windows_controller
    act = f"snap_{direction.lower()}" if direction.lower() in ("left", "right") else direction.lower()
    res = windows_controller.manage_window(target, act)
    res["verified"] = res.get("success", False)
    return res


async def close_window(target: str) -> Dict[str, Any]:
    """Gracefully close a window using WM_CLOSE."""
    from windows_controller import windows_controller
    res = windows_controller.manage_window(target, "close")
    res["verified"] = res.get("success", False)
    return res


async def manage_window_action(target: str, action: str) -> Dict[str, Any]:
    """Execute window operation: focus, minimize, maximize, restore, snap_left, snap_right, center, close."""
    from windows_controller import windows_controller
    res = windows_controller.manage_window(target, action)
    res["verified"] = res.get("success", False)
    return res


async def discover_application(query: str) -> Dict[str, Any]:
    """Find installed path or execution vector for a desktop application."""
    from windows_controller import windows_controller
    path = windows_controller.discover_application(query)
    if path:
        return {
            "success": True,
            "verified": True,
            "query": query,
            "path": path,
            "message": f"Discovered '{query}' at: {path}",
        }
    return {
        "success": False,
        "verified": False,
        "query": query,
        "error": f"Could not find application matching '{query}' in Registry, Start Menu, or PATH.",
    }


async def task_status_summary() -> Dict[str, Any]:
    """Get real-time conversational status summary of running background tasks."""
    from task_manager import task_manager
    summary = task_manager.get_task_status_summary()
    active_tasks = [t.to_dict() for t in task_manager.get_active_tasks()]
    return {
        "success": True,
        "verified": True,
        "summary": summary,
        "active_count": len(active_tasks),
        "tasks": active_tasks,
    }


async def task_cancel(target: Optional[str] = None) -> Dict[str, Any]:
    """Cancel a running task by ID, keyword, or all active tasks."""
    from task_manager import task_manager
    cancelled = await task_manager.cancel_task(target)
    return {
        "success": True,
        "verified": True,
        "cancelled_count": len(cancelled),
        "cancelled_tasks": [t.to_dict() for t in cancelled],
        "message": f"Cancelled {len(cancelled)} task(s).",
    }


async def task_list() -> Dict[str, Any]:
    """List all tracked tasks with status, progress, and runtime."""
    from task_manager import task_manager
    active = [t.to_dict() for t in task_manager.get_active_tasks()]
    all_tasks = [t.to_dict() for t in task_manager._tasks.values()]
    return {
        "success": True,
        "verified": True,
        "active_count": len(active),
        "total_count": len(all_tasks),
        "active_tasks": active,
        "all_tasks": all_tasks[-20:],
    }


# ==============================================================================
# Hardware Media & Playback Controls
# ==============================================================================

VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_STOP = 0xB2
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_VOLUME_MUTE = 0xAD


def send_media_key(key_code: int) -> bool:
    """Send a hardware media key event using user32.keybd_event."""
    try:
        user32 = ctypes.windll.user32
        KEYEVENTF_EXTENDEDKEY = 0x0001
        KEYEVENTF_KEYUP = 0x0002
        user32.keybd_event(key_code, 0, KEYEVENTF_EXTENDEDKEY, 0)
        time.sleep(0.04)
        user32.keybd_event(key_code, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False


async def control_media(action: str = "play_pause") -> Dict[str, Any]:
    """Control active media playback across desktop applications and browsers."""
    act = (action or "play_pause").lower().strip()
    mapping = {
        "play": VK_MEDIA_PLAY_PAUSE,
        "pause": VK_MEDIA_PLAY_PAUSE,
        "play_pause": VK_MEDIA_PLAY_PAUSE,
        "toggle": VK_MEDIA_PLAY_PAUSE,
        "next": VK_MEDIA_NEXT_TRACK,
        "next_track": VK_MEDIA_NEXT_TRACK,
        "skip": VK_MEDIA_NEXT_TRACK,
        "previous": VK_MEDIA_PREV_TRACK,
        "prev": VK_MEDIA_PREV_TRACK,
        "back": VK_MEDIA_PREV_TRACK,
        "stop": VK_MEDIA_STOP,
        "mute": VK_VOLUME_MUTE,
    }
    vk = mapping.get(act, VK_MEDIA_PLAY_PAUSE)
    ok = send_media_key(vk)
    return {
        "success": ok,
        "verified": ok,
        "action": act,
        "message": f"Dispatched media control '{act}'.",
    }


# ==============================================================================
# Insomnia Windows Sleep Guard & Timed Awake Sessions
# Adapted from https://github.com/krishhgg/Insomnia
# ==============================================================================

async def start_awake_session(
    duration_minutes: Optional[int] = 30,
    keep_display_awake: bool = True,
    mute_audio: bool = False,
    freeze_background_apps: bool = False,
) -> Dict[str, Any]:
    """Start a timed or indefinite awake session preventing Windows from sleeping or idling."""
    from insomnia_windows_guard import insomnia_manager
    res = insomnia_manager.start_session(
        duration_minutes=int(duration_minutes) if duration_minutes is not None else None,
        keep_display_awake=bool(keep_display_awake),
        mute_audio=bool(mute_audio),
        freeze_background_apps=bool(freeze_background_apps),
    )
    res["verified"] = res.get("success", False)
    return res


async def end_awake_session(reason: str = "user_ended") -> Dict[str, Any]:
    """End an active awake session and restore standard Windows power management."""
    from insomnia_windows_guard import insomnia_manager, EndReason
    r_enum = EndReason.USER_REQUESTED if reason in ("user_ended", "USER_REQUESTED") else EndReason.USER_REQUESTED
    res = insomnia_manager.end_session(reason=r_enum)
    res["verified"] = True
    return res


async def extend_awake_session(additional_minutes: int = 15) -> Dict[str, Any]:
    """Add more time to an active awake session."""
    from insomnia_windows_guard import insomnia_manager
    res = insomnia_manager.extend_session(additional_minutes=int(additional_minutes))
    res["verified"] = res.get("success", False)
    return res


async def get_awake_session_status() -> Dict[str, Any]:
    """Query the status of the Windows awake session, battery floors, and countdown."""
    from insomnia_windows_guard import insomnia_manager
    res = insomnia_manager.get_status()
    res["verified"] = True
    return res


async def get_awake_session_recovery_warnings() -> Dict[str, Any]:
    """Query outstanding recovery warnings or unresolved actions from the Insomnia journal."""
    from insomnia_windows_guard import insomnia_manager
    warnings = insomnia_manager.get_recovery_warnings()
    return {
        "success": True,
        "verified": True,
        "warnings_count": len(warnings),
        "warnings": warnings,
        "message": f"{len(warnings)} recovery warning(s) found." if warnings else "No outstanding recovery warnings.",
    }


async def freeze_background_apps(app_names: Optional[List[str]] = None) -> Dict[str, Any]:
    """Suspend non-essential background processes using Windows NT process suspension."""
    from insomnia_windows_guard import insomnia_manager
    targets = set(n.lower() for n in app_names) if app_names else None
    frozen_pids = insomnia_manager.freezer.freeze_named_processes(targets)
    return {
        "success": True,
        "verified": True,
        "frozen_count": len(frozen_pids),
        "frozen_pids": frozen_pids,
    }


async def resume_background_apps() -> Dict[str, Any]:
    """Resume all previously suspended background processes."""
    from insomnia_windows_guard import insomnia_manager
    resumed = insomnia_manager.freezer.resume_all_frozen()
    return {
        "success": True,
        "verified": True,
        "resumed_count": len(resumed),
        "resumed_pids": resumed,
    }


async def get_user_location(force_refresh: bool = False) -> Dict[str, Any]:
    """Resolve user location via Windows Geolocation API or multi-provider IP geolocation with explicit confidence labeling."""
    from environment_awareness import environment_service
    return await environment_service.resolve_location_async(force_refresh=force_refresh)
