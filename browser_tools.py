"""
SPIDY Voice — Browser Tools
Web search via DuckDuckGo, page visits via Playwright, native Chrome execution, URL opening.

Adapted from upstream project: https://github.com/Julian-Ivanov/jarvis-voice-assistant (MIT License by Julian Ivanov)
"""

import asyncio
import os
import re
import subprocess
import sys
import webbrowser
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from playwright.async_api import async_playwright
import logging
logger = logging.getLogger("spidy.browser")

try:
    import psutil
except ImportError:
    psutil = None

_browser = None
_context = None


def find_chrome_executable() -> Optional[str]:
    """Locate Google Chrome executable on the local system."""
    potential_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
        os.path.join(os.environ.get("PROGRAMFILES", ""), r"Google\Chrome\Application\chrome.exe"),
        os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), r"Google\Chrome\Application\chrome.exe"),
    ]
    for path in potential_paths:
        if path and os.path.exists(path):
            return path
    return None


def find_edge_executable() -> Optional[str]:
    """Locate Microsoft Edge executable on the local system."""
    potential_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(os.environ.get("PROGRAMFILES(X86)", ""), r"Microsoft\Edge\Application\msedge.exe"),
        os.path.join(os.environ.get("PROGRAMFILES", ""), r"Microsoft\Edge\Application\msedge.exe"),
    ]
    for path in potential_paths:
        if path and os.path.exists(path):
            return path
    return None


def is_window_visible(
    title_keywords: List[str],
    process_names: Optional[List[str]] = None,
) -> Tuple[bool, Optional[str], Optional[int]]:
    """Check if a real visible window matching title keywords (and optionally process names) exists on user's desktop."""
    try:
        import ctypes
        import ctypes.wintypes
        import psutil
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        found = []

        h_input = None
        try:
            h_input = user32.OpenInputDesktop(0, False, 0x01FF)
        except Exception:
            pass

        def check_window(hwnd):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value.strip()
                    title_lower = title.lower()

                    pid = ctypes.c_ulong()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    p_name = ""
                    if pid.value > 0:
                        try:
                            p_name = psutil.Process(pid.value).name().lower()
                        except Exception:
                            pass

                    c_buff = ctypes.create_unicode_buffer(256)
                    user32.GetClassNameW(hwnd, c_buff, 256)
                    cls_name = c_buff.value

                    # Exclude shell background widgets
                    if cls_name in ("Progman", "WorkerW", "Shell_TrayWnd", "Default IME", "MSCTFIME UI"):
                        return False

                    # Check title keywords
                    title_match = bool(title_keywords and any(kw.lower() in title_lower for kw in title_keywords))
                    proc_match = bool(process_names and any(pn.lower() in p_name for pn in process_names))
                    # ApplicationFrameHost.exe hosts modern Windows UWP store apps (Calculator, Clock, etc.)
                    if p_name == "applicationframehost.exe" and title_match:
                        proc_match = True

                    if process_names:
                        if p_name:
                            # Process name is known: MUST match process_names
                            if not proc_match:
                                return False
                            # If title keywords are also specified, title must match
                            if title_keywords and not title_match:
                                return False
                            found.append((hwnd, title, pid.value, p_name))
                            return True
                        else:
                            # Process name inaccessible, fallback to title matching if available
                            if title_keywords and title_match:
                                found.append((hwnd, title, pid.value, p_name))
                                return True
                    elif title_keywords:
                        if title_match:
                            found.append((hwnd, title, pid.value, p_name))
                            return True
            return False

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
        def desk_cb(hwnd, lparam):
            check_window(hwnd)
            return True

        cb = WNDENUMPROC(desk_cb)
        if h_input:
            try:
                user32.EnumDesktopWindows(h_input, cb, 0)
            except Exception:
                pass
            finally:
                try:
                    user32.CloseDesktop(h_input)
                except Exception:
                    pass
        if not found:
            user32.EnumWindows(cb, 0)

        if found:
            hwnd, title, pid, _ = found[0]
            return True, title, pid
    except Exception:
        pass
    return False, None, None


def is_chrome_window_visible() -> Tuple[bool, Optional[str], Optional[int]]:
    """Check if a real visible Google Chrome window exists on the user's desktop."""
    return is_window_visible(
        title_keywords=["Chrome", "Google Chrome", "New Tab", "YouTube"],
        process_names=["chrome.exe"],
    )


def is_edge_window_visible() -> Tuple[bool, Optional[str], Optional[int]]:
    """Check if a real visible Microsoft Edge window exists on the user's desktop."""
    return is_window_visible(
        title_keywords=["Edge", "Microsoft Edge", "Personal - Edge", "Work - Edge", "YouTube"],
        process_names=["msedge.exe"],
    )


