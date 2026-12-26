"""
SPIDY_VOICE — Windows Insomnia Sleep Guard & Session Manager

Adapted from and inspired by Insomnia:
https://github.com/krishhgg/Insomnia
Original Author: Krish Garg (c) 2026 (MIT License)

Windows Architecture Adaptation for SPIDY_VOICE:
- macOS `pmset disablesleep 1` -> Windows `kernel32.SetThreadExecutionState`
  (ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED | ES_AWAYMODE_REQUIRED)
- macOS IOKit Power & Thermal -> Windows `kernel32.GetSystemPowerStatus` & `psutil` battery floors
- macOS SIGSTOP / SIGCONT Freeze -> Windows NT `ntdll.NtSuspendProcess` / `NtResumeProcess`
  with strict PID-reuse verification (process creation time & executable name check)
- macOS AudioControl -> Windows Core Audio APIs (pycaw) with previous-mute preservation
- macOS Session Journal & Backstop -> Atomic JSON journal, corrupt record preservation,
  and startup crash recovery
"""

import atexit
import ctypes
import ctypes.wintypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import psutil

logger = logging.getLogger("spidy.insomnia")

# ==============================================================================
# Win32 Power & Execution State Constants
# ==============================================================================

ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_USER_PRESENT = 0x00000004
ES_AWAYMODE_REQUIRED = 0x00000040
ES_CONTINUOUS = 0x80000000

PROCESS_SUSPEND_RESUME = 0x0800
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.wintypes.BYTE),
        ("BatteryFlag", ctypes.wintypes.BYTE),
        ("BatteryLifePercent", ctypes.wintypes.BYTE),
        ("SystemStatusFlag", ctypes.wintypes.BYTE),
        ("BatteryLifeTime", ctypes.wintypes.DWORD),
        ("BatteryFullLifeTime", ctypes.wintypes.DWORD),
    ]


class SessionState(str, Enum):
    IDLE = "IDLE"
    ACTIVE = "ACTIVE"
    EXTENDED = "EXTENDED"
    PAUSED = "PAUSED"
    ENDED = "ENDED"


class EndReason(str, Enum):
    USER_REQUESTED = "USER_REQUESTED"
    DURATION_EXPIRED = "DURATION_EXPIRED"
    BATTERY_FLOOR_CRITICAL = "BATTERY_FLOOR_CRITICAL"
    BATTERY_UNREADABLE = "BATTERY_UNREADABLE"
    SYSTEM_SHUTDOWN = "SYSTEM_SHUTDOWN"
    ERROR = "ERROR"


# ==============================================================================
# 1. Windows Sleep Guard (SetThreadExecutionState)
# ==============================================================================

class WindowsSleepGuard:
    """Manages system execution state to keep Windows awake during agent sessions."""

    def __init__(self):
        self._is_active: bool = False
        self._display_required: bool = True
        self._away_mode: bool = False
        self._lock = threading.Lock()

    def set_awake_state(self, keep_awake: bool, keep_display: bool = True, away_mode: bool = False) -> bool:
        """Configure continuous system and display wakefulness.
        
        Calling with keep_awake=True prevents sleep.
        Calling with keep_awake=False restores standard OS power management.
        """
        with self._lock:
            try:
                kernel32 = ctypes.windll.kernel32
                if keep_awake:
                    flags = ES_CONTINUOUS | ES_SYSTEM_REQUIRED
                    if keep_display:
                        flags |= ES_DISPLAY_REQUIRED
                    if away_mode:
                        flags |= ES_AWAYMODE_REQUIRED

                    prev_state = kernel32.SetThreadExecutionState(flags)
                    self._is_active = (prev_state != 0)
                    self._display_required = keep_display
                    self._away_mode = away_mode
                    logger.info("[spidy:insomnia] Sleep guard ENABLED (flags=0x%08X)", flags)
                    return self._is_active
                else:
                    # Clear continuous flags to restore OS sleep defaults
                    kernel32.SetThreadExecutionState(ES_CONTINUOUS)
                    self._is_active = False
                    logger.info("[spidy:insomnia] Sleep guard DISABLED (OS defaults restored)")
                    return True
            except Exception as e:
                logger.error("[spidy:insomnia] Failed to set execution state: %s", e)
                return False

    def is_active(self) -> bool:
        return self._is_active

    def display_is_required(self) -> bool:
        return self._display_required


