"""
SPIDY Voice — Desktop Context & Screen Awareness (Camera-Free)
================================================================
Monitors Windows system signals to ensure SPIDY remains attentive and respectful:
- Activity suppression: Detects active typing/input to prevent interrupting the user.
- System idle detection: Determines when the user is away (> 60s without input).
- User return trigger: Detects when the user comes back to their laptop.
- Foreground window awareness: Identifies what application is currently in focus.
- Workspace spatial orientation: Detects whether active application is on left/right/center of screen
  allowing subtle screen-aware glances WITHOUT using any camera.
"""

import os
import platform
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

# Windows native API bindings
try:
    import ctypes
    from ctypes import Structure, c_uint, sizeof, byref, wintypes

    class LASTINPUTINFO(Structure):
        _fields_ = [
            ("cbSize", c_uint),
            ("dwTime", c_uint),
        ]

    HAS_WIN32 = platform.system() == "Windows" and hasattr(ctypes, "windll")
except Exception:
    HAS_WIN32 = False


@dataclass
class DesktopContextState:
    idle_seconds: float = 0.0
    is_user_active: bool = False
    is_user_typing: bool = False
    is_system_idle: bool = False
    foreground_window_title: str = ""
    returned_from_idle: bool = False
    workspace_orientation: str = "CENTER"  # "LEFT", "RIGHT", "CENTER"
    window_center_x_ratio: float = 0.5     # 0.0 (left) to 1.0 (right)
    context_changed: bool = False


class DesktopAwareness:
    """
    Monitors OS-level user activity and foreground context without camera access.
    """

    def __init__(self, idle_threshold: float = 60.0):
        self.idle_threshold = idle_threshold
        self._was_system_idle = False
        self._last_poll_time = time.time()
        self._last_active_time = time.time()
        self._last_fg_title = ""
        self._last_orientation = "CENTER"

    def get_idle_time_seconds(self) -> float:
        """Returns the number of seconds since the last user mouse/keyboard input."""
        if not HAS_WIN32:
            return 0.0

        try:
            lii = LASTINPUTINFO()
            lii.cbSize = sizeof(LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(byref(lii)):
                millis_now = ctypes.windll.kernel32.GetTickCount()
                idle_millis = millis_now - lii.dwTime
                return max(0.0, idle_millis / 1000.0)
        except Exception:
            pass
        return 0.0

    def get_foreground_window_title(self) -> str:
        """Retrieves the title of the active foreground window."""
        if not HAS_WIN32:
            return ""

        try:
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            if not hwnd:
                return ""
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                return buff.value
        except Exception:
            pass
        return ""

    def get_foreground_window_spatial_context(self) -> Tuple[str, float]:
        """
        Determines the spatial orientation of the active window on screen.
        Returns: (orientation: 'LEFT'|'RIGHT'|'CENTER', center_x_ratio: 0.0..1.0)
        """
        if not HAS_WIN32:
            return ("CENTER", 0.5)

        try:
            hwnd = ctypes.windll.user32.GetForegroundWindow()
            if not hwnd:
                return ("CENTER", 0.5)

            rect = wintypes.RECT()
            if ctypes.windll.user32.GetWindowRect(hwnd, byref(rect)):
                screen_w = ctypes.windll.user32.GetSystemMetrics(0)  # SM_CXSCREEN
                if screen_w > 0:
                    win_center_x = (rect.left + rect.right) / 2.0
                    ratio = max(0.0, min(1.0, win_center_x / float(screen_w)))
                    if ratio < 0.40:
                        return ("LEFT", ratio)
                    elif ratio > 0.60:
                        return ("RIGHT", ratio)
                    else:
                        return ("CENTER", ratio)
        except Exception:
            pass

        return ("CENTER", 0.5)

    def poll_context(self) -> DesktopContextState:
        """
        Polls current OS state and returns a consolidated DesktopContextState snapshot.
        """
        now = time.time()
        idle_sec = self.get_idle_time_seconds()
        is_idle = idle_sec >= self.idle_threshold
        
        # User is active if input occurred in the last 1.8 seconds
        is_active = idle_sec < 1.8
        
        # Returned from idle transition: was idle (> 60s) and now has active input
        returned = False
        if self._was_system_idle and is_active and idle_sec < 1.0:
            returned = True
            self._was_system_idle = False
        elif is_idle:
            self._was_system_idle = True

        fg_title = self.get_foreground_window_title()
        orientation, ratio = self.get_foreground_window_spatial_context()

        # Context changed detection (app switch or window movement across screen)
        context_changed = (fg_title != self._last_fg_title and bool(fg_title)) or (orientation != self._last_orientation and orientation != "CENTER")
        if context_changed:
            self._last_fg_title = fg_title
            self._last_orientation = orientation

        # If input occurred in the last 1.2s and foreground window is active (e.g. IDE, editor, browser)
        is_typing = is_active and idle_sec < 1.2 and bool(fg_title)

        return DesktopContextState(
            idle_seconds=idle_sec,
            is_user_active=is_active,
            is_user_typing=is_typing,
            is_system_idle=is_idle,
            foreground_window_title=fg_title,
            returned_from_idle=returned,
            workspace_orientation=orientation,
            window_center_x_ratio=ratio,
            context_changed=context_changed,
        )