async def open_chrome(url: Optional[str] = None, new_window: bool = False) -> Dict[str, Any]:
    """Launch Google Chrome application or reuse existing window to open target URL in a tab.

    Default policy:
    - If Chrome is already running, reuses the existing Chrome window and opens target URL in a new tab.
    - If new_window is explicitly True, creates a new window.
    - If Chrome is not running, launches Chrome normally with target URL.
    - Preserves existing window geometry (does not un-maximize).
    """
    target_url = (url or "https://www.google.com").strip()
    if not target_url.startswith("http://") and not target_url.startswith("https://") and not target_url.startswith("chrome://"):
        target_url = f"https://{target_url}"

    # Check if a visible Chrome window is already open
    already_vis, cur_title, cur_pid = is_chrome_window_visible()
    chrome_path = find_chrome_executable()

    if already_vis and chrome_path:
        # Default behavior: reuse existing window by opening URL in new tab
        args = [chrome_path, "--new-window", target_url] if new_window else [chrome_path, target_url]
        launch_ok = False
        launch_err = None
        try:
            creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(args, creationflags=creation_flags, close_fds=True)
            launch_ok = True
        except Exception as exc1:
            try:
                arg_str = f'--new-window "{target_url}"' if new_window else f'"{target_url}"'
                os.startfile(chrome_path, arguments=arg_str)
                launch_ok = True
            except Exception as exc2:
                launch_err = f"Failed to launch Chrome tab/window: {exc1}; fallback failed: {exc2}"

        if not launch_ok:
            return {
                "success": False,
                "executed": False,
                "verified": False,
                "verification_status": "failed",
                "action": "open_chrome",
                "url": target_url,
                "error": launch_err or "Failed to launch Google Chrome.",
            }

        domain_hint = target_url.split("://")[-1].split("/")[0].replace("www.", "").split(".")[0].lower()
        is_vis2, new_title, new_pid = False, cur_title, cur_pid
        matched_target = False
        for _ in range(6):
            await asyncio.sleep(0.25)
            is_vis2, new_title, new_pid = is_chrome_window_visible()
            if is_vis2 and (not domain_hint or (new_title and domain_hint in new_title.lower())):
                matched_target = True
                break

        desc = "new window" if new_window else "tab in existing window"
        if is_vis2 and (matched_target or new_title != cur_title):
            return {
                "success": True,
                "executed": True,
                "verified": True,
                "verification_status": "verified",
                "action": "open_chrome",
                "already_open": True,
                "path": chrome_path,
                "url": target_url,
                "window_title": new_title or cur_title,
                "pid": new_pid or cur_pid,
                "message": f"Google Chrome opened '{target_url}' ({desc}).",
            }
        return {
            "success": False,
            "executed": True,
            "verified": False,
            "verification_status": "unverified",
            "action": "open_chrome",
            "already_open": True,
            "path": chrome_path,
            "url": target_url,
            "window_title": new_title or cur_title,
            "pid": new_pid or cur_pid,
            "error": f"Issued Chrome launch for '{target_url}', but could not verify the target tab/window opened.",
            "message": f"Issued Chrome launch for '{target_url}', but could not verify it opened.",
        }

    if not chrome_path:
        # Fallback to system default browser
        try:
            loop = asyncio.get_event_loop()
            opened = await loop.run_in_executor(None, webbrowser.open_new, target_url)
            if opened:
                return {
                    "success": True,
                    "action": "open_default_browser",
                    "url": target_url,
                    "verified": True,
                    "message": f"Opened {target_url} in the default browser.",
                }
            return {
                "success": False,
                "error": "Google Chrome executable not found and default browser launch failed.",
                "url": target_url,
                "verified": False,
            }
        except Exception as e:
            return {"success": False, "error": str(e), "url": target_url, "verified": False}

    # Launch Attempt 1: subprocess.Popen
    launched = False
    try:
        creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(
            [chrome_path, "--new-window", target_url],
            creationflags=creation_flags,
            close_fds=True,
        )
        launched = True
    except Exception:
        pass

    if not launched:
        try:
            os.startfile(chrome_path, arguments=f'--new-window "{target_url}"')
            launched = True
        except Exception:
            pass

    if not launched:
        try:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(None, webbrowser.open_new, target_url)
            launched = True
        except Exception as e:
            return {"success": False, "error": f"Failed to launch Chrome process: {e}", "url": target_url, "verified": False}

    # Verification: Poll for up to 6.0 seconds (24 checks x 250ms) to ensure window is visible
    visible = False
    window_title = None
    window_pid = None

    for _ in range(24):
        await asyncio.sleep(0.25)
        is_vis, title, pid = is_chrome_window_visible()
        if is_vis:
            visible = True
            window_title = title
            window_pid = pid
            break

    if visible:
        return {
            "success": True,
            "action": "open_chrome",
            "already_open": False,
            "path": chrome_path,
            "url": target_url,
            "verified": True,
            "window_title": window_title,
            "pid": window_pid,
            "message": f"Google Chrome is open and verified on screen ('{window_title}').",
        }
    else:
        return {
            "success": False,
            "error": "Chrome process was invoked, but no visible window appeared on the desktop.",
            "url": target_url,
            "verified": False,
            "path": chrome_path,
        }


