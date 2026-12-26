"""SPIDY Phase B2 — Unified Desktop Context & Freshness-Aware Inspection.

Provides a single, timestamped DesktopContext snapshot and DesktopContextProvider
reusing existing Win32, UI Automation, ScreenVisionService, and ActionVerifier
primitives without blocking the voice or UI event loops.
"""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.wintypes
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class OCRRegion:
    """Normalized OCR bounding-box region across Windows OCR / ScreenVision sources."""

    text: str
    bounding_rect: Tuple[int, int, int, int]  # (x, y, width, height)
    confidence: Optional[float] = None
    source: str = "windows_media_ocr"
    captured_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "bounding_rect": list(self.bounding_rect),
            "confidence": self.confidence,
            "source": self.source,
            "captured_at": self.captured_at,
        }


def normalize_ocr_region(
    raw: Any,
    source: str = "windows_media_ocr",
    offset: Tuple[int, int] = (0, 0),
    captured_at: Optional[float] = None,
) -> Optional[OCRRegion]:
    """Normalize dict / DetectedRegion / OCRRegion into a unified OCRRegion."""
    ts = captured_at if captured_at is not None else time.time()
    ox, oy = offset

    if isinstance(raw, OCRRegion):
        return raw

    if isinstance(raw, dict):
        text = str(raw.get("text") or raw.get("name") or "").strip()
        if not text:
            return None
        if "bounding_rect" in raw and len(raw["bounding_rect"]) == 4:
            rx, ry, rw, rh = [int(v) for v in raw["bounding_rect"]]
        elif "rect" in raw and len(raw["rect"]) == 4:
            rx, ry, rw, rh = [int(v) for v in raw["rect"]]
        elif "box" in raw and len(raw["box"]) == 4:
            rx, ry, rw, rh = [int(v) for v in raw["box"]]
        elif all(k in raw for k in ("x", "y", "w", "h")):
            rx, ry, rw, rh = int(raw["x"]), int(raw["y"]), int(raw["w"]), int(raw["h"])
        else:
            rx, ry, rw, rh = 0, 0, 0, 0
        conf = raw.get("confidence")
        return OCRRegion(
            text=text,
            bounding_rect=(ox + rx, oy + ry, max(0, rw), max(0, rh)),
            confidence=float(conf) if conf is not None else None,
            source=str(raw.get("source") or source),
            captured_at=float(raw.get("captured_at", ts)),
        )

    # Support ScreenVisionService DetectedRegion-like objects
    if hasattr(raw, "text") and hasattr(raw, "box"):
        text = str(getattr(raw, "text") or getattr(raw, "label", "")).strip()
        if not text:
            return None
        box = getattr(raw, "box", [0, 0, 0, 0])
        rx, ry, rw, rh = [int(v) for v in box[:4]] if len(box) >= 4 else (0, 0, 0, 0)
        conf = getattr(raw, "confidence", None)
        return OCRRegion(
            text=text,
            bounding_rect=(ox + rx, oy + ry, max(0, rw), max(0, rh)),
            confidence=float(conf) if conf is not None else None,
            source=source,
            captured_at=ts,
        )

    return None