# ==============================================================================
# 2. Battery & Thermal Power Monitor (FloorRules equivalent)
# ==============================================================================

@dataclass
class PowerMetrics:
    on_ac_power: bool
    battery_percent: Optional[float]
    battery_saver_active: bool
    battery_life_remaining_sec: Optional[int]
    is_charging: bool
    readable: bool


class WindowsPowerMonitor:
    """Monitors battery charge, AC line, and battery saver state."""

    @staticmethod
    def read_power_metrics() -> PowerMetrics:
        try:
            status = SYSTEM_POWER_STATUS()
            ok = ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
            if ok:
                ac = (status.ACLineStatus == 1)
                percent = float(status.BatteryLifePercent) if status.BatteryLifePercent != 255 else None
                saver = bool(status.SystemStatusFlag & 1)
                charging = bool(status.BatteryFlag & 8) or (ac and percent is not None and percent < 99)
                time_sec = int(status.BatteryLifeTime) if status.BatteryLifeTime != 0xFFFFFFFF else None
                return PowerMetrics(
                    on_ac_power=ac,
                    battery_percent=percent,
                    battery_saver_active=saver,
                    battery_life_remaining_sec=time_sec,
                    is_charging=charging,
                    readable=True,
                )
        except Exception as e:
            logger.warning("[spidy:insomnia] GetSystemPowerStatus failed: %s", e)

        # psutil fallback
        try:
            batt = psutil.sensors_battery()
            if batt:
                return PowerMetrics(
                    on_ac_power=batt.power_plugged if batt.power_plugged is not None else True,
                    battery_percent=float(batt.percent),
                    battery_saver_active=False,
                    battery_life_remaining_sec=int(batt.secsleft) if batt.secsleft > 0 else None,
                    is_charging=bool(batt.power_plugged),
                    readable=True,
                )
        except Exception:
            pass

        return PowerMetrics(
            on_ac_power=True,
            battery_percent=None,
            battery_saver_active=False,
            battery_life_remaining_sec=None,
            is_charging=False,
            readable=False,
        )


class FloorRulesEvaluator:
    """Evaluates battery floors for safe agent sessions (Section 6 of Insomnia spec)."""

    def __init__(self, low_power_floor: float = 20.0, end_floor: float = 10.0):
        self.low_power_floor = low_power_floor
        self.end_floor = end_floor
        self.consecutive_unreadable_count = 0

    def evaluate(self, metrics: PowerMetrics) -> Tuple[Optional[str], Optional[EndReason]]:
        """Returns (action, end_reason) based on current power inputs."""
        if not metrics.readable:
            if not metrics.on_ac_power:
                self.consecutive_unreadable_count += 1
                if self.consecutive_unreadable_count >= 2:
                    return None, EndReason.BATTERY_UNREADABLE
            return None, None

        self.consecutive_unreadable_count = 0

        # When running on battery power (DC)
        if not metrics.on_ac_power and metrics.battery_percent is not None:
            if metrics.battery_percent < self.end_floor:
                return None, EndReason.BATTERY_FLOOR_CRITICAL
            if metrics.battery_percent < self.low_power_floor:
                return "ENABLE_LOW_POWER", None

        return "NOMINAL", None


# ==============================================================================
# 3. Audio Manager (with Pre-Existing Mute Safety)
# ==============================================================================