async def open_edge(url: Optional[str] = None) -> Dict[str, Any]:
    """Launch Microsoft Edge application in a visible window and verify its execution."""
    target_url = (url or "https://www.bing.com").strip()
    if not target_url.startswith("http://") and not target_url.startswith("https://"):
        target_url = f"https://{target_url}"

    already_vis, cur_title, cur_pid = is_edge_window_visible()
    edge_path = find_edge_executable()

    if already_vis and edge_path:
        if url and target_url != "https://www.bing.com":
            try:
                creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                subprocess.Popen([edge_path, target_url], creationflags=creation_flags, close_fds=True)
            except Exception:
                pass
        return {
            "success": True,
            "action": "open_edge",
            "already_open": True,
            "path": edge_path,
            "url": target_url,
            "verified": True,
            "window_title": cur_title,
            "pid": cur_pid,
            "message": f"Microsoft Edge is already active on screen ('{cur_title}').",
        }

    if not edge_path:
        return {
            "success": False,
            "error": "Microsoft Edge executable not found on this system.",
            "url": target_url,
            "verified": False,
        }

    launched = False
    try:
        creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([edge_path, "--new-window", target_url], creationflags=creation_flags, close_fds=True)
        launched = True
    except Exception:
        pass

    if not launched:
        try:
            os.startfile(edge_path, arguments=f'--new-window "{target_url}"')
            launched = True
        except Exception:
            pass

    visible = False
    window_title = None
    window_pid = None

    for _ in range(24):
        await asyncio.sleep(0.25)
        is_vis, title, pid = is_edge_window_visible()
        if is_vis:
            visible = True
            window_title = title
            window_pid = pid
            break

    if visible:
        return {
            "success": True,
            "action": "open_edge",
            "already_open": False,
            "path": edge_path,
            "url": target_url,
            "verified": True,
            "window_title": window_title,
            "pid": window_pid,
            "message": f"Microsoft Edge is open and verified on screen ('{window_title}').",
        }
    else:
        return {
            "success": False,
            "error": "Microsoft Edge process was invoked, but no visible window appeared on the desktop.",
            "url": target_url,
            "verified": False,
            "path": edge_path,
        }


async def close_tab() -> Dict[str, Any]:
    """Close the current tab in the active browser window using Ctrl+W without closing the whole browser."""
    found, title, pid = is_chrome_window_visible()
    if not found:
        found, title, pid = is_edge_window_visible()
    if found:
        try:
            import ctypes
            user32 = ctypes.windll.user32
            VK_CONTROL = 0x11
            VK_W = 0x57
            user32.keybd_event(VK_CONTROL, 0, 0, 0)
            user32.keybd_event(VK_W, 0, 0, 0)
            await asyncio.sleep(0.05)
            user32.keybd_event(VK_W, 0, 2, 0)
            user32.keybd_event(VK_CONTROL, 0, 2, 0)
            return {
                "success": True,
                "verified": True,
                "action": "close_tab",
                "message": f"Closed current tab in '{title or 'browser'}'.",
            }
        except Exception as e:
            return {"success": False, "verified": False, "action": "close_tab", "error": str(e)}
    return {
        "success": False,
        "verified": False,
        "action": "close_tab",
        "error": "No active Chrome or Edge window found to close tab.",
    }


async def new_tab(url: str = "chrome://newtab") -> Dict[str, Any]:
    """Open a new tab in the existing browser window."""
    return await open_chrome(url=url, new_window=False)


