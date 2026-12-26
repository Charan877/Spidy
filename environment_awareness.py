"""
SPIDY Voice — Dynamic Environment & System Awareness Service
=============================================================
Authoritative, dynamic probing of the local Windows environment:
- Accurate Windows OS version/build detection (dynamically distinguishes Windows 11
  from Windows 10 by build number >= 22000, build 26300+, edition, architecture).
- Hardware awareness: CPU model and core counts, RAM total and available, GPU if accessible.
- Display awareness: Screen work area (excluding taskbar), DPI scale factor, resolution.
- Device availability: Audio outputs, microphone input readiness, camera presence.
- Python runtime & process context.

Authoritative principle:
Current live detection ALWAYS overrides stale historical or hardcoded assumptions.
"""

import ctypes
import os
import platform
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import psutil


@dataclass
class EnvironmentProfile:
    """Consolidated profile of the host machine environment."""
    os_name: str
    os_version: str
    os_build: int
    is_windows_11: bool
    architecture: str
    processor: str
    cpu_cores_physical: int
    cpu_cores_logical: int
    ram_total_gb: float
    ram_available_gb: float
    gpu_name: str
    display_resolution: str
    dpi_scaling: float
    work_area: Tuple[int, int, int, int]  # (left, top, width, height)
    has_microphone: bool
    has_camera: bool
    python_version: str
    python_executable: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        return (
            f"{self.os_name} Build {self.os_build} ({self.architecture}) | "
            f"CPU: {self.processor} ({self.cpu_cores_logical} cores) | "
            f"RAM: {self.ram_total_gb}GB ({self.ram_available_gb}GB free) | "
            f"Display: {self.display_resolution} @ {self.dpi_scaling * 100:.0f}% DPI | "
            f"Mic: {'Yes' if self.has_microphone else 'No'} | "
            f"Cam: {'Yes' if self.has_camera else 'No'}"
        )