class WindowsAudioManager:
    """
    Manages audio muting and restoration for sessions and lid events.
    Safety Rule: Never un-mute a device that was ALREADY muted by the user prior to the session.
    """

    def __init__(self):
        self._previously_unmuted_devices: Set[str] = set()
        self._lock = threading.Lock()

    def mute_all_active(self) -> int:
        """Mute active audio output devices, recording only devices that were UNMUTED."""
        with self._lock:
            muted_count = 0
            try:
                from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
                from comtypes import CLSCTX_ALL
                from ctypes import cast, POINTER

                devices = AudioUtilities.GetSpeakers()
                if devices:
                    interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                    volume = cast(interface, POINTER(IAudioEndpointVolume))
                    is_muted = volume.GetMute()
                    dev_id = "default_speakers"
                    if not is_muted:
                        # Only mark for restoration if it was originally unmuted
                        self._previously_unmuted_devices.add(dev_id)
                        volume.SetMute(1, None)
                        muted_count += 1
                        logger.info("[spidy:insomnia] Muted unmuted audio device: %s", dev_id)
                    else:
                        logger.debug("[spidy:insomnia] Device %s already muted; preserving user mute state", dev_id)
            except Exception as e:
                logger.debug("[spidy:insomnia] Core audio muting unavailable: %s", e)
            return muted_count

    def restore_audio(self) -> int:
        """Restore devices that were unmuted prior to session. Preserves preexisting user mutes."""
        with self._lock:
            restored_count = 0
            try:
                from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
                from comtypes import CLSCTX_ALL
                from ctypes import cast, POINTER

                dev_id = "default_speakers"
                if dev_id in self._previously_unmuted_devices:
                    devices = AudioUtilities.GetSpeakers()
                    if devices:
                        interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                        volume = cast(interface, POINTER(IAudioEndpointVolume))
                        volume.SetMute(0, None)
                        restored_count += 1
                        logger.info("[spidy:insomnia] Restored audio device to unmuted: %s", dev_id)
                    self._previously_unmuted_devices.discard(dev_id)
            except Exception as e:
                logger.debug("[spidy:insomnia] Core audio restoration skipped: %s", e)
            return restored_count

    def get_muted_count(self) -> int:
        return len(self._previously_unmuted_devices)


# ==============================================================================
# 4. Lid & Hardware Awareness
# ==============================================================================