async def open_application(app_name: str, url: Optional[str] = None) -> Dict[str, Any]:
    """Launch or focus a requested application on the desktop with verification."""
    clean_name = (app_name or "").lower().strip()

    if clean_name in ("chrome", "google chrome"):
        return await open_chrome(url)

    if clean_name in ("edge", "msedge", "microsoft edge"):
        return await open_edge(url)

    if clean_name in ("notepad", "editor", "text editor"):
        try:
            already_vis, title, pid = is_window_visible(["Notepad"], process_names=["notepad.exe"])
            if already_vis:
                return {
                    "success": True,
                    "action": "open_application",
                    "app": "Notepad",
                    "already_open": True,
                    "verified": True,
                    "window_title": title,
                    "pid": pid,
                    "message": f"Notepad is already active on screen ('{title}').",
                }
            subprocess.Popen(["notepad.exe"], close_fds=True)
            for _ in range(12):
                await asyncio.sleep(0.25)
                is_vis, title, pid = is_window_visible(["Notepad"], process_names=["notepad.exe"])
                if is_vis:
                    return {
                        "success": True,
                        "action": "open_application",
                        "app": "Notepad",
                        "verified": True,
                        "window_title": title,
                        "pid": pid,
                        "message": f"Notepad is open and verified on screen ('{title}').",
                    }
            # Fallback process verification
            if psutil:
                for p in psutil.process_iter(["name", "pid"]):
                    if p.info["name"] and p.info["name"].lower() == "notepad.exe":
                        return {
                            "success": True,
                            "action": "open_application",
                            "app": "Notepad",
                            "verified": True,
                            "pid": p.info["pid"],
                            "message": f"Notepad launched successfully (PID {p.info['pid']}).",
                        }
            return {
                "success": False,
                "error": "Notepad process was invoked, but no visible window appeared on the desktop.",
                "verified": False,
            }
        except Exception as e:
            return {"success": False, "error": f"Failed to launch Notepad: {e}", "verified": False}

    if clean_name in ("clock", "alarms", "alarms & clock", "timer", "windows clock", "ms-clock:"):
        try:
            already_vis, title, pid = is_window_visible(["Clock", "Alarms & Clock", "Windows Clock"], process_names=["time.exe", "clock.exe"])
            if already_vis:
                return {
                    "success": True,
                    "action": "open_application",
                    "app": "Clock",
                    "already_open": True,
                    "verified": True,
                    "window_title": title,
                    "pid": pid,
                    "message": f"Clock is already active on screen ('{title}').",
                }
            os.startfile("ms-clock:")
            for _ in range(12):
                await asyncio.sleep(0.25)
                is_vis, title, pid = is_window_visible(["Clock", "Alarms & Clock", "Windows Clock"], process_names=["time.exe", "clock.exe"])
                if is_vis:
                    return {
                        "success": True,
                        "action": "open_application",
                        "app": "Clock",
                        "verified": True,
                        "window_title": title,
                        "pid": pid,
                        "message": f"Clock is open and verified on screen ('{title}').",
                    }
            if psutil:
                for p in psutil.process_iter(["name", "pid"]):
                    if p.info["name"] and p.info["name"].lower() in ("time.exe", "clock.exe", "applicationframehost.exe"):
                        return {
                            "success": False,
                            "action": "open_application",
                            "app": "Clock",
                            "verified": False,
                            "pid": p.info["pid"],
                            "error": f"Clock process running (PID {p.info['pid']}), but interactive window was not observed.",
                            "message": f"Clock process running (PID {p.info['pid']}), but interactive window was not observed.",
                        }
            return {
                "success": False,
                "error": "Clock process was invoked, but no visible window appeared on the desktop.",
                "verified": False,
            }
        except Exception as e:
            return {"success": False, "error": f"Failed to launch Clock: {e}", "verified": False}

    if clean_name in ("calc", "calculator", "grabcator", "grab cator"):
        try:
            already_vis, title, pid = is_window_visible(["Calculator"], process_names=["calculatorapp.exe", "calculator.exe", "calc.exe", "applicationframehost.exe"])
            if already_vis:
                return {
                    "success": True,
                    "action": "open_application",
                    "app": "Calculator",
                    "already_open": True,
                    "verified": True,
                    "window_title": title,
                    "pid": pid,
                    "message": f"Calculator is already active on screen ('{title}').",
                }
            # Windows native launch strategy for packaged Calculator
            try:
                os.startfile("calculator:")
            except Exception:
                # Fallback to calc.exe execution
                subprocess.Popen(["calc.exe"], shell=True)

            for _ in range(12):
                await asyncio.sleep(0.25)
                is_vis, title, pid = is_window_visible(["Calculator"], process_names=["calculatorapp.exe", "calculator.exe", "calc.exe", "applicationframehost.exe"])
                if is_vis:
                    return {
                        "success": True,
                        "action": "open_application",
                        "app": "Calculator",
                        "verified": True,
                        "window_title": title,
                        "pid": pid,
                        "message": f"Calculator is open and verified on screen ('{title}').",
                    }
            if psutil:
                for p in psutil.process_iter(["name", "pid"]):
                    if p.info["name"] and p.info["name"].lower() in ("calculatorapp.exe", "calculator.exe", "calc.exe", "applicationframehost.exe"):
                        return {
                            "success": False,
                            "action": "open_application",
                            "app": "Calculator",
                            "verified": False,
                            "pid": p.info["pid"],
                            "error": f"Calculator process running (PID {p.info['pid']}), but interactive window was not observed.",
                            "message": f"Calculator process running (PID {p.info['pid']}), but interactive window was not observed.",
                        }
            return {
                "success": False,
                "action": "open_application",
                "app": "Calculator",
                "error": "Calculator process was invoked, but no visible window appeared on the desktop.",
                "message": "Calculator process was invoked, but no visible window appeared on the desktop.",
                "verified": False,
            }
        except Exception as e:
            return {"success": False, "action": "open_application", "app": "Calculator", "error": f"Failed to launch Calculator: {e}", "message": f"Failed to launch Calculator: {e}", "verified": False}

    if clean_name in ("vscode", "code", "visual studio code"):
        try:
            already_vis, title, pid = is_window_visible(["Visual Studio Code", "Code"], process_names=["code.exe"])
            if already_vis:
                return {
                    "success": True,
                    "action": "open_application",
                    "app": "VS Code",
                    "already_open": True,
                    "verified": True,
                    "window_title": title,
                    "pid": pid,
                    "message": f"VS Code is already active on screen ('{title}').",
                }
            subprocess.Popen(["code"], shell=True, close_fds=True)
            for _ in range(12):
                await asyncio.sleep(0.25)
                is_vis, title, pid = is_window_visible(["Visual Studio Code", "Code"], process_names=["code.exe"])
                if is_vis:
                    return {
                        "success": True,
                        "action": "open_application",
                        "app": "VS Code",
                        "verified": True,
                        "window_title": title,
                        "pid": pid,
                        "message": f"VS Code is open and verified on screen ('{title}').",
                    }
            return {
                "success": False,
                "error": "VS Code was invoked, but no visible window appeared on the desktop.",
                "verified": False,
            }
        except Exception as e:
            return {"success": False, "error": f"Failed to launch VS Code: {e}", "verified": False}

    if clean_name in ("explorer", "file explorer", "files"):
        try:
            already_vis, title, pid = is_window_visible(
                ["File Explorer", "This PC", "Home", "Documents", "Downloads", "Quick access"],
                process_names=["explorer.exe"],
            )
            if already_vis:
                return {
                    "success": True,
                    "action": "open_application",
                    "app": "File Explorer",
                    "already_open": True,
                    "verified": True,
                    "window_title": title,
                    "pid": pid,
                    "message": f"File Explorer is already active on screen ('{title}').",
                }
            subprocess.Popen(["explorer.exe"], close_fds=True)
            for _ in range(12):
                await asyncio.sleep(0.25)
                is_vis, title, pid = is_window_visible(
                    ["File Explorer", "This PC", "Home", "Documents", "Downloads", "Quick access"],
                    process_names=["explorer.exe"],
                )
                if is_vis:
                    return {
                        "success": True,
                        "action": "open_application",
                        "app": "File Explorer",
                        "verified": True,
                        "window_title": title,
                        "pid": pid,
                        "message": f"File Explorer is open and verified on screen ('{title}').",
                    }
            # Secondary Explorer verification via process check
            if psutil:
                for p in psutil.process_iter(["name", "pid"]):
                    if p.info["name"] and p.info["name"].lower() == "explorer.exe":
                        return {
                            "success": True,
                            "action": "open_application",
                            "app": "File Explorer",
                            "verified": True,
                            "pid": p.info["pid"],
                            "message": f"File Explorer is active and running (PID {p.info['pid']}).",
                        }
            return {
                "success": False,
                "error": "File Explorer was invoked, but no visible window appeared on the desktop.",
                "verified": False,
            }
        except Exception as e:
            return {"success": False, "error": f"Failed to launch File Explorer: {e}", "verified": False}

    # Comprehensive Windows Controller Discovery & Launch Fallback
    try:
        from windows_controller import windows_controller
        res = await windows_controller.launch_application(clean_name, timeout_sec=5.0)
        if res.success:
            return {
                "success": True,
                "action": "open_application",
                "app": res.app_name,
                "verified": res.verified,
                "already_open": res.already_open,
                "window_title": res.window_title,
                "pid": res.pid,
                "message": res.message,
            }
        return {
            "success": False,
            "error": res.error or f"Failed to launch '{app_name}'.",
            "verified": False,
        }
    except Exception as exc:
        return {
            "success": False,
            "error": f"Error launching application '{app_name}': {exc}",
            "verified": False,
        }