@dataclass
class DesktopContext:
    """Unified, freshness-aware snapshot of the active Windows desktop."""

    active_hwnd: Optional[int] = None
    pid: Optional[int] = None
    app_name: Optional[str] = None
    window_title: Optional[str] = None
    window_rect: Optional[Tuple[int, int, int, int]] = None  # (left, top, width, height)
    virtual_screen_bounds: Optional[Tuple[int, int, int, int]] = None
    dpi_scale: Optional[float] = None

    uia_elements: Optional[List[Dict[str, Any]]] = None
    ocr_text: Optional[str] = None
    ocr_regions: List[OCRRegion] = field(default_factory=list)

    screenshot_bytes: Optional[bytes] = None
    screenshot_b64: Optional[str] = None
    screenshot_size: Optional[Tuple[int, int]] = None
    screenshot_format: Optional[str] = None
    screenshot_display: Optional[Any] = None
    screenshot_source: Optional[str] = None
    capture_status: str = "not_requested"

    screenshot_captured_at: Optional[float] = None
    uia_captured_at: Optional[float] = None

    browser_url: Optional[str] = None
    browser_title: Optional[str] = None

    captured_at: float = field(default_factory=time.time)
    confidence: float = 0.0
    collection_errors: List[str] = field(default_factory=list)

    def is_fresh(self, max_age_sec: float = 2.0, now: Optional[float] = None) -> bool:
        """Return True when the context capture timestamp is within max_age_sec."""
        if max_age_sec <= 0:
            return False
        cur = now if now is not None else time.time()
        age = cur - self.captured_at
        return 0.0 <= age <= max_age_sec

    def is_screenshot_fresh(self, max_age_sec: float = 2.0, now: Optional[float] = None) -> bool:
        """Return True only when a screenshot exists and was captured within max_age_sec."""
        if self.screenshot_captured_at is None or self.screenshot_bytes is None:
            return False
        if max_age_sec <= 0:
            return False
        cur = now if now is not None else time.time()
        age = cur - self.screenshot_captured_at
        return 0.0 <= age <= max_age_sec

    def validate_focus(
        self,
        foreground_provider: Optional[Callable[[], Tuple[int, str, int]]] = None,
        window_valid_fn: Optional[Callable[[int], bool]] = None,
    ) -> Tuple[bool, str]:
        """Verify that the original foreground HWND is still valid and focused."""
        if not self.active_hwnd:
            return False, "No active foreground HWND recorded in context."

        if window_valid_fn is None:
            window_valid_fn = _default_is_window_valid
        if not window_valid_fn(self.active_hwnd):
            return False, f"Target window HWND {hex(self.active_hwnd)} is no longer valid."

        if foreground_provider is None:
            from action_verifier import ActionVerifier
            foreground_provider = ActionVerifier.get_foreground_window_info

        cur_hwnd, cur_title, _ = foreground_provider()
        if not cur_hwnd:
            return False, "Current foreground window is unavailable."
        if int(cur_hwnd) != int(self.active_hwnd):
            return (
                False,
                f"Foreground focus changed from HWND {hex(self.active_hwnd)} ('{self.window_title or ''}') "
                f"to HWND {hex(cur_hwnd)} ('{cur_title}').",
            )
        return True, "Focus matches captured DesktopContext."

    def is_valid_for_action(
        self,
        max_age_sec: float = 2.0,
        now: Optional[float] = None,
        foreground_provider: Optional[Callable[[], Tuple[int, str, int]]] = None,
        window_valid_fn: Optional[Callable[[int], bool]] = None,
        require_fresh_screenshot: bool = False,
    ) -> Tuple[bool, str]:
        """Combined freshness and focus validation gate before desktop interaction."""
        if not self.is_fresh(max_age_sec=max_age_sec, now=now):
            return False, f"DesktopContext is stale (exceeded {max_age_sec}s TTL)."
        if require_fresh_screenshot and not self.is_screenshot_fresh(max_age_sec=max_age_sec, now=now):
            return False, "Screenshot data is missing or stale."
        return self.validate_focus(foreground_provider=foreground_provider, window_valid_fn=window_valid_fn)

    def to_dict(self, include_screenshot_bytes: bool = False) -> Dict[str, Any]:
        data: Dict[str, Any] = {
            "active_hwnd": self.active_hwnd,
            "pid": self.pid,
            "app_name": self.app_name,
            "window_title": self.window_title,
            "window_rect": list(self.window_rect) if self.window_rect else None,
            "virtual_screen_bounds": list(self.virtual_screen_bounds) if self.virtual_screen_bounds else None,
            "dpi_scale": self.dpi_scale,
            "uia_element_count": len(self.uia_elements) if self.uia_elements is not None else None,
            "uia_elements": self.uia_elements,
            "ocr_text": self.ocr_text,
            "ocr_regions": [r.to_dict() for r in self.ocr_regions],
            "has_screenshot": self.screenshot_bytes is not None,
            "screenshot_size": list(self.screenshot_size) if self.screenshot_size else None,
            "screenshot_format": self.screenshot_format,
            "screenshot_display": self.screenshot_display,
            "screenshot_source": self.screenshot_source,
            "capture_status": self.capture_status,
            "screenshot_captured_at": self.screenshot_captured_at,
            "uia_captured_at": self.uia_captured_at,
            "browser_url": self.browser_url,
            "browser_title": self.browser_title,
            "captured_at": self.captured_at,
            "confidence": self.confidence,
            "collection_errors": list(self.collection_errors),
        }
        if include_screenshot_bytes and self.screenshot_bytes is not None:
            data["screenshot_b64"] = self.screenshot_b64
        return data


