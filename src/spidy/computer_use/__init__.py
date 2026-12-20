"""Computer-use contracts: desktop snapshot, strategy selection, and honest verification."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class InteractionBackend(StrEnum):
    BROWSER_DOM = "browser_dom"
    WINDOWS_UIA = "windows_uia"
    VISION_OCR = "vision_ocr"
    RAW_INPUT = "raw_input"


@dataclass(frozen=True)
class ActionOutcome:
    """Separates command dispatch from independent postcondition verification."""

    action: str
    backend: InteractionBackend
    dispatched: bool
    verified: bool
    detail: str = ""


def select_strategy(
    is_browser: bool, uia_available: bool, has_visual_target: bool
) -> InteractionBackend:
    """Prefer deterministic DOM/UIA before OCR or raw mouse/keyboard fallback."""
    if is_browser:
        return InteractionBackend.BROWSER_DOM
    if uia_available:
        return InteractionBackend.WINDOWS_UIA
    if has_visual_target:
        return InteractionBackend.VISION_OCR
    return InteractionBackend.RAW_INPUT
