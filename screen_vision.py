"""
SPIDY Voice — Screen Reading & Computer Vision Service

Provides privacy-conscious local desktop vision and screen understanding:
1. Full and regional screenshot capture (PIL.ImageGrab)
2. Native offline Windows Media OCR text recognition
3. Foreground and open window inspection
4. Structured screen representation (active app, text blocks, regions, preview)
5. ScreenVisionSurface data packaging
"""

import base64
import io
import json
import os
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageGrab


@dataclass
class DetectedRegion:
    label: str
    box: List[int]  # [x, y, w, h]
    text: str = ""
    confidence: float = 1.0


@dataclass
class ScreenAnalysisResult:
    application: str
    window_title: str
    summary: str
    extracted_text: str
    open_windows: List[str] = field(default_factory=list)
    detected_regions: List[Dict[str, Any]] = field(default_factory=list)
    thumbnail_b64: str = ""
    timestamp: float = field(default_factory=time.time)
    resolution: Tuple[int, int] = (1920, 1080)
    capture_id: str = ""
    window_hwnd: Optional[int] = None
    window_rect: Optional[Tuple[int, int, int, int]] = None
    capture_scope: str = "foreground_window"
    visual_description: str = ""
    used_multimodal: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ScreenVisionService:
    """Authoritative local screen inspection and computer vision service."""

    def __init__(self):
        self._last_result: Optional[ScreenAnalysisResult] = None

    def capture_screenshot(
        self,
        max_dimension: int = 1280,
        bbox: Optional[Tuple[int, int, int, int]] = None,
    ) -> Tuple[bytes, str, Tuple[int, int]]:
        """Capture screen (or foreground window bbox) as PNG bytes, thumbnail, and dimensions."""
        try:
            img = ImageGrab.grab(bbox=bbox) if bbox is not None else ImageGrab.grab()
        except Exception:
            # Fallback canvas for headless/locked Windows sessions
            img = Image.new("RGB", (1920, 1080), color=(15, 23, 42))

        orig_size = img.size

        # Create full PNG buffer
        full_buf = io.BytesIO()
        img.save(full_buf, format="PNG")
        png_bytes = full_buf.getvalue()

        # Create thumbnail for lightweight UI presentation
        thumb = img.copy()
        thumb.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
        thumb_buf = io.BytesIO()
        thumb.save(thumb_buf, format="JPEG", quality=85)
        thumb_b64 = base64.b64encode(thumb_buf.getvalue()).decode("utf-8")

        return png_bytes, thumb_b64, orig_size

    def get_foreground_window_info(self) -> Dict[str, Any]:
        """Query currently active foreground window details on Windows, skipping SPIDY companion overlay."""
        try:
            cmd = """
            Add-Type @"
                using System;
                using System.Runtime.InteropServices;
                using System.Text;
                public class WinApi {
                    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
                    [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr hWnd, uint uCmd);
                    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
                    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
                    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
                    [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
                    [DllImport("user32.dll", SetLastError=true)] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
                    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
                }
"@
            $hwnd = [WinApi]::GetForegroundWindow()
            $maxHops = 15
            while ($hwnd -ne [IntPtr]::Zero -and $maxHops -gt 0) {
                $isVis = [WinApi]::IsWindowVisible($hwnd)
                $isMin = [WinApi]::IsIconic($hwnd)
                $rect = New-Object WinApi+RECT
                $hasRect = [WinApi]::GetWindowRect($hwnd, [ref]$rect)
                $w = $rect.Right - $rect.Left
                $h = $rect.Bottom - $rect.Top
                $sb = New-Object System.Text.StringBuilder 256
                [WinApi]::GetWindowText($hwnd, $sb, 256) | Out-Null
                $title = $sb.ToString().Trim()
                $pid_out = 0
                [WinApi]::GetWindowThreadProcessId($hwnd, [ref]$pid_out) | Out-Null
                $proc = Get-Process -Id $pid_out -ErrorAction SilentlyContinue
                $procName = if ($proc) { $proc.ProcessName } else { "" }

                if ($isVis -and -not $isMin -and $hasRect -and $w -gt 40 -and $h -gt 40 -and $title -ne "" -and $title -notmatch "SPIDY" -and $title -ne "Program Manager" -and $title -ne "Task Switching") {
                    [PSCustomObject]@{
                        Title = $title
                        ProcessName = $procName
                        PID = $pid_out
                        HWND = [int64]$hwnd
                        Bounds = @($rect.Left, $rect.Top, $rect.Right, $rect.Bottom)
                    } | ConvertTo-Json -Compress
                    exit 0
                }
                $hwnd = [WinApi]::GetWindow($hwnd, 2)
                $maxHops--
            }

            [PSCustomObject]@{
                Title = "Active Desktop"
                ProcessName = "explorer"
                PID = 0
            } | ConvertTo-Json -Compress
            """
            proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=3)
            if proc.returncode == 0 and proc.stdout.strip():
                return json.loads(proc.stdout.strip())
        except Exception:
            pass

        return {"Title": "Active Desktop", "ProcessName": "explorer", "PID": 0}

    def get_visible_windows(self) -> List[str]:
        """List distinct visible application windows, excluding companion overlays."""
        try:
            cmd = "Get-Process | Where-Object { $_.MainWindowTitle -ne '' -and $_.MainWindowTitle -notmatch 'SPIDY' } | Select-Object -ExpandProperty MainWindowTitle -Unique"
            proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=3)
            if proc.returncode == 0 and proc.stdout:
                return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        except Exception:
            pass
        return []

    def perform_windows_ocr(self, png_bytes: bytes) -> str:
        """Execute Windows Native OCR on captured image bytes via WinRT."""
        temp_img_path = os.path.abspath(os.path.join(os.environ.get("TEMP", "."), f"spidy_ocr_{int(time.time()*1000)}.png"))
        try:
            with open(temp_img_path, "wb") as f:
                f.write(png_bytes)

            cmd = f"""
            Add-Type -AssemblyName System.Runtime.WindowsRuntime
            [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
            [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
            [Windows.Media.Ocr.OcrEngine, Windows.Media.Ocr, ContentType=WindowsRuntime] | Out-Null

            $methods = [System.WindowsRuntimeSystemExtensions].GetMethods()
            $asTaskDef = ($methods | Where-Object {{ $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 }})[0]

            function Await-WinRt($asyncOp, $type) {{
                $asTask = $asTaskDef.MakeGenericMethod($type)
                $task = $asTask.Invoke($null, @($asyncOp))
                $task.Wait()
                return $task.Result
            }}

            $file = Await-WinRt ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{temp_img_path}')) ([Windows.Storage.StorageFile])
            $stream = Await-WinRt ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
            $decoder = Await-WinRt ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await-WinRt ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])

            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
            if (-not $engine) {{
                $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language('en-US')))
            }}

            if ($engine) {{
                $ocrResult = Await-WinRt ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
                Write-Output $ocrResult.Text
            }}
            """
            proc = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=12)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception as exc:
            print(f"  [spidy:vision] Native OCR notice: {exc}", flush=True)
        finally:
            if os.path.exists(temp_img_path):
                try:
                    os.remove(temp_img_path)
                except Exception:
                    pass

        return ""

    # Common UI chrome / menu bar tokens to strip from spoken summaries
    _UI_CHROME_NOISE = {
        "file", "edit", "selection", "view", "go", "run", "terminal", "help",
        "minimize", "maximize", "close", "restore", "search", "type here to search",
        "ln", "col", "spaces", "utf-8", "crlf", "lf", "main", "master",
    }

    @classmethod
    def clean_and_filter_ocr_text(cls, raw_ocr: str) -> List[str]:
        """Filter raw OCR text to remove UI chrome, stray symbols, single-letter fragments, and duplicates."""
        if not raw_ocr:
            return []
        import re
        clean_lines: List[str] = []
        seen_lower: set = set()

        for raw_line in raw_ocr.splitlines():
            line = re.sub(r"\s+", " ", raw_line).strip()
            if len(line) < 4:
                continue
            # Calculate alphabetic character ratio
            alpha_count = sum(1 for c in line if c.isalpha())
            if alpha_count < 3 or (alpha_count / float(len(line))) < 0.45:
                continue
            words = [w.strip(".,:;!?()[]{}\"'<>|\\/+-=_*~`") for w in line.split()]
            valid_words = [w for w in words if len(w) >= 2 and any(c.isalpha() for c in w)]
            if len(valid_words) < 2:
                continue
            # Skip pure menu bar chrome lines like "File Edit View Help"
            if all(w.lower() in cls._UI_CHROME_NOISE for w in valid_words):
                continue
            norm = " ".join(valid_words).lower()
            if norm in seen_lower:
                continue
            seen_lower.add(norm)
            clean_lines.append(" ".join(w for w in line.split() if len(w) > 1 or w.isalnum()))

        return clean_lines

    @staticmethod
    def humanize_app_name(app_name: str, win_title: str = "") -> str:
        raw = (app_name or "").strip().lower()
        mapping = {
            "code": "Visual Studio Code",
            "chrome": "Google Chrome",
            "msedge": "Microsoft Edge",
            "firefox": "Firefox",
            "notepad": "Notepad",
            "explorer": "File Explorer",
            "windowsterminal": "Windows Terminal",
            "powershell": "PowerShell",
            "cmd": "Command Prompt",
            "python": "SPIDY Desktop Companion",
            "taskmgr": "Task Manager",
            "calc": "Calculator",
            "applicationframehost": "Windows App",
        }
        for key, friendly in mapping.items():
            if raw == key or raw.startswith(key):
                return friendly
        if win_title and " - " in win_title:
            suffix = win_title.split(" - ")[-1].strip()
            if len(suffix) >= 3:
                return suffix
        return app_name or "Desktop"

    @classmethod
    def build_human_summary(
        cls,
        app_name: str,
        win_title: str,
        clean_lines: List[str],
        open_windows: List[str],
        question: Optional[str] = None,
    ) -> str:
        """Synthesize a concise, natural 1-to-3 sentence human summary of the screen."""
        friendly_app = cls.humanize_app_name(app_name, win_title)
        clean_title = (win_title or "").strip()
        if " - " in clean_title:
            primary_topic = clean_title.split(" - ")[0].strip()
        else:
            primary_topic = clean_title

        sentences: List[str] = []
        if clean_title and clean_title.lower() not in ("desktop", "active desktop", "program manager"):
            if primary_topic and primary_topic.lower() != friendly_app.lower():
                sentences.append(f"You have {friendly_app} open to {primary_topic}.")
            else:
                sentences.append(f"You are currently looking at {friendly_app}.")
        else:
            sentences.append("You're looking at your main Windows desktop.")

        # Detect if there is an error/warning dialog or salient content in the cleaned OCR lines
        error_lines = [
            l for l in clean_lines
            if any(k in l.lower() for k in ("error", "exception", "failed", "warning", "cannot", "denied", "not found", "traceback"))
        ]
        q_low = (question or "").lower()
        if error_lines and ("error" in q_low or "wrong" in q_low or "problem" in q_low or len(error_lines) > 0):
            top_err = error_lines[0][:140].rstrip(".")
            sentences.append(f"There is a notice or error visible on screen mentioning: {top_err}.")
        elif clean_lines:
            # Pick the most informative 1-2 content lines (excluding the window title itself)
            informative = [
                l for l in clean_lines
                if len(l.split()) >= 3 and (not primary_topic or primary_topic.lower() not in l.lower())
            ]
            if not informative:
                informative = clean_lines[:2]
            top_points = "; ".join(l[:100].rstrip(".") for l in informative[:2])
            if top_points:
                sentences.append(f"The main content on screen focuses on {top_points}.")
        elif open_windows:
            other_wins = [w.split(" - ")[-1].strip() for w in open_windows[:3] if w != win_title]
            if other_wins:
                sentences.append(f"You also have {', '.join(other_wins)} open in the background.")

        return " ".join(sentences)

    def analyze_screen(self, question: Optional[str] = None) -> ScreenAnalysisResult:
        """Capture foreground window (with desktop fallback), filter OCR noise, and associate single capture_id."""
        t0 = time.perf_counter()
        capture_id = f"cap_{uuid.uuid4().hex[:10]}"
        fg_info = self.get_foreground_window_info()
        open_windows = self.get_visible_windows()

        raw_bounds = fg_info.get("Bounds")
        bbox: Optional[Tuple[int, int, int, int]] = None
        capture_scope = "desktop"
        if isinstance(raw_bounds, (list, tuple)) and len(raw_bounds) == 4:
            l, t, r, b = [int(v) for v in raw_bounds]
            if (r - l) > 40 and (b - t) > 40:
                bbox = (l, t, r, b)
                capture_scope = "foreground_window"

        png_bytes, thumb_b64, resolution = self.capture_screenshot(bbox=bbox)
        ocr_text = self.perform_windows_ocr(png_bytes)
        clean_lines = self.clean_and_filter_ocr_text(ocr_text)

        app_name = fg_info.get("ProcessName") or "System"
        win_title = fg_info.get("Title") or "Desktop"
        win_hwnd = fg_info.get("HWND")

        if ocr_text and clean_lines:
            final_extracted_text = "\n".join(clean_lines)
        elif ocr_text:
            final_extracted_text = ocr_text.strip()
        else:
            final_extracted_text = "VISION_OCR_EMPTY"

        summary = self.build_human_summary(
            app_name=app_name,
            win_title=win_title,
            clean_lines=clean_lines,
            open_windows=open_windows,
            question=question,
        )

        detected_regions = []
        if win_title:
            detected_regions.append({
                "label": "Active Window",
                "text": win_title,
                "app": self.humanize_app_name(app_name, win_title),
            })
        if clean_lines:
            for l in clean_lines[:8]:
                detected_regions.append({
                    "label": "Key Content",
                    "text": l[:100],
                })
        else:
            detected_regions.append({
                "label": "OCR Status",
                "status": "VISION_OCR_EMPTY",
                "description": "No readable text detected in current screen frame",
            })

        result = ScreenAnalysisResult(
            application=self.humanize_app_name(app_name, win_title),
            window_title=win_title,
            summary=summary,
            extracted_text=final_extracted_text,
            open_windows=open_windows,
            detected_regions=detected_regions,
            thumbnail_b64=thumb_b64,
            timestamp=time.time(),
            resolution=resolution,
            capture_id=capture_id,
            window_hwnd=int(win_hwnd) if win_hwnd else None,
            window_rect=bbox,
            capture_scope=capture_scope,
        )

        self._last_result = result
        elapsed_ms = (time.perf_counter() - t0) * 1000
        print(f"  [spidy:vision] Screen analyzed in {elapsed_ms:.1f}ms (app={app_name}, clean_lines={len(clean_lines)}, status={'TEXT_FOUND' if ocr_text else 'VISION_OCR_EMPTY'})", flush=True)
        return result

    async def analyze_screen_human_async(self, question: Optional[str] = None, llm_provider: Optional[Any] = None) -> ScreenAnalysisResult:
        """Asynchronously analyze the screen using multimodal vision (when available) + OCR fallback."""
        import asyncio
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(None, self.analyze_screen, question)
        if llm_provider is not None and getattr(llm_provider, "is_configured", lambda: False)():
            clean_excerpt = (res.extracted_text or "")[:1200]
            ocr_hint = (
                f"Extracted OCR text:\n{clean_excerpt}\n"
                if clean_excerpt and clean_excerpt != "VISION_OCR_EMPTY"
                else "OCR text: none detected (rely on visual layout, charts, icons, and UI elements).\n"
            )
            prompt = (
                f"User question: {question or 'What is on my screen?'}\n"
                f"Active Application: {res.application}\n"
                f"Window Title: {res.window_title}\n"
                f"{ocr_hint}\n"
                "Describe what is actually visible on screen (layout, charts, icons, images, or main content) "
                "in 2-3 natural, conversational sentences. Answer the user's question directly."
            )
            sys_prompt = "You are SPIDY, a sharp visual desktop companion. Describe what you see in the screenshot accurately and concisely."
            llm_res = None
            used_mm = False
            try:
                if res.thumbnail_b64 and hasattr(llm_provider, "generate_with_image"):
                    llm_res = await asyncio.wait_for(
                        llm_provider.generate_with_image(
                            prompt=prompt,
                            image_b64=res.thumbnail_b64,
                            mime_type="image/jpeg",
                            system_prompt=sys_prompt,
                            max_tokens=220,
                        ),
                        timeout=10.0,
                    )
                    if llm_res and llm_res.success and (llm_res.content or "").strip():
                        used_mm = True
                if not used_mm and clean_excerpt and clean_excerpt != "VISION_OCR_EMPTY":
                    llm_res = await asyncio.wait_for(
                        llm_provider.generate(
                            messages=[{"role": "user", "content": prompt}],
                            system_prompt=sys_prompt,
                            tools=None,
                            max_tokens=160,
                        ),
                        timeout=6.0,
                    )
                llm_text = (getattr(llm_res, "content", None) or getattr(llm_res, "text", None) or "").strip() if llm_res else ""
                if llm_res and llm_res.success and len(llm_text) > 15:
                    from speech_normalizer import normalize_speech_text
                    res.visual_description = llm_text
                    res.used_multimodal = used_mm
                    res.summary = normalize_speech_text(llm_text)
            except Exception:
                pass
        return res


# Singleton instance
screen_vision_service = ScreenVisionService()