class WindowsLidManager:
    """
    Hardware and Windows configuration awareness for laptop lid state.
    Accounts for Modern Standby (S0 Low Power Idle) and Dell XPS 13 Plus 9340 firmware restrictions.
    """

    @staticmethod
    def get_lid_configuration() -> Dict[str, Any]:
        """Query configured Windows lid-close behavior via powercfg."""
        info = {
            "supported": True,
            "current_action": "sleep",
            "can_stay_awake_on_lid_close": False,
            "modern_standby": True,
            "notes": (
                "Dell XPS 13 Plus 9340 uses Windows Modern Standby (S0). "
                "Closing the lid on battery power triggers firmware sleep unless configured "
                "or connected to AC power with external peripherals."
            ),
        }
        try:
            # Query powercfg for GUID_LIDCLOSE_ACTION: 5ca83367-6e45-459f-a27b-476b1d01c936
            out = subprocess.check_output(
                ["powercfg", "/query", "SCHEME_CURRENT", "SUB_BUTTONS", "5ca83367-6e45-459f-a27b-476b1d01c936"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2.0,
            )
            # Setting Index 0 = Do nothing, 1 = Sleep, 2 = Hibernate, 3 = Shut down
            if "0x00000000" in out:
                info["current_action"] = "do_nothing"
                info["can_stay_awake_on_lid_close"] = True
            elif "0x00000001" in out:
                info["current_action"] = "sleep"
            elif "0x00000002" in out:
                info["current_action"] = "hibernate"
        except Exception:
            pass
        return info


# ==============================================================================
# 5. Process Freezer with Strict PID Reuse Verification
# ==============================================================================

@dataclass
class FrozenProcessRecord:
    pid: int
    name: str
    create_time: float


class WindowsProcessFreezer:
    """Suspends resource-heavy background processes with PID-reuse validation."""

    # Built-in protected apps that must NEVER be frozen
    PROTECTED_PROCESS_NAMES: Set[str] = {
        "python.exe", "pythonw.exe", "spidy.exe",
        "code.exe", "cursor.exe", "pycharm64.exe", "devenv.exe",
        "windowsterminal.exe", "powershell.exe", "pwsh.exe", "cmd.exe",
        "explorer.exe", "svchost.exe", "csrss.exe", "dwm.exe", "taskhostw.exe",
        "services.exe", "lsass.exe", "smss.exe", "wininit.exe",
        "zoom.exe", "teams.exe", "chrome.exe", "msedge.exe", "firefox.exe",
    }

    # Default background processes suitable for freezing if user explicitly configures
    DEFAULT_FREEZE_CANDIDATES: Set[str] = {
        "discord.exe", "slack.exe", "whatsapp.exe", "spotify.exe",
        "steam.exe", "epicgameslauncher.exe",
    }

    def __init__(self):
        self._frozen_records: Dict[int, FrozenProcessRecord] = {}
        self._ntdll = ctypes.windll.ntdll
        self._kernel32 = ctypes.windll.kernel32
        self._lock = threading.Lock()

    def suspend_process(self, pid: int) -> bool:
        """Suspend a process by PID using NtSuspendProcess with identity recording."""
        if pid == os.getpid() or pid <= 4:
            return False

        with self._lock:
            try:
                p = psutil.Process(pid)
                pname = p.name().lower()
                create_time = p.create_time()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                return False

            if pname in self.PROTECTED_PROCESS_NAMES:
                logger.warning("[spidy:insomnia] Rejected suspension of protected process: %s (pid=%d)", pname, pid)
                return False

            h_proc = self._kernel32.OpenProcess(PROCESS_SUSPEND_RESUME, False, pid)
            if not h_proc:
                return False

            try:
                status = self._ntdll.NtSuspendProcess(h_proc)
                if status == 0:
                    self._frozen_records[pid] = FrozenProcessRecord(pid=pid, name=pname, create_time=create_time)
                    logger.info("[spidy:insomnia] Suspended process %s (pid=%d)", pname, pid)
                    return True
                return False
            finally:
                self._kernel32.CloseHandle(h_proc)

    def resume_process(self, pid: int) -> bool:
        """Resume a process by PID using NtResumeProcess with strict PID-reuse validation."""
        with self._lock:
            record = self._frozen_records.get(pid)
            if not record:
                return False

            # Verify process identity before resuming to prevent PID reuse errors
            try:
                p = psutil.Process(pid)
                if abs(p.create_time() - record.create_time) > 1.5 or p.name().lower() != record.name:
                    logger.warning(
                        "[spidy:insomnia] PID %d was recycled by another process (%s vs %s); skipping resume",
                        pid, p.name(), record.name
                    )
                    self._frozen_records.pop(pid, None)
                    return False
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                # Process has terminated while suspended
                self._frozen_records.pop(pid, None)
                return False

            h_proc = self._kernel32.OpenProcess(PROCESS_SUSPEND_RESUME, False, pid)
            if not h_proc:
                self._frozen_records.pop(pid, None)
                return False

            try:
                status = self._ntdll.NtResumeProcess(h_proc)
                if status == 0:
                    self._frozen_records.pop(pid, None)
                    logger.info("[spidy:insomnia] Resumed process %s (pid=%d)", record.name, pid)
                    return True
                return False
            finally:
                self._kernel32.CloseHandle(h_proc)

    def freeze_named_processes(self, names: Optional[Set[str]] = None) -> List[int]:
        """Freeze matching non-protected running processes."""
        targets = set(n.lower() for n in names) if names else self.DEFAULT_FREEZE_CANDIDATES
        frozen = []
        for p in psutil.process_iter(["pid", "name"]):
            try:
                pname = (p.info["name"] or "").lower()
                pid = p.info["pid"]
                if pname in targets and pname not in self.PROTECTED_PROCESS_NAMES:
                    if self.suspend_process(pid):
                        frozen.append(pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return frozen

    def resume_all_frozen(self) -> List[int]:
        """Resume all previously suspended processes safely."""
        resumed = []
        with self._lock:
            pids_to_resume = list(self._frozen_records.keys())
        for pid in pids_to_resume:
            if self.resume_process(pid):
                resumed.append(pid)
        return resumed

    def get_frozen_pids(self) -> Set[int]:
        with self._lock:
            return set(self._frozen_records.keys())


# ==============================================================================
# 6. Session Manager & Atomic Recovery Journal
# ==============================================================================

@dataclass
class SessionRecord:
    session_id: str
    state: str
    start_time: float
    duration_seconds: Optional[float]
    end_time: Optional[float]
    keep_display_awake: bool
    audio_muted: bool = False
    frozen_pids: List[int] = field(default_factory=list)
    end_reason: Optional[str] = None


class InsomniaSessionManager:
    """Authoritative Windows power session and sleep guard coordinator for SPIDY."""

    def __init__(self, journal_path: Optional[Path] = None):
        self.journal_path = journal_path or (Path.home() / ".spidy_voice" / "insomnia_session.json")
        self.journal_path.parent.mkdir(parents=True, exist_ok=True)

        self.sleep_guard = WindowsSleepGuard()
        self.power_monitor = WindowsPowerMonitor()
        self.floor_rules = FloorRulesEvaluator()
        self.freezer = WindowsProcessFreezer()
        self.audio_manager = WindowsAudioManager()
        self.lid_manager = WindowsLidManager()

        self._active_session: Optional[SessionRecord] = None
        self._monitor_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._recovery_warnings: List[str] = []

        # Callbacks for status changes
        self.on_session_ended: Optional[Callable[[SessionRecord], Any]] = None

        # Clean recovery at startup & exit backstop
        self._check_and_recover_interrupted_session()
        atexit.register(self.teardown_all)

    def start_session(
        self,
        duration_minutes: Optional[int] = 30,
        keep_display_awake: bool = True,
        mute_audio: bool = False,
        freeze_background_apps: bool = False,
    ) -> Dict[str, Any]:
        """Start an awake session, preventing Windows sleep and supervising battery floors."""
        with self._lock:
            # If already active, extend or update duration
            if self._active_session and self._active_session.state in (SessionState.ACTIVE.value, SessionState.EXTENDED.value):
                if duration_minutes is not None:
                    return self.extend_session(duration_minutes)
                return {"success": True, "message": "Awake session is already active.", "session_id": self._active_session.session_id}

            now = time.time()
            duration_sec = max(60.0, float(duration_minutes * 60.0)) if duration_minutes is not None else None
            end_time = (now + duration_sec) if duration_sec is not None else None
            session_id = f"insomnia_{int(now)}"

            # 1. Enable Windows sleep guard
            ok = self.sleep_guard.set_awake_state(True, keep_display=keep_display_awake)
            if not ok:
                return {"success": False, "error": "Failed to set Windows thread execution state"}

            # 2. Optionally mute audio
            audio_muted = False
            if mute_audio:
                muted_count = self.audio_manager.mute_all_active()
                audio_muted = (muted_count > 0)

            # 3. Optionally freeze background apps
            frozen_pids = []
            if freeze_background_apps:
                frozen_pids = self.freezer.freeze_named_processes()

            # 4. Create session record and persist atomically
            record = SessionRecord(
                session_id=session_id,
                state=SessionState.ACTIVE.value,
                start_time=now,
                duration_seconds=duration_sec,
                end_time=end_time,
                keep_display_awake=keep_display_awake,
                audio_muted=audio_muted,
                frozen_pids=frozen_pids,
            )
            self._active_session = record
            self._save_journal(record)

            # 5. Start monitor thread if timed session or battery monitoring needed
            self._stop_event.clear()
            self._monitor_thread = threading.Thread(
                target=self._session_watcher_loop,
                name="SpidyInsomniaWatcher",
                daemon=True,
            )
            self._monitor_thread.start()

            dur_desc = f"{duration_minutes} minutes" if duration_minutes is not None else "indefinite"
            logger.info("[spidy:insomnia] Started awake session %s for %s", session_id, dur_desc)

            return {
                "success": True,
                "session_id": session_id,
                "duration_minutes": duration_minutes,
                "ends_at_timestamp": record.end_time,
                "keep_display_awake": keep_display_awake,
                "audio_muted": audio_muted,
                "frozen_process_count": len(frozen_pids),
                "message": f"Awake session started for {dur_desc}.",
            }

    def extend_session(self, additional_minutes: int = 15) -> Dict[str, Any]:
        """Add more time to an active awake session."""
        with self._lock:
            if not self._active_session or self._active_session.state not in (SessionState.ACTIVE.value, SessionState.EXTENDED.value):
                # Start new session if none is active
                return self.start_session(duration_minutes=additional_minutes)

            add_sec = max(60.0, float(additional_minutes * 60.0))
            if self._active_session.end_time is not None:
                self._active_session.end_time += add_sec
                if self._active_session.duration_seconds is not None:
                    self._active_session.duration_seconds += add_sec
            else:
                self._active_session.end_time = time.time() + add_sec
                self._active_session.duration_seconds = add_sec

            self._active_session.state = SessionState.EXTENDED.value
            self._save_journal(self._active_session)

            remaining_min = round((self._active_session.end_time - time.time()) / 60.0, 1)
            logger.info("[spidy:insomnia] Extended session by %d min (remaining: %.1f min)", additional_minutes, remaining_min)

            return {
                "success": True,
                "session_id": self._active_session.session_id,
                "added_minutes": additional_minutes,
                "remaining_minutes": max(0.0, remaining_min),
                "ends_at_timestamp": self._active_session.end_time,
                "message": f"Extended awake session by {additional_minutes} minutes. {remaining_min} minutes remaining.",
            }

    def end_session(self, reason: EndReason = EndReason.USER_REQUESTED) -> Dict[str, Any]:
        """Terminate the active awake session cleanly and restore OS power management."""
        with self._lock:
            if not self._active_session:
                # Still ensure power defaults are restored safely
                self.sleep_guard.set_awake_state(False)
                return {"success": True, "message": "No active awake session."}

            self._stop_event.set()
            record = self._active_session
            record.state = SessionState.ENDED.value
            record.end_reason = reason.value if hasattr(reason, "value") else str(reason)

            # 1. Restore Windows sleep defaults
            self.sleep_guard.set_awake_state(False)

            # 2. Restore audio state (respects preexisting user mute)
            restored_audio = self.audio_manager.restore_audio()

            # 3. Resume any frozen processes (with PID validation)
            resumed = self.freezer.resume_all_frozen()

            # 4. Save journal and clear active state
            self._save_journal(record)
            self._active_session = None

            logger.info(
                "[spidy:insomnia] Ended session %s (reason=%s, resumed=%d processes, audio_restored=%d)",
                record.session_id, record.end_reason, len(resumed), restored_audio
            )

            if self.on_session_ended:
                try:
                    self.on_session_ended(record)
                except Exception:
                    pass

            return {
                "success": True,
                "session_id": record.session_id,
                "end_reason": record.end_reason,
                "resumed_process_count": len(resumed),
                "message": "Awake session ended. Standard sleep policies restored.",
            }

    def get_status(self) -> Dict[str, Any]:
        """Query authoritative session status, power metrics, remaining time, and lid state."""
        with self._lock:
            now = time.time()
            metrics = self.power_monitor.read_power_metrics()
            lid_cfg = self.lid_manager.get_lid_configuration()

            if not self._active_session or self._active_session.state not in (SessionState.ACTIVE.value, SessionState.EXTENDED.value):
                return {
                    "is_active": False,
                    "state": SessionState.IDLE.value,
                    "sleep_prevented": self.sleep_guard.is_active(),
                    "power_metrics": asdict(metrics),
                    "lid_configuration": lid_cfg,
                    "recovery_warnings": list(self._recovery_warnings),
                }

            if self._active_session.end_time is not None:
                remaining_sec = max(0.0, self._active_session.end_time - now)
                rem_min = round(remaining_sec / 60.0, 1)
            else:
                remaining_sec = None
                rem_min = None

            return {
                "is_active": True,
                "session_id": self._active_session.session_id,
                "state": self._active_session.state,
                "sleep_prevented": self.sleep_guard.is_active(),
                "remaining_seconds": round(remaining_sec, 1) if remaining_sec is not None else None,
                "remaining_minutes": rem_min,
                "total_duration_minutes": round(self._active_session.duration_seconds / 60.0, 1) if self._active_session.duration_seconds else None,
                "keep_display_awake": self._active_session.keep_display_awake,
                "audio_muted": self._active_session.audio_muted,
                "frozen_process_count": len(self.freezer.get_frozen_pids()),
                "power_metrics": asdict(metrics),
                "lid_configuration": lid_cfg,
                "recovery_warnings": list(self._recovery_warnings),
            }

    def get_recovery_warnings(self) -> List[str]:
        return list(self._recovery_warnings)

    def _session_watcher_loop(self):
        """Background supervisor supervising countdown and battery floors."""
        while not self._stop_event.is_set():
            time.sleep(2.0)
            with self._lock:
                if not self._active_session or self._active_session.state not in (SessionState.ACTIVE.value, SessionState.EXTENDED.value):
                    break

                now = time.time()
                # 1. Check countdown expiry
                if self._active_session.end_time is not None and now >= self._active_session.end_time:
                    logger.info("[spidy:insomnia] Session duration expired.")
                    self._lock.release()
                    try:
                        self.end_session(EndReason.DURATION_EXPIRED)
                    finally:
                        self._lock.acquire()
                    break

                # 2. Check battery floors
                metrics = self.power_monitor.read_power_metrics()
                action, end_reason = self.floor_rules.evaluate(metrics)
                if end_reason:
                    logger.warning("[spidy:insomnia] Session ended by floor rule: %s", end_reason)
                    self._lock.release()
                    try:
                        self.end_session(end_reason)
                    finally:
                        self._lock.acquire()
                    break

    def _save_journal(self, record: SessionRecord):
        """Atomic write to prevent corruption from sudden power loss."""
        tmp_path = self.journal_path.with_suffix(".tmp")
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(asdict(record), f, indent=2)
            os.replace(tmp_path, self.journal_path)
        except Exception as e:
            logger.error("[spidy:insomnia] Failed to atomically save journal: %s", e)

    def _check_and_recover_interrupted_session(self):
        """Idempotent startup recovery restoring power defaults and corrupted journal preservation."""
        if not self.journal_path.exists():
            return

        try:
            with open(self.journal_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (json.JSONDecodeError, OSError) as err:
            # Preserve corrupted recovery records for investigation instead of silently deleting
            corrupt_path = self.journal_path.with_name(f"{self.journal_path.name}.corrupt.{int(time.time())}")
            try:
                os.replace(self.journal_path, corrupt_path)
                warning_msg = f"Corrupted recovery record preserved at {corrupt_path.name}: {err}"
                self._recovery_warnings.append(warning_msg)
                logger.error("[spidy:insomnia] %s", warning_msg)
            except Exception:
                pass
            return

        state = data.get("state")
        if state in (SessionState.ACTIVE.value, SessionState.EXTENDED.value):
            session_id = data.get("session_id", "unnamed")
            logger.warning("[spidy:insomnia] Found unclosed session %s from prior run; executing recovery...", session_id)
            self.sleep_guard.set_awake_state(False)
            self.audio_manager.restore_audio()

            # Attempt to resume any recorded frozen PIDs
            for pid in data.get("frozen_pids", []):
                try:
                    self.freezer.resume_process(pid)
                except Exception:
                    pass

            data["state"] = SessionState.ENDED.value
            data["end_reason"] = "RECOVERED_AFTER_RESTART"
            self._save_journal(SessionRecord(**data))
            self._recovery_warnings.append(f"Session {session_id} was recovered after unexpected restart.")

    def teardown_all(self):
        """Emergency cleanup registered with atexit."""
        try:
            self.sleep_guard.set_awake_state(False)
            self.audio_manager.restore_audio()
            self.freezer.resume_all_frozen()
        except Exception:
            pass


# Authoritative Global Singleton
insomnia_manager = InsomniaSessionManager()
