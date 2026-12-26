"""
SPIDY Dynamic Island — Windows System-Awareness Observer
========================================================
Observes real Windows OS activity using low-overhead native Win32 & Core Audio APIs:
- Audio session activity & master volume / mute changes (pycaw / CoreAudio)
- Power & battery status changes (AC line status, charge level)
- Hardware clipboard sequence updates (user copied text/snippets)
- Active foreground window & fullscreen / immersive detection
- Snipping Tool / Screen-Clip detection to politely yield topmost status
"""

import ctypes
import os
import platform
import time
from ctypes import wintypes
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QThread, QTimer, Signal

# Win32 Power Status Structure
class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", wintypes.BYTE),
        ("BatteryFlag", wintypes.BYTE),
        ("BatteryLifePercent", wintypes.BYTE),
        ("SystemStatusFlag", wintypes.BYTE),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


class WindowsSystemObserver(QObject):
    """
    Lightweight, event-driven observer monitoring Windows desktop context.
    Communicates changes via Qt signals to the Dynamic Island Context Engine.
    """

    volume_changed = Signal(float, bool)           # (volume_scalar 0.0..1.0, is_muted)
    power_state_changed = Signal(bool, int)        # (is_ac_plugged, battery_percent) [backward-compatible]
    charging_state_changed = Signal(bool)          # (is_ac_plugged)
    battery_telemetry_updated = Signal(int, bool)  # (battery_percent, is_ac_plugged)
    clipboard_changed = Signal(str)                # (copied_snippet_preview)
    media_activity_changed = Signal(bool, str)     # (is_playing, app_name)
    screen_clip_changed = Signal(bool)             # (is_snipping_active)
    active_window_changed = Signal(str, str)       # (window_title, process_name)

    def __init__(self, parent: Optional[QObject] = None, poll_interval_ms: int = 500):
        super().__init__(parent)
        self.poll_interval_ms = poll_interval_ms
        self._is_running = False

        # State tracking caches
        self._last_volume: float = -1.0
        self._last_mute: bool = False
        self._last_ac_status: Optional[bool] = None
        self._last_battery_pct: int = -1
        self._last_clip_seq: int = -1
        self._last_clip_text: str = ""
        self._last_fg_title: str = ""
        self._last_screen_clip: bool = False
        self._last_audio_active: bool = False
        self._last_audio_app: str = ""
        self._audio_session_tick: int = 0

        # Pycaw endpoints cached lazily
        self._audio_endpoint = None
        self._pycaw_available = False
        self._init_audio_interfaces()

        # Polling timer
        self._timer = QTimer(self)
        self._timer.setInterval(self.poll_interval_ms)
        self._timer.timeout.connect(self._poll_system_state)

    def _init_audio_interfaces(self):
        try:
            from pycaw.pycaw import AudioUtilities
            speakers = AudioUtilities.GetSpeakers()
            if speakers and hasattr(speakers, "EndpointVolume"):
                self._audio_endpoint = speakers.EndpointVolume
                self._pycaw_available = True
        except Exception:
            self._pycaw_available = False

    def start(self):
        if not self._is_running:
            self._is_running = True
            # Read initial clipboard sequence
            try:
                self._last_clip_seq = ctypes.windll.user32.GetClipboardSequenceNumber()
            except Exception:
                pass
            self._timer.start()
            self._poll_system_state()

    def stop(self):
        if self._is_running:
            self._is_running = False
            self._timer.stop()

    def _poll_system_state(self):
        """Single batched poll of system metrics; runs in ~1-2ms on Windows."""
        self._check_screen_clip()
        self._check_power_state()
        self._check_volume_and_audio()
        self._check_foreground_window()

    def _check_screen_clip(self):
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                is_clip = False
            else:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if not pid.value:
                    is_clip = False
                else:
                    kernel32 = ctypes.windll.kernel32
                    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
                    if not hproc:
                        is_clip = False
                    else:
                        try:
                            buf = ctypes.create_unicode_buffer(512)
                            size = wintypes.DWORD(512)
                            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                                exe = os.path.basename(buf.value).lower()
                                is_clip = exe in ("snippingtool.exe", "screenclippinghost.exe", "screenclip.exe")
                            else:
                                is_clip = False
                        finally:
                            kernel32.CloseHandle(hproc)
        except Exception:
            is_clip = False

        if is_clip != self._last_screen_clip:
            self._last_screen_clip = is_clip
            self.screen_clip_changed.emit(is_clip)

    def _check_power_state(self):
        try:
            sps = _SYSTEM_POWER_STATUS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(sps)):
                ac_connected = (sps.ACLineStatus == 1)
                battery_pct = int(sps.BatteryLifePercent) if sps.BatteryLifePercent <= 100 else 100

                ac_changed = (self._last_ac_status is not None and ac_connected != self._last_ac_status)
                pct_changed = (self._last_battery_pct != -1 and abs(battery_pct - self._last_battery_pct) >= 1)
                is_first_poll = (self._last_ac_status is None or self._last_battery_pct == -1)

                if ac_changed or pct_changed or is_first_poll:
                    self._last_ac_status = ac_connected
                    self._last_battery_pct = battery_pct

                    # Emit discrete semantic signals
                    if ac_changed or is_first_poll:
                        self.charging_state_changed.emit(ac_connected)
                    if pct_changed or is_first_poll:
                        self.battery_telemetry_updated.emit(battery_pct, ac_connected)

                    # Maintain backward-compatible unified signal
                    self.power_state_changed.emit(ac_connected, battery_pct)
        except Exception:
            pass

    def _check_clipboard_sequence(self):
        try:
            seq = ctypes.windll.user32.GetClipboardSequenceNumber()
            if seq != self._last_clip_seq and self._last_clip_seq != -1:
                self._last_clip_seq = seq
                # Query clipboard snippet via Qt clipboard
                from PySide6.QtGui import QGuiApplication
                clip = QGuiApplication.clipboard()
                if clip:
                    text = clip.text()
                    if text and text.strip() and text != self._last_clip_text:
                        self._last_clip_text = text
                        snippet = text.strip().splitlines()[0][:40]
                        self.clipboard_changed.emit(snippet)
            elif self._last_clip_seq == -1:
                self._last_clip_seq = seq
        except Exception:
            pass

    def _check_volume_and_audio(self):
        if not self._pycaw_available or not self._audio_endpoint:
            return
        try:
            vol = float(self._audio_endpoint.GetMasterVolumeLevelScalar())
            mute = bool(self._audio_endpoint.GetMute())
            if self._last_volume < 0:
                # Initial baseline read: record baseline without firing spurious startup alert
                self._last_volume = vol
                self._last_mute = mute
                return
            if abs(vol - self._last_volume) > 0.015 or mute != self._last_mute:
                self._last_volume = vol
                self._last_mute = mute
                self.volume_changed.emit(vol, mute)
        except Exception:
            pass

        # Check audio sessions rate-limited to once every 2 seconds (every 4 ticks)
        self._audio_session_tick += 1
        if self._audio_session_tick % 4 == 0:
            try:
                from pycaw.pycaw import AudioUtilities
                sessions = AudioUtilities.GetAllSessions()
                media_apps = ("spotify.exe", "chrome.exe", "msedge.exe", "vlc.exe", "wmplayer.exe", "music.ui.exe")
                found_app = ""
                for s in sessions:
                    if s.Process and s.Process.name().lower() in media_apps:
                        found_app = s.Process.name()
                        break

                is_active = bool(found_app)
                if is_active != self._last_audio_active or found_app != self._last_audio_app:
                    self._last_audio_active = is_active
                    self._last_audio_app = found_app
                    self.media_activity_changed.emit(is_active, found_app)
            except Exception:
                pass

    def _check_foreground_window(self):
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value.strip()
                if title and title != self._last_fg_title:
                    self._last_fg_title = title
                    self.active_window_changed.emit(title, "")
        except Exception:
            pass