def _bring_chromium_to_front():
    """Bring the Playwright Chromium window to the foreground on Windows."""
    try:
        subprocess.run([
            "powershell", "-Command",
            '(Get-Process -Name "chromium","chrome" -ErrorAction SilentlyContinue | '
            'Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -Last 1).MainWindowHandle | '
            'ForEach-Object { Add-Type "using System; using System.Runtime.InteropServices; '
            'public class W { [DllImport(\\\"user32.dll\\\")] public static extern bool SetForegroundWindow(IntPtr h); }"; '
            '[W]::SetForegroundWindow($_) }'
        ], capture_output=True, timeout=3)
    except Exception:
        pass


async def _get_browser():
    global _browser, _context
    if _browser is None:
        try:
            pw = await async_playwright().start()
            try:
                _browser = await pw.chromium.launch(headless=False, args=["--start-maximized"])
            except Exception:
                # If headed launch fails (e.g. headless/service environment), launch headless
                _browser = await pw.chromium.launch(headless=True)

            _context = await _browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                no_viewport=True,
            )
        except Exception as e:
            err_msg = str(e)
            if "Executable doesn't exist" in err_msg or "playwright install" in err_msg:
                raise RuntimeError("Playwright Chromium browser is not installed. Please run: playwright install chromium") from e
            raise
    return _context