class EnvironmentAwarenessService:
    """Authoritative local environment detection."""

    def __init__(self):
        self._cached_profile: Optional[EnvironmentProfile] = None

    def detect(self, force_refresh: bool = False) -> EnvironmentProfile:
        """Dynamically detect and return the live host system profile."""
        if self._cached_profile is not None and not force_refresh:
            return self._cached_profile

        # 1. OS & Build Detection (Accurately resolve Windows 11 vs 10)
        sys_name = platform.system()
        build_num = 0
        is_win11 = False
        os_name = sys_name

        if sys_name == "Windows":
            try:
                win_ver = sys.getwindowsversion()
                build_num = win_ver.build
                # Microsoft Windows 11 build threshold is >= 22000
                is_win11 = build_num >= 22000
                os_name = "Windows 11" if is_win11 else "Windows 10"
            except Exception:
                build_num = 0
                is_win11 = False
                os_name = f"Windows {platform.release()}"
        else:
            os_name = f"{sys_name} {platform.release()}"

        os_version = f"{platform.version()} (Build {build_num})" if build_num else platform.version()
        arch = platform.machine() or "x86_64"
        processor = platform.processor() or "Modern Multicore CPU"

        # 2. CPU & RAM
        cpu_phys = psutil.cpu_count(logical=False) or 1
        cpu_log = psutil.cpu_count(logical=True) or 1
        mem = psutil.virtual_memory()
        ram_total = round(mem.total / (1024**3), 1)
        ram_avail = round(mem.available / (1024**3), 1)

        # 3. GPU Detection (best-effort local query)
        gpu_name = "Integrated / System GPU"
        if sys_name == "Windows":
            try:
                import subprocess
                cmd = "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"
                out = subprocess.check_output(
                    ["powershell", "-NoProfile", "-Command", cmd],
                    stderr=subprocess.DEVNULL,
                    timeout=2.0
                ).decode("utf-8", errors="ignore").strip()
                if out:
                    # Could have multiple GPUs (e.g. Intel + NVIDIA), take primary
                    gpu_name = out.splitlines()[0].strip()
            except Exception:
                pass

        # 4. Display & Work Area & DPI
        display_res = "1920x1080"
        dpi_scale = 1.0
        work_area = (0, 0, 1920, 1040)

        if sys_name == "Windows":
            try:
                user32 = ctypes.windll.user32
                # Get virtual / primary screen size
                scr_w = user32.GetSystemMetrics(0)
                scr_h = user32.GetSystemMetrics(1)
                display_res = f"{scr_w}x{scr_h}"

                # Query working area (excluding taskbar) via SystemParametersInfoW
                # SPI_GETWORKAREA = 0x0030
                class RECT(ctypes.Structure):
                    _fields_ = [
                        ("left", ctypes.c_long),
                        ("top", ctypes.c_long),
                        ("right", ctypes.c_long),
                        ("bottom", ctypes.c_long),
                    ]

                rect = RECT()
                if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                    wa_w = rect.right - rect.left
                    wa_h = rect.bottom - rect.top
                    work_area = (rect.left, rect.top, wa_w, wa_h)

                # Query system DPI
                try:
                    dpi = user32.GetDpiForSystem()
                    dpi_scale = round(dpi / 96.0, 2)
                except Exception:
                    dpi_scale = 1.0
            except Exception:
                pass

        # 5. Audio & Microphone availability
        has_mic = False
        try:
            import speech_recognition as sr
            mics = sr.Microphone.list_microphone_names()
            has_mic = len(mics) > 0
        except Exception:
            has_mic = False

        # 6. Camera availability
        has_cam = False
        try:
            import cv2
            cap = cv2.VideoCapture(0)
            if cap is not None and cap.isOpened():
                has_cam = True
                cap.release()
        except Exception:
            has_cam = False

        profile = EnvironmentProfile(
            os_name=os_name,
            os_version=os_version,
            os_build=build_num,
            is_windows_11=is_win11,
            architecture=arch,
            processor=processor,
            cpu_cores_physical=cpu_phys,
            cpu_cores_logical=cpu_log,
            ram_total_gb=ram_total,
            ram_available_gb=ram_avail,
            gpu_name=gpu_name,
            display_resolution=display_res,
            dpi_scaling=dpi_scale,
            work_area=work_area,
            has_microphone=has_mic,
            has_camera=has_cam,
            python_version=platform.python_version(),
            python_executable=sys.executable,
        )

        self._cached_profile = profile
        return profile

    def _probe_windows_geolocation_sync(self, timeout_sec: float = 2.5) -> Dict[str, Any]:
        """
        Attempt to retrieve exact coordinates from Windows Location Services
        (System.Device.Location.GeoCoordinateWatcher).
        """
        if platform.system() != "Windows":
            return {"available": False, "status": "NonWindows"}
        try:
            import subprocess
            wait_iters = max(2, int(timeout_sec / 0.25))
            ps_script = (
                "Add-Type -AssemblyName System.Device; "
                "$w = New-Object System.Device.Location.GeoCoordinateWatcher([System.Device.Location.GeoPositionAccuracy]::Default); "
                "$w.Start(); "
                f"$i = 0; while ($w.Status -ne 'Ready' -and $w.Permission -ne 'Denied' -and $i -lt {wait_iters}) {{ Start-Sleep -Milliseconds 250; $i++ }}; "
                "$p = $w.Position.Location; "
                "Write-Output \"$($w.Permission)|$($w.Status)|$($p.IsUnknown)|$($p.Latitude)|$($p.Longitude)|$($p.HorizontalAccuracy)\"; "
                "$w.Stop()"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                stderr=subprocess.DEVNULL,
                timeout=timeout_sec + 2.0,
            ).decode("utf-8", errors="ignore").strip()
            parts = out.splitlines()[-1].strip().split("|") if out else []
            if len(parts) >= 5:
                perm, status, is_unknown, lat_s, lon_s = parts[0], parts[1], parts[2], parts[3], parts[4]
                acc_s = parts[5] if len(parts) > 5 else ""
                if perm == "Granted" and status == "Ready" and is_unknown.lower() == "false":
                    lat = float(lat_s)
                    lon = float(lon_s)
                    acc = float(acc_s) if acc_s and acc_s.lower() != "nan" else None
                    return {
                        "available": True,
                        "permission": perm,
                        "status": status,
                        "latitude": lat,
                        "longitude": lon,
                        "accuracy_meters": acc,
                    }
                return {
                    "available": False,
                    "permission": perm,
                    "status": status,
                    "reason": f"Windows Location Services status={status}, permission={perm}, is_unknown={is_unknown}",
                }
        except Exception as exc:
            return {"available": False, "status": "Error", "reason": str(exc)}
        return {"available": False, "status": "Unavailable"}

    async def resolve_location_async(self, force_refresh: bool = False) -> Dict[str, Any]:
        """
        Resolve the user's location with strict provenance and confidence labeling:
        1. Primary: Official Windows OS Geolocation API + reverse geocoding (confidence='high', is_exact=True).
        2. Fallback: Multi-provider IP Geolocation consensus (ip-api.com + ipinfo.io) with centroid filtering,
           explicitly labeled as an approximate IP-based network estimate (confidence='approximate_ip', is_exact=False).
        3. Never hallucinates or presents hardcoded config cities or outdated GeoLite centroids (e.g. Chhindwara, MP) as fact.
        """
        import asyncio
        import time
        import httpx

        now = time.time()
        cached = getattr(self, "_cached_location", None)
        cached_ts = getattr(self, "_cached_location_ts", 0.0)
        if cached and not force_refresh and (now - cached_ts) < 300.0:
            return cached

        # 1. Probe Windows Native Geolocation API in background thread
        win_geo = await asyncio.to_thread(self._probe_windows_geolocation_sync, 1.8)
        if win_geo.get("available") and win_geo.get("latitude") is not None and win_geo.get("longitude") is not None:
            lat = float(win_geo["latitude"])
            lon = float(win_geo["longitude"])
            city = ""
            locality = ""
            state = ""
            country = ""
            try:
                async with httpx.AsyncClient(timeout=4.0, follow_redirects=True) as client:
                    rev_url = (
                        f"https://api.bigdatacloud.net/data/reverse-geocode-client"
                        f"?latitude={lat}&longitude={lon}&localityLanguage=en"
                    )
                    resp = await client.get(rev_url)
                    if resp.status_code == 200:
                        data = resp.json()
                        city = data.get("city") or data.get("locality") or ""
                        locality = data.get("locality") or ""
                        state = data.get("principalSubdivision") or ""
                        country = data.get("countryName") or ""
            except Exception:
                pass

            loc_parts = [p for p in [city, state, country] if p]
            loc_str = ", ".join(loc_parts) if loc_parts else f"coordinates ({lat:.4f}, {lon:.4f})"
            res = {
                "success": True,
                "verified": True,
                "action": "get_user_location",
                "is_exact": True,
                "confidence": "high",
                "source": "windows_geolocation",
                "windows_location_status": win_geo.get("status", "Ready"),
                "city": city,
                "locality": locality,
                "state": state,
                "country": country,
                "latitude": lat,
                "longitude": lon,
                "accuracy_meters": win_geo.get("accuracy_meters"),
                "location_label": loc_str,
                "message": f"According to Windows Location Services, your current location is {loc_str}.",
            }
            self._cached_location = res
            self._cached_location_ts = now
            return res

        # 2. Fallback: Multi-provider IP Geolocation with cross-verification
        ip_api_data: Dict[str, Any] = {}
        ipinfo_data: Dict[str, Any] = {}

        async def _fetch_ip_api(client: httpx.AsyncClient):
            try:
                r = await client.get("http://ip-api.com/json", timeout=4.0)
                if r.status_code == 200:
                    d = r.json()
                    if d.get("status") == "success":
                        return d
            except Exception:
                pass
            return {}

        async def _fetch_ipinfo(client: httpx.AsyncClient):
            try:
                r = await client.get("https://ipinfo.io/json", timeout=4.0)
                if r.status_code == 200:
                    return r.json()
            except Exception:
                pass
            return {}

        async with httpx.AsyncClient(timeout=4.5, follow_redirects=True) as client:
            ip_api_data, ipinfo_data = await asyncio.gather(
                _fetch_ip_api(client),
                _fetch_ipinfo(client),
            )

        # Known false geographic country-centroid coordinates in India (22.067, 78.933 -> Chhindwara, Madhya Pradesh)
        def _is_false_centroid(city_name: str, state_name: str) -> bool:
            c_low = (city_name or "").strip().lower()
            s_low = (state_name or "").strip().lower()
            return c_low == "chhindwara" and "madhya pradesh" in s_low

        city_1 = (ip_api_data.get("city") or "").strip()
        state_1 = (ip_api_data.get("regionName") or "").strip()
        country_1 = (ip_api_data.get("country") or "").strip()
        isp_1 = (ip_api_data.get("isp") or ip_api_data.get("org") or "").strip()
        lat_1 = ip_api_data.get("lat")
        lon_1 = ip_api_data.get("lon")
        if _is_false_centroid(city_1, state_1):
            city_1, state_1 = "", ""

        city_2 = (ipinfo_data.get("city") or "").strip()
        state_2 = (ipinfo_data.get("region") or "").strip()
        country_2 = (ipinfo_data.get("country") or "").strip()
        if country_2 == "IN":
            country_2 = "India"
        isp_2 = (ipinfo_data.get("org") or "").strip()
        lat_2, lon_2 = None, None
        if ipinfo_data.get("loc") and "," in str(ipinfo_data.get("loc")):
            try:
                p_lat, p_lon = str(ipinfo_data["loc"]).split(",", 1)
                lat_2, lon_2 = float(p_lat), float(p_lon)
            except Exception:
                pass
        if _is_false_centroid(city_2, state_2):
            city_2, state_2 = "", ""

        primary_city = city_1 or city_2
        secondary_locality = city_2 if (city_2 and city_1 and city_2.lower() != city_1.lower()) else ""
        state = state_1 or state_2
        country = country_1 or country_2
        isp = isp_1 or isp_2
        # Clean ASN prefix from ISP if present
        isp_clean = isp
        if isp_clean.startswith("AS") and " " in isp_clean:
            isp_clean = isp_clean.split(" ", 1)[1].split(",")[0].strip()

        if primary_city or state:
            if secondary_locality:
                city_display = f"{primary_city} ({secondary_locality})"
            else:
                city_display = primary_city

            loc_parts = [p for p in [city_display, state, country] if p]
            loc_str = ", ".join(loc_parts)
            isp_note = f" via {isp_clean}" if isp_clean else ""
            win_status = win_geo.get("status", "NotInitialized")

            msg = (
                f"Based on your network IP address{isp_note}, your approximate location is {loc_str}. "
                f"Note that this is an approximate IP-based estimate because Windows Location Services "
                f"did not provide exact GPS coordinates (status: {win_status})."
            )
            res = {
                "success": True,
                "verified": True,
                "action": "get_user_location",
                "is_exact": False,
                "confidence": "approximate_ip",
                "source": "ip_geolocation",
                "windows_location_status": win_status,
                "city": primary_city,
                "locality": secondary_locality or primary_city,
                "state": state,
                "country": country,
                "isp": isp_clean,
                "latitude": lat_1 if lat_1 is not None else lat_2,
                "longitude": lon_1 if lon_1 is not None else lon_2,
                "location_label": f"{loc_str} (approximate IP location)",
                "message": msg,
            }
            self._cached_location = res
            self._cached_location_ts = now
            return res

        # 3. Honest failure if both Windows Geolocation and IP Geolocation are unavailable
        win_status = win_geo.get("status", "Unavailable")
        return {
            "success": False,
            "verified": False,
            "action": "get_user_location",
            "is_exact": False,
            "confidence": "unverified",
            "source": "none",
            "windows_location_status": win_status,
            "city": "",
            "state": "",
            "country": "",
            "error": "Location could not be verified via Windows Location Services or network IP geolocation.",
            "message": (
                "I cannot verify your current location right now because Windows Location Services "
                f"did not return coordinates (status: {win_status}) and network IP geolocation is unreachable. "
                "You can enable Location Services in Windows Settings > Privacy & security > Location, or tell me your city directly."
            ),
        }


# Global singleton instance
environment_service = EnvironmentAwarenessService()
