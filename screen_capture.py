"""
SPIDY Voice — Screen Capture
Takes screenshots and analyzes them using vision-capable models or desktop diagnostics.

Adapted from upstream project: https://github.com/Julian-Ivanov/jarvis-voice-assistant (MIT License by Julian Ivanov)
"""

import base64
import io
import subprocess
from typing import Any, Optional
from PIL import ImageGrab


def capture_screen() -> bytes:
    """Capture the entire screen, return PNG bytes.
    Handles locked/headless Windows environments safely.
    """
    try:
        img = ImageGrab.grab()
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as e:
        raise RuntimeError(f"Screen capture failed: {e}") from e


def get_active_window_titles() -> list[str]:
    """Retrieve visible window titles on Windows as auxiliary contextual information."""
    try:
        proc = subprocess.run([
            "powershell", "-NoProfile", "-Command",
            "Get-Process | Where-Object { $_.MainWindowTitle -ne '' } | Select-Object -ExpandProperty MainWindowTitle"
        ], capture_output=True, text=True, timeout=3)
        if proc.returncode == 0 and proc.stdout:
            return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except Exception:
        pass
    return []


async def describe_screen(provider: Any = None) -> str:
    """Capture screen and describe contents concisely."""
    try:
        png_bytes = capture_screen()
    except Exception as exc:
        windows = get_active_window_titles()
        if windows:
            return f"Direct screen capture is restricted in this session, but open applications include: {', '.join(windows[:4])}."
        return "Screen capture is currently unavailable in this Windows desktop session (display handle invalid or screen locked)."

    b64 = base64.b64encode(png_bytes).decode("utf-8")

    # Resolve underlying OpenAI-compatible client even if wrapped in FallbackChainProvider
    client = getattr(provider, "_client", None) if provider else None
    model_name = getattr(provider, "model", None) if provider else None
    if client is None and provider and hasattr(provider, "providers"):
        for sub in getattr(provider, "providers", []):
            if getattr(sub, "_client", None) is not None and getattr(sub, "model", None):
                client = sub._client
                model_name = sub.model
                break

    if client and model_name:
        try:
            res = client.chat.completions.create(
                model=model_name,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Describe concisely what is currently visible on this screen in 2 to 3 sentences."},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
                    ]
                }],
                max_tokens=250
            )
            if res.choices and res.choices[0].message.content:
                return res.choices[0].message.content.strip()
        except Exception:
            pass

    windows = get_active_window_titles()
    window_summary = f" Active windows include: {', '.join(windows[:4])}." if windows else ""
    return f"Screenshot successfully captured ({len(png_bytes) // 1024} KB).{window_summary}"