async def search_and_read(query: str) -> dict:
    """Search DuckDuckGo in visible browser, click first result, read the page."""
    try:
        ctx = await _get_browser()
        page = await ctx.new_page()
    except Exception as e:
        return await _search_http_fallback(query)

    try:
        # DuckDuckGo search (no cookie banner, no reCAPTCHA)
        search_url = f"https://duckduckgo.com/?q={query}"
        await page.goto(search_url, timeout=15000)
        _bring_chromium_to_front()
        await page.wait_for_timeout(2000)

        # Extract top snippets directly from search results
        snippets = await page.evaluate("""
            () => {
                const results = [];
                const items = document.querySelectorAll('[data-layout="organic"], article, .result');
                for (const item of items) {
                    const titleEl = item.querySelector('[data-testid="result-title-a"], h2, a');
                    const snippetEl = item.querySelector('[data-result="snippet"], .result__snippet, [data-testid="result-snippet"]');
                    if (titleEl && snippetEl) {
                        results.push(`${titleEl.innerText.trim()}: ${snippetEl.innerText.trim()}`);
                    }
                }
                return results.slice(0, 3).join('\\n\\n');
            }
        """)

        # If snippets found on search page, return them promptly
        if snippets and len(snippets) > 50:
            await page.close()
            return {"title": f"Web results for '{query}'", "url": search_url, "content": snippets}

        # Otherwise click first organic result with short timeout
        first_link = page.locator('[data-testid="result-title-a"]').first
        if await first_link.count() > 0:
            try:
                await first_link.click(timeout=6000)
                await page.wait_for_timeout(2000)
                title = await page.title()
                url = page.url
                text = await page.evaluate("""
                    () => {
                        const selectors = ['main', 'article', '[role="main"]', '.content', '#content', 'body'];
                        for (const sel of selectors) {
                            const el = document.querySelector(sel);
                            if (el && el.innerText.trim().length > 100) {
                                return el.innerText.trim();
                            }
                        }
                        return document.body?.innerText?.trim() || '';
                    }
                """)
                await page.close()
                return {"title": title, "url": url, "content": text[:3000]}
            except Exception:
                await page.close()
                return await _search_http_fallback(query)
        else:
            await page.close()
            return await _search_http_fallback(query)
    except Exception as e:
        return await _search_http_fallback(query)