def _default_is_window_valid(hwnd: int) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        return bool(ctypes.windll.user32.IsWindow(int(hwnd)))
    except Exception:
        return False


def _default_get_window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        rect = ctypes.wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(int(hwnd), ctypes.byref(rect)):
            return (
                int(rect.left),
                int(rect.top),
                max(0, int(rect.right - rect.left)),
                max(0, int(rect.bottom - rect.top)),
            )
    except Exception:
        pass
    return None


def _default_get_dpi_scale(hwnd: Optional[int]) -> Optional[float]:
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        if hwnd and hasattr(user32, "GetDpiForWindow"):
            dpi = int(user32.GetDpiForWindow(int(hwnd)))
            if dpi > 0:
                return round(dpi / 96.0, 3)
        if hasattr(user32, "GetDpiForSystem"):
            dpi = int(user32.GetDpiForSystem())
            if dpi > 0:
                return round(dpi / 96.0, 3)
    except Exception:
        pass
    return None


def _default_get_app_name(pid: Optional[int]) -> Optional[str]:
    if not pid or pid <= 0:
        return None
    try:
        import psutil
        return psutil.Process(int(pid)).name()
    except Exception:
        return None


def _default_ocr_with_regions(png_bytes: bytes, captured_at: float) -> Tuple[str, List[OCRRegion]]:
    """Run Windows Media OCR and return (joined_text, normalized OCRRegions) without blocking caller."""
    if sys.platform != "win32" or not png_bytes:
        return "", []
    tmp_path = os.path.abspath(
        os.path.join(tempfile.gettempdir(), f"spidy_ctx_ocr_{os.getpid()}_{int(captured_at * 1000)}.png")
    )
    try:
        with open(tmp_path, "wb") as f:
            f.write(png_bytes)

        ps_script = f"""
        Add-Type -AssemblyName System.Runtime.WindowsRuntime
        $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
        $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
        $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
        function Await($WinRtTask, $ResultType) {{
            $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
            $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
            $netTask = $asTask.Invoke($null, @($WinRtTask))
            $netTask.Wait(-1) | Out-Null
            return $netTask.Result
        }}
        $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{tmp_path}')) ([Windows.Storage.StorageFile])
        $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
        $ocrResult = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $items = @()
        foreach ($line in $ocrResult.Lines) {{
            foreach ($w in $line.Words) {{
                $items += @{{
                    text = $w.Text
                    x = [int]$w.BoundingRect.X
                    y = [int]$w.BoundingRect.Y
                    w = [int]$w.BoundingRect.Width
                    h = [int]$w.BoundingRect.Height
                }}
            }}
        }}
        $stream.Dispose()
        [PSCustomObject]@{{
            text = ($ocrResult.Text -replace '\\r?\\n', ' ').Trim()
            words = $items
        }} | ConvertTo-Json -Depth 4 -Compress
        """
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        if proc.returncode == 0 and proc.stdout.strip():
            payload = json.loads(proc.stdout.strip())
            raw_words = payload.get("words") or []
            if isinstance(raw_words, dict):
                raw_words = [raw_words]
            regions: List[OCRRegion] = []
            for item in raw_words:
                reg = normalize_ocr_region(item, source="windows_media_ocr", captured_at=captured_at)
                if reg is not None:
                    regions.append(reg)
            return str(payload.get("text") or "").strip(), regions
    except Exception:
        pass
    finally:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass
    return "", []


