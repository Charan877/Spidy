"""
SPIDY Voice — Deterministic Local System Awareness & Telemetry

Provides instant local system telemetry without calling external LLMs:
- CPU utilization and core count
- RAM utilization, available, total
- Disk free space and capacity
- Battery status and AC power connection
- Operating system version and architecture
- Active foreground window
- Audio hardware status
"""

import os
import platform
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

import psutil


@dataclass
class SystemTelemetrySnapshot:
    cpu_percent: float
    cpu_count: int
    memory_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disk_percent: float
    disk_free_gb: float
    disk_total_gb: float
    battery_percent: Optional[float]
    battery_plugged: Optional[bool]
    os_name: str
    os_version: str
    active_window: str
    active_app: str
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class SystemTelemetryService:
    """Authoritative deterministic local system telemetry service."""

    def get_snapshot(self) -> SystemTelemetrySnapshot:
        """Capture live system performance and hardware telemetry snapshot."""
        # CPU
        cpu_pct = psutil.cpu_percent(interval=None)
        cpu_cnt = psutil.cpu_count(logical=True) or 1

        # Memory
        mem = psutil.virtual_memory()
        mem_pct = mem.percent
        mem_used_gb = round(mem.used / (1024**3), 1)
        mem_total_gb = round(mem.total / (1024**3), 1)

        # Disk
        disk = psutil.disk_usage("C:\\" if os.name == "nt" else "/")
        disk_pct = disk.percent
        disk_free_gb = round(disk.free / (1024**3), 1)
        disk_total_gb = round(disk.total / (1024**3), 1)

        # Battery
        battery = psutil.sensors_battery()
        bat_pct = round(battery.percent, 1) if battery else None
        bat_plug = battery.power_plugged if battery else None

        # OS
        from environment_awareness import environment_service
        prof = environment_service.detect()
        os_name = prof.os_name
        os_ver = prof.os_version

        # Active window
        active_win = "Desktop"
        active_app = "System"
        try:
            from screen_vision import screen_vision_service
            info = screen_vision_service.get_foreground_window_info()
            active_win = info.get("Title", "Desktop") or "Desktop"
            active_app = info.get("ProcessName", "System") or "System"
        except Exception:
            pass

        return SystemTelemetrySnapshot(
            cpu_percent=cpu_pct,
            cpu_count=cpu_cnt,
            memory_percent=mem_pct,
            memory_used_gb=mem_used_gb,
            memory_total_gb=mem_total_gb,
            disk_percent=disk_pct,
            disk_free_gb=disk_free_gb,
            disk_total_gb=disk_total_gb,
            battery_percent=bat_pct,
            battery_plugged=bat_plug,
            os_name=os_name,
            os_version=os_ver,
            active_window=active_win,
            active_app=active_app,
        )

    def get_spoken_summary(self, metric: Optional[str] = None) -> str:
        """Generate concise, natural spoken answer for deterministic questions."""
        snap = self.get_snapshot()
        m = (metric or "").lower()

        if "cpu" in m or "processor" in m:
            return f"Current CPU utilization is {snap.cpu_percent:.0f} percent across {snap.cpu_count} logical cores."
        if "ram" in m or "memory" in m:
            return f"RAM usage is {snap.memory_percent:.0f} percent, with {snap.memory_used_gb:.1f} of {snap.memory_total_gb:.1f} gigabytes in use."
        if "disk" in m or "storage" in m or "drive" in m:
            return f"The main drive has {snap.disk_free_gb:.1f} gigabytes free out of {snap.disk_total_gb:.1f} gigabytes."
        if "battery" in m or "charge" in m or "power" in m:
            if snap.battery_percent is not None:
                status = "plugged in and charging" if snap.battery_plugged else "on battery power"
                return f"Battery is at {snap.battery_percent:.0f} percent, currently {status}."
            return "This computer is connected to constant AC power."
        if "os" in m or "operating system" in m or "windows" in m:
            return f"You are running {snap.os_name} on this machine."

        # Overall summary
        bat_str = f", battery {snap.battery_percent:.0f}%" if snap.battery_percent is not None else ""
        return f"System status: CPU {snap.cpu_percent:.0f}%, RAM {snap.memory_percent:.0f}%, Disk {snap.disk_free_gb:.0f}GB free{bat_str}."


# Singleton instance
system_telemetry_service = SystemTelemetryService()