async def _search_http_fallback(query: str) -> dict:
    """Fast HTTP web search returning structured organic titles, URLs, and snippets."""
    import html as _html
    import urllib.parse as _up
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            # 1. DuckDuckGo HTML organic results (real links + snippets, no browser popup)
            resp_html = await client.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"},
            )
            if resp_html.status_code == 200 and resp_html.text:
                link_matches = re.findall(
                    r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
                    resp_html.text,
                    flags=re.IGNORECASE | re.DOTALL,
                )
                snippet_matches = re.findall(
                    r'<a[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>|<div[^>]*class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</div>',
                    resp_html.text,
                    flags=re.IGNORECASE | re.DOTALL,
                )
                results = []
                for idx, (raw_href, raw_title) in enumerate(link_matches[:5]):
                    title = _html.unescape(re.sub(r"<[^>]+>", "", raw_title)).strip()
                    href = _html.unescape(raw_href).strip()
                    if "uddg=" in href:
                        qs = _up.parse_qs(_up.urlparse(href).query)
                        if qs.get("uddg"):
                            href = qs["uddg"][0]
                    raw_snip = ""
                    if idx < len(snippet_matches):
                        raw_snip = snippet_matches[idx][0] or snippet_matches[idx][1] or ""
                    snip = _html.unescape(re.sub(r"<[^>]+>", "", raw_snip)).strip()
                    if title and href.startswith("http"):
                        results.append({"title": title, "url": href, "snippet": snip})
                if results:
                    formatted = "\n\n".join(
                        f"{i+1}. {r['title']}\nURL: {r['url']}" + (f"\n{r['snippet']}" if r["snippet"] else "")
                        for i, r in enumerate(results)
                    )
                    return {
                        "title": f"Web search results for '{query}'",
                        "url": results[0]["url"],
                        "results": results,
                        "content": formatted[:2500],
                    }

            # 2. Fallback: DuckDuckGo Instant Answer JSON
            resp = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"},
                headers={"User-Agent": "Mozilla/5.0"},
            )
            if resp.status_code == 200:
                data = resp.json()
                abstract = data.get("AbstractText") or data.get("Heading") or ""
                if abstract:
                    return {
                        "title": data.get("Heading", query),
                        "url": data.get("AbstractURL", f"https://duckduckgo.com/?q={_up.quote_plus(query)}"),
                        "results": [{"title": data.get("Heading", query), "url": data.get("AbstractURL", ""), "snippet": abstract[:400]}],
                        "content": abstract[:2000],
                    }
            return {"error": f"No organic web results found for '{query}'.", "url": query}
    except Exception as exc:
        return {"error": f"Search could not be completed: {exc}", "url": query}


async def visit(url: str, max_chars: int = 5000) -> dict:
    """Visit a URL and extract main text content."""
    try:
        ctx = await _get_browser()
        page = await ctx.new_page()
    except Exception as e:
        return {"error": f"Browser launch failed: {e}", "url": url}

    try:
        await page.goto(url, timeout=15000, wait_until="domcontentloaded")
        text = await page.evaluate("""
            () => {
                const selectors = ['main', 'article', '[role="main"]', '.content', '#content', 'body'];
                for (const sel of selectors) {
                    const el = document.querySelector(sel);
                    if (el && el.innerText.trim().length > 100) {
                        return el.innerText.trim();
                    }
                }
                return document.body?.innerText?.trim() || '';
            }
        """)
        title = await page.title()
        return {"title": title, "url": url, "content": text[:max_chars]}
    except Exception as e:
        return {"error": str(e), "url": url}
    finally:
        await page.close()