class DesktopContextProvider:
    """Collects a unified DesktopContext snapshot on demand without blocking event loops."""

    def __init__(
        self,
        clock: Callable[[], float] = time.time,
        foreground_fn: Optional[Callable[[], Tuple[int, str, int]]] = None,
        app_name_fn: Optional[Callable[[Optional[int]], Optional[str]]] = None,
        window_rect_fn: Optional[Callable[[int], Optional[Tuple[int, int, int, int]]]] = None,
        window_valid_fn: Optional[Callable[[int], bool]] = None,
        virtual_bounds_fn: Optional[Callable[[], Tuple[int, int, int, int]]] = None,
        dpi_fn: Optional[Callable[[Optional[int]], Optional[float]]] = None,
        uia_inspect_fn: Optional[Callable[..., Any]] = None,
        native_uia_fn: Optional[Callable[..., Any]] = None,
        screenshot_fn: Optional[Callable[[], Tuple[bytes, str, Tuple[int, int]]]] = None,
        native_capture_fn: Optional[Callable[..., Any]] = None,
        ocr_fn: Optional[Callable[[bytes, float], Tuple[str, List[OCRRegion]]]] = None,
        browser_state_fn: Optional[Callable[[], Tuple[Optional[str], Optional[str]]]] = None,
    ):
        self._clock = clock
        self._foreground_fn = foreground_fn
        self._app_name_fn = app_name_fn or _default_get_app_name
        self._window_rect_fn = window_rect_fn or _default_get_window_rect
        self._window_valid_fn = window_valid_fn or _default_is_window_valid
        self._virtual_bounds_fn = virtual_bounds_fn
        self._dpi_fn = dpi_fn or _default_get_dpi_scale
        self._uia_inspect_fn = uia_inspect_fn
        self._native_uia_fn = native_uia_fn
        self._screenshot_fn = screenshot_fn
        self._native_capture_fn = native_capture_fn
        self._ocr_fn = ocr_fn or _default_ocr_with_regions
        self._browser_state_fn = browser_state_fn

    def _get_foreground(self) -> Tuple[int, str, int]:
        if self._foreground_fn is not None:
            return self._foreground_fn()
        from action_verifier import ActionVerifier
        return ActionVerifier.get_foreground_window_info()

    def _get_virtual_bounds(self) -> Optional[Tuple[int, int, int, int]]:
        if self._virtual_bounds_fn is not None:
            return self._virtual_bounds_fn()
        from ui_automation import WindowsUIAutomation
        return WindowsUIAutomation.get_virtual_screen_bounds()

    def _get_browser_context_nonblocking(self) -> Tuple[Optional[str], Optional[str]]:
        if self._browser_state_fn is not None:
            return self._browser_state_fn()
        try:
            import browser_agent
            page = getattr(browser_agent, "_active_page", None)
            if page is not None and not page.is_closed():
                return getattr(page, "url", None), None
        except Exception:
            pass
        return None, None

    async def capture_context(
        self,
        include_uia: bool = False,
        include_screenshot: bool = False,
        include_ocr: bool = False,
        max_uia_elements: int = 50,
        target_window: Optional[str] = None,
    ) -> DesktopContext:
        """Capture a unified DesktopContext snapshot, collecting expensive subsystems only if requested."""
        errors: List[str] = []
        captured_at = float(self._clock())

        hwnd: Optional[int] = None
        title: Optional[str] = None
        pid: Optional[int] = None
        app_name: Optional[str] = None
        win_rect: Optional[Tuple[int, int, int, int]] = None
        virtual_bounds: Optional[Tuple[int, int, int, int]] = None
        dpi_scale: Optional[float] = None

        # 1. Foreground window & OS geometry (fast Win32 calls offloaded to thread)
        try:
            fg_hwnd, fg_title, fg_pid = await asyncio.to_thread(self._get_foreground)
            if fg_hwnd and self._window_valid_fn(int(fg_hwnd)):
                hwnd = int(fg_hwnd)
                title = fg_title or None
                pid = int(fg_pid) if fg_pid else None
                app_name = await asyncio.to_thread(self._app_name_fn, pid)
                win_rect = await asyncio.to_thread(self._window_rect_fn, hwnd)
            else:
                errors.append("No accessible foreground window detected.")
        except Exception as exc:
            errors.append(f"Foreground window inspection failed: {exc}")

        try:
            virtual_bounds = await asyncio.to_thread(self._get_virtual_bounds)
        except Exception as exc:
            errors.append(f"Virtual screen bounds lookup failed: {exc}")

        try:
            dpi_scale = await asyncio.to_thread(self._dpi_fn, hwnd)
        except Exception as exc:
            errors.append(f"DPI scale lookup failed: {exc}")

        # 2. Optional UI Automation elements
        uia_elements: Optional[List[Dict[str, Any]]] = None
        uia_ts: Optional[float] = None
        if include_uia:
            try:
                used_native_uia = False
                res = None
                if self._uia_inspect_fn is not None:
                    res = self._uia_inspect_fn(target_window=target_window, max_elements=max_uia_elements)
                    if asyncio.iscoroutine(res):
                        res = await res
                elif self._native_uia_fn is not None:
                    used_native_uia = True
                    res = self._native_uia_fn(app=target_window)
                    if asyncio.iscoroutine(res):
                        res = await res
                else:
                    try:
                        from computer_use.freefall_worker import get_computer_control_worker
                        worker = get_computer_control_worker()
                        if worker.is_ready and worker.bridge is not None:
                            native_res = await worker.bridge.request_uia_query(app=target_window)
                            if isinstance(native_res, dict) and native_res.get("ok") and native_res.get("elements"):
                                used_native_uia = True
                                res = native_res
                    except Exception:
                        used_native_uia = False

                    if not used_native_uia:
                        from ui_automation import windows_ui_automation
                        res = await windows_ui_automation.inspect_window_elements(
                            target_window=target_window,
                            max_elements=max_uia_elements,
                        )

                if used_native_uia:
                    if isinstance(res, dict) and res.get("ok"):
                        elems = list(res.get("elements") or [])
                        uia_elements = [e for e in elems if not e.get("is_password")][:max_uia_elements]
                        uia_ts = float(res.get("captured_at") or self._clock())
                    else:
                        err = res.get("error") if isinstance(res, dict) else "Native UI inspection failed."
                        errors.append(str(err))
                elif isinstance(res, dict) and res.get("success"):
                    elems = list(res.get("elements") or [])
                    uia_elements = [e for e in elems if not e.get("is_password")][:max_uia_elements]
                    uia_ts = float(self._clock())
                elif isinstance(res, list):
                    uia_elements = [e for e in res if not (isinstance(e, dict) and e.get("is_password"))][:max_uia_elements]
                    uia_ts = float(self._clock())
                else:
                    err = res.get("error") if isinstance(res, dict) else "UIA inspection returned unsuccessful result."
                    errors.append(str(err))
            except Exception as exc:
                errors.append(f"UI Automation inspection failed: {exc}")

        # 3. Optional Screenshot & OCR (never capture unless requested)
        screenshot_bytes: Optional[bytes] = None
        screenshot_b64: Optional[str] = None
        screenshot_size: Optional[Tuple[int, int]] = None
        screenshot_format: Optional[str] = None
        screenshot_display: Optional[Any] = None
        screenshot_source: Optional[str] = None
        capture_status: str = "not_requested"
        screenshot_ts: Optional[float] = None
        ocr_text: Optional[str] = None
        ocr_regions: List[OCRRegion] = []

        if include_screenshot or include_ocr:
            try:
                used_native = False
                native_res: Optional[Dict[str, Any]] = None

                if self._native_capture_fn is not None:
                    used_native = True
                    res = self._native_capture_fn()
                    native_res = await res if asyncio.iscoroutine(res) else res
                elif self._screenshot_fn is None:
                    try:
                        from computer_use.freefall_worker import get_computer_control_worker
                        worker = get_computer_control_worker()
                        if worker.is_ready and worker.bridge is not None:
                            used_native = True
                            native_res = await worker.bridge.request_capture()
                    except Exception:
                        used_native = False

                if used_native:
                    if isinstance(native_res, dict) and native_res.get("ok") and native_res.get("image_bytes"):
                        raw_bytes = bytes(native_res["image_bytes"])
                        from io import BytesIO
                        import base64
                        from PIL import Image

                        with Image.open(BytesIO(raw_bytes)) as im:
                            im.load()
                            w, h = im.size
                            thumb = im.copy()
                            thumb.thumbnail((512, 512))
                            tbuf = BytesIO()
                            thumb.save(tbuf, format="JPEG", quality=80)
                            thumb_b64 = base64.b64encode(tbuf.getvalue()).decode("ascii")

                        screenshot_ts = float(native_res.get("captured_at") or self._clock())
                        screenshot_size = (w, h)
                        screenshot_format = str(native_res.get("image_format") or "jpeg")
                        screenshot_display = native_res.get("display")
                        screenshot_source = "native_capture"
                        capture_status = "captured"
                        if native_res.get("scale") is not None and dpi_scale is None:
                            dpi_scale = float(native_res["scale"])
                        if include_screenshot:
                            screenshot_bytes = raw_bytes
                            screenshot_b64 = thumb_b64
                        png_bytes = raw_bytes
                    else:
                        capture_status = "cancelled" if (isinstance(native_res, dict) and native_res.get("cancelled")) else "failed"
                        err_msg = (
                            native_res.get("error")
                            if isinstance(native_res, dict) and native_res.get("error")
                            else "Native screen capture failed."
                        )
                        errors.append(f"Screenshot capture failed: {err_msg}")
                        png_bytes = b""
                else:
                    if self._screenshot_fn is not None:
                        png_bytes, thumb_b64, orig_size = await asyncio.to_thread(self._screenshot_fn)
                    else:
                        from screen_vision import ScreenVisionService
                        svc = ScreenVisionService()
                        png_bytes, thumb_b64, orig_size = await asyncio.to_thread(svc.capture_screenshot)
                    screenshot_ts = float(self._clock())
                    if include_screenshot:
                        screenshot_bytes = png_bytes
                        screenshot_b64 = thumb_b64
                    screenshot_size = orig_size
                    screenshot_format = "png"
                    screenshot_source = "screen_vision"
                    capture_status = "captured" if png_bytes else "failed"

                if include_ocr and png_bytes:
                    try:
                        text_out, regions_out = await asyncio.to_thread(self._ocr_fn, png_bytes, screenshot_ts)
                        ocr_text = text_out or ""
                        ocr_regions = [
                            r if isinstance(r, OCRRegion) else normalize_ocr_region(r, captured_at=screenshot_ts)
                            for r in (regions_out or [])
                        ]
                        ocr_regions = [r for r in ocr_regions if r is not None]
                    except Exception as exc:
                        errors.append(f"OCR extraction failed: {exc}")
            except Exception as exc:
                capture_status = "failed"
                screenshot_bytes = None
                screenshot_b64 = None
                screenshot_ts = None
                errors.append(f"Screenshot capture failed: {exc}")

        # 4. Non-intrusive browser context (only if already open)
        browser_url, browser_title = self._get_browser_context_nonblocking()

        # Compute realistic confidence score based on collected signals
        confidence = 0.0
        if hwnd is not None:
            confidence += 0.5
        if win_rect is not None:
            confidence += 0.2
        if app_name:
            confidence += 0.15
        if virtual_bounds is not None:
            confidence += 0.15
        if errors and confidence > 0.2:
            confidence = max(0.1, round(confidence - 0.1 * min(3, len(errors)), 2))
        else:
            confidence = round(min(1.0, confidence), 2)

        return DesktopContext(
            active_hwnd=hwnd,
            pid=pid,
            app_name=app_name,
            window_title=title,
            window_rect=win_rect,
            virtual_screen_bounds=virtual_bounds,
            dpi_scale=dpi_scale,
            uia_elements=uia_elements,
            ocr_text=ocr_text,
            ocr_regions=ocr_regions,
            screenshot_bytes=screenshot_bytes,
            screenshot_b64=screenshot_b64,
            screenshot_size=screenshot_size,
            screenshot_format=screenshot_format,
            screenshot_display=screenshot_display,
            screenshot_source=screenshot_source,
            capture_status=capture_status,
            screenshot_captured_at=screenshot_ts,
            uia_captured_at=uia_ts,
            browser_url=browser_url,
            browser_title=browser_title,
            captured_at=captured_at,
            confidence=confidence,
            collection_errors=errors,
        )


desktop_context_provider = DesktopContextProvider()