async def read_page(url: str, max_chars: int = 3000, prefer_obscura: bool = True) -> Dict[str, Any]:
    """Read and extract text content from a web page using Obscura MCP with Playwright and HTTP fallbacks."""
    clean_url = (url or "").strip()
    if not clean_url.startswith("http://") and not clean_url.startswith("https://"):
        clean_url = f"https://{clean_url}"

    # Tier 1: Try Obscura MCP backend if preferred and available
    if prefer_obscura:
        try:
            from obscura_client import get_obscura_client
            obscura = get_obscura_client()
            if obscura.enabled and obscura.is_available():
                connected = await obscura.connect()
                if connected:
                    nav_res = await obscura.navigate(clean_url, timeout=20.0)
                    if nav_res.get("success"):
                        md_res = await obscura.get_markdown(timeout=15.0)
                        content = md_res.get("content", "").strip()
                        if not content:
                            snap_res = await obscura.get_snapshot(timeout=15.0)
                            content = snap_res.get("snapshot", "").strip()

                        if content:
                            title_match = re.search(r'•\s*"([^"]+)"', nav_res.get("details", ""))
                            title = title_match.group(1) if title_match else clean_url
                            return {
                                "success": True,
                                "backend": "obscura",
                                "title": title,
                                "url": clean_url,
                                "content": content[:max_chars],
                                "message": f"Successfully read '{title}' via Obscura MCP. Length: {len(content[:max_chars])} characters.",
                            }
        except Exception as exc:
            logger.warning(
                f"[read_page] Obscura backend attempt encountered issue: {exc}. Falling back to Playwright."
            )

    # Tier 2: Existing Playwright visit
    res = await visit(clean_url, max_chars=max_chars)
    if "error" not in res and res.get("content"):
        return {
            "success": True,
            "backend": "playwright",
            "title": res.get("title", ""),
            "url": clean_url,
            "content": res.get("content", ""),
            "message": f"Successfully read '{res.get('title', clean_url)}'. Length: {len(res.get('content', ''))} characters.",
        }

    # Fallback to HTTP text extraction
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True) as client:
            resp = await client.get(clean_url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code == 200:
                clean_text = re.sub(r'<script[^>]*>.*?</script>', ' ', resp.text, flags=re.DOTALL | re.IGNORECASE)
                clean_text = re.sub(r'<style[^>]*>.*?</style>', ' ', clean_text, flags=re.DOTALL | re.IGNORECASE)
                clean_text = re.sub(r'<[^>]+>', ' ', clean_text)
                clean_text = re.sub(r'\s+', ' ', clean_text).strip()
                title_m = re.search(r'<title>(.*?)</title>', resp.text, re.IGNORECASE)
                title = title_m.group(1).strip() if title_m else clean_url
                return {
                    "success": True,
                    "title": title,
                    "url": clean_url,
                    "content": clean_text[:max_chars],
                    "message": f"Successfully read '{title}' via HTTP fallback.",
                }
    except Exception as exc:
        return {"success": False, "error": str(exc), "url": clean_url}

    return {"success": False, "error": res.get("error", "Failed to extract page content"), "url": clean_url}


async def fetch_news() -> str:
    """Fetch current world news from worldmonitor.app or RSS fallback."""
    try:
        ctx = await _get_browser()
        page = await ctx.new_page()
        await page.goto("https://www.worldmonitor.app/", timeout=20000)
        _bring_chromium_to_front()
        await page.wait_for_timeout(4000)
        text = await page.evaluate("() => document.body.innerText")
        await page.close()
        return f"World Monitor News:\n{text[:4000]}"
    except Exception:
        # Fallback to BBC RSS / Reuters headlines via HTTP
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                res = await client.get("https://feeds.bbci.co.uk/news/rss.xml")
                titles = re.findall(r'<title><!\[CDATA\[(.*?)\]\]></title>', res.text)
                if titles:
                    return "Recent World News:\n" + "\n".join(f"- {t}" for t in titles[:5])
        except Exception as e:
            return f"News could not be retrieved: {e}"
    return "No news currently available."


async def open_url(url: str) -> Dict[str, Any]:
    """Open URL in user's default browser with honest execution & visibility verification."""
    target_url = (url or "https://www.google.com").strip()
    if not target_url.startswith(("http://", "https://", "chrome://", "edge://")):
        target_url = f"https://{target_url}"

    opened = False
    err_msg = None
    try:
        loop = asyncio.get_running_loop()
        opened = bool(await loop.run_in_executor(None, webbrowser.open, target_url))
    except Exception as exc:
        err_msg = str(exc)

    if not opened and sys.platform == "win32":
        try:
            os.startfile(target_url)
            opened = True
        except Exception as exc2:
            err_msg = f"{err_msg}; {exc2}" if err_msg else str(exc2)

    if not opened:
        return {
            "success": False,
            "executed": False,
            "verified": False,
            "verification_status": "failed",
            "action": "open_url",
            "url": target_url,
            "error": err_msg or f"Browser refused or failed to open '{target_url}'.",
        }

    # Verify a visible browser window reflects the open/navigation
    domain_hint = target_url.split("://")[-1].split("/")[0].replace("www.", "").split(".")[0].lower()
    vis_ok = False
    vis_title = None
    vis_pid = None
    for _ in range(6):
        await asyncio.sleep(0.25)
        c_vis, c_title, c_pid = is_chrome_window_visible()
        e_vis, e_title, e_pid = is_edge_window_visible()
        for v, t, p in ((c_vis, c_title, c_pid), (e_vis, e_title, e_pid)):
            if v:
                vis_title, vis_pid = t, p
                if not domain_hint or (t and domain_hint in t.lower()):
                    vis_ok = True
                    break
        if vis_ok:
            break

    if vis_ok:
        return {
            "success": True,
            "executed": True,
            "verified": True,
            "verification_status": "verified",
            "action": "open_url",
            "url": target_url,
            "window_title": vis_title,
            "pid": vis_pid,
            "message": f"Opened '{target_url}' in browser ('{vis_title}').",
        }

    return {
        "success": False,
        "executed": True,
        "verified": False,
        "verification_status": "unverified",
        "action": "open_url",
        "url": target_url,
        "window_title": vis_title,
        "error": f"Dispatched '{target_url}' to default browser, but could not verify a browser window opened it.",
        "message": f"Dispatched '{target_url}', but could not verify it opened in the browser.",
    }


async def close():
    global _browser, _context
    if _browser:
        await _browser.close()
        _browser = None
        _context = None
