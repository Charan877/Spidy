"""
SPIDY — Spatial Workspace (2.5D Atmospheric Glass Canvas)
=========================================================
Native PySide6 spatial workspace integrated directly into SPIDY's
DeveloperWorkspaceWindow. Replaces flat dotted-grid/dashboard layouts
with a genuinely empty, atmospheric 2.5D obsidian-glass environment.

Design principles:
- Empty by default: no sample widgets, no permanent chrome, no mascot.
- Layered depth atmosphere: volumetric ambient pools + subtle horizon
  depth curves (zero dominant dotted grid).
- Distinct material silhouettes per object kind (code monolith, recessed
  terminal, editorial research sheet, frameless workflow constellation,
  airy chart plane, luminous agent pill, verification badge, image plate).
- Hybrid controls revealed only on hover, selection, or right-click.
- Summonable Ctrl+Space spatial command capsule connected to real SPIDY.
- Zero fabricated task output or simulated execution results.
"""

from __future__ import annotations

import copy
import math
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# ---------------------------------------------------------------------------
# Atmospheric Palette & Material Tokens
# ---------------------------------------------------------------------------

_C_BG_TOP = QColor("#04060C")
_C_BG_BOT = QColor("#080C16")
_C_TEXT = QColor("#EBF1FA")
_C_TEXT_SEC = QColor("#9AA6B8")
_C_TEXT_MUTED = QColor("#5F6B7E")
_C_CYAN = QColor("#38BDF8")
_C_CYAN_BRIGHT = QColor("#67E8F9")
_C_VIOLET = QColor("#A78BFA")
_C_GREEN = QColor("#34D399")
_C_AMBER = QColor("#FBBF24")
_C_RED = QColor("#F87171")

_OBJECT_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "code": {"w": 420.0, "h": 260.0, "min_w": 250.0, "min_h": 150.0, "accent": "#38BDF8"},
    "terminal": {"w": 400.0, "h": 220.0, "min_w": 240.0, "min_h": 130.0, "accent": "#67E8F9"},
    "research": {"w": 360.0, "h": 240.0, "min_w": 230.0, "min_h": 140.0, "accent": "#93C5FD"},
    "workflow": {"w": 430.0, "h": 220.0, "min_w": 260.0, "min_h": 150.0, "accent": "#A78BFA"},
    "data": {"w": 380.0, "h": 230.0, "min_w": 240.0, "min_h": 140.0, "accent": "#38BDF8"},
    "agent": {"w": 360.0, "h": 158.0, "min_w": 240.0, "min_h": 116.0, "accent": "#38BDF8"},
    "verification": {"w": 320.0, "h": 124.0, "min_w": 220.0, "min_h": 96.0, "accent": "#34D399"},
    "image": {"w": 400.0, "h": 260.0, "min_w": 220.0, "min_h": 140.0, "accent": "#94A3B8"},
    "note": {"w": 310.0, "h": 185.0, "min_w": 190.0, "min_h": 110.0, "accent": "#94A3B8"},
}

MIN_ZOOM = 0.30
MAX_ZOOM = 2.40
HANDLE_RADIUS = 10.0


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _ease_out_quint(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 5


def _clean_status(status: str) -> str:
    """Strip enum prefixes like 'TaskStatus.' or 'TASKSTATUS.' for display."""
    raw = str(status or "").strip()
    if "." in raw:
        raw = raw.rsplit(".", 1)[-1]
    return raw.strip().upper()


def _status_color(status: str, verified: Optional[bool] = None) -> QColor:
    st = _clean_status(status)
    if verified is True or st == "VERIFIED":
        return _C_GREEN
    if st in ("FAILED", "ERROR"):
        return _C_RED
    if st in ("CANCELLED",):
        return _C_AMBER
    if st in ("SUCCEEDED", "COMPLETED") and verified is False:
        return _C_AMBER
    if st in ("SUCCEEDED", "COMPLETED"):
        return _C_GREEN
    if st == "PLANNING":
        return _C_VIOLET
    return _C_CYAN


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass
class SpatialObject:
    """A floating 2.5D object on the SPIDY spatial workspace."""

    id: str
    kind: str
    title: str
    x: float
    y: float
    w: float
    h: float
    z: int = 1
    depth_layer: float = 0.65  # 0.0 (deep background) .. 1.0 (foreground)
    selected: bool = False
    pinned: bool = False
    speech_active: bool = False
    status: str = ""
    verified: Optional[bool] = None
    progress: Optional[float] = None
    subtitle: str = ""
    content: Any = None
    image_path: Optional[str] = None
    connections: List[str] = field(default_factory=list)
    anim_progress: float = 0.0
    anim_duration: float = 0.42

    def rect(self) -> QRectF:
        return QRectF(self.x, self.y, self.w, self.h)

    def center(self) -> QPointF:
        return QPointF(self.x + self.w * 0.5, self.y + self.h * 0.5)


@dataclass
class SpatialConnection:
    id: str
    source_id: str
    target_id: str


@dataclass
class _FocusState:
    object_id: str
    x: float
    y: float
    w: float
    h: float
    pan: QPointF
    zoom: float


# ---------------------------------------------------------------------------
# Local Spatial Command Parser (non-spatial commands forward to real SPIDY)
# ---------------------------------------------------------------------------


def parse_local_spatial_command(text: str) -> Optional[Dict[str, Any]]:
    """Parse explicit spatial-canvas control commands; return None for SPIDY queries."""
    raw = (text or "").strip()
    low = raw.lower()
    if not low:
        return {"action": "empty"}

    if re.search(r"\b(clear|empty|reset)\b.*\b(workspace|canvas|space|all)\b", low) or low in ("clear workspace", "clear canvas"):
        return {"action": "clear"}

    m = re.match(r"^(?:remove|delete|dismiss|close)\s+(?:the\s+)?(.+?)\s*$", low)
    if m and not re.search(r"\bfile\b|\bfolder\b|\bdirectory\b", m.group(1)):
        return {"action": "remove", "target": m.group(1).strip(" .")}

    m = re.match(r"^(?:focus|expand)\s+(?:on\s+)?(?:the\s+)?(.+?)\s*$", low)
    if m:
        return {"action": "focus", "target": m.group(1).strip(" .")}

    m = re.match(r"^connect\s+(?:the\s+)?(.+?)\s+(?:to|with)\s+(?:the\s+)?(.+?)\s*$", low)
    if m:
        return {"action": "connect", "source": m.group(1).strip(" ."), "target": m.group(2).strip(" .")}

    m = re.match(r"^move\s+(?:the\s+)?(.+?)\s+(?:to\s+the\s+|to\s+)?(left|right|up|down|center)\s*$", low)
    if m:
        return {"action": "move", "target": m.group(1).strip(" ."), "direction": m.group(2)}

    if low in ("exit focus", "unfocus", "zoom reset", "reset view"):
        return {"action": "reset_view"}

    return None


# ---------------------------------------------------------------------------
# 2.5D Atmospheric Spatial Canvas
# ---------------------------------------------------------------------------


class SpatialWorkspaceCanvas(QWidget):
    """Single-canvas 2.5D spatial workspace integrated directly into SPIDY."""

    command_summon_requested = Signal()
    ask_spidy_requested = Signal(str)
    status_changed = Signal(str)
    object_count_changed = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

        self.objects: Dict[str, SpatialObject] = {}
        self.connections: List[SpatialConnection] = []
        self._z_counter = 1
        self._pixmap_cache: Dict[str, QPixmap] = {}

        # Camera state
        self.pan = QPointF(0.0, 0.0)
        self.zoom = 1.0
        self.reduced_motion = False

        # Central living SPIDY identity state (mouthless, coherent with top capsule)
        self._agent_state: str = "idle"
        self._identity_phase: float = 0.0
        self._speech_energy: float = 0.0
        self._blink_timer: float = 3.2
        self._blink_amount: float = 0.0
        self._identity_timer = QTimer(self)
        self._identity_timer.setInterval(33)  # ~30fps calm ambient motion
        self._identity_timer.timeout.connect(self._on_identity_tick)
        self._identity_timer.start()

        # Interaction state
        self._hovered_id: Optional[str] = None
        self._hovered_btn: Optional[Tuple[str, str]] = None
        self._selected_id: Optional[str] = None
        self._drag_mode: Optional[str] = None
        self._drag_obj_id: Optional[str] = None
        self._resize_corner: Optional[str] = None
        self._drag_start_screen = QPointF()
        self._drag_start_pan = QPointF()
        self._drag_start_rect = QRectF()
        self._connecting_from_id: Optional[str] = None
        self._cursor_screen = QPointF(640.0, 390.0)
        self._cursor_world = QPointF(0.0, 0.0)
        self._focus: Optional[_FocusState] = None

        # Animation timer (runs only while objects materialize)
        self._last_tick = time.perf_counter()
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_anim_tick)

    # ------------------------------------------------------------------
    # Camera / Depth Coordinate Transforms
    # ------------------------------------------------------------------

    def _parallax_offset(self, obj: Optional[SpatialObject] = None) -> QPointF:
        """Subtle 2.5D parallax shift driven by cursor & depth layer."""
        depth = obj.depth_layer if obj is not None else 0.5
        nx = (self._cursor_screen.x() / max(1.0, float(self.width()))) - 0.5
        ny = (self._cursor_screen.y() / max(1.0, float(self.height()))) - 0.5
        strength = (depth - 0.35) * 10.0
        return QPointF(-nx * strength, -ny * strength)

    def world_to_screen(self, pt: QPointF, obj: Optional[SpatialObject] = None) -> QPointF:
        px = self._parallax_offset(obj)
        return QPointF(
            self.width() * 0.5 + (pt.x() + self.pan.x()) * self.zoom + px.x(),
            self.height() * 0.5 + (pt.y() + self.pan.y()) * self.zoom + px.y(),
        )

    def screen_to_world(self, pt: QPointF) -> QPointF:
        return QPointF(
            (pt.x() - self.width() * 0.5) / self.zoom - self.pan.x(),
            (pt.y() - self.height() * 0.5) / self.zoom - self.pan.y(),
        )

    def object_screen_rect(self, obj: SpatialObject) -> QRectF:
        tl = self.world_to_screen(QPointF(obj.x, obj.y), obj)
        return QRectF(tl.x(), tl.y(), obj.w * self.zoom, obj.h * self.zoom)

    def _ordered_objects(self) -> List[SpatialObject]:
        focus_id = self._focus.object_id if self._focus else None
        return sorted(
            self.objects.values(),
            key=lambda o: (1 if o.id == focus_id else 0, 1 if o.selected else 0, o.depth_layer, o.z),
        )

    # ------------------------------------------------------------------
    # Object Management & Smart Placement
    # ------------------------------------------------------------------

    def _find_open_position(self, kind: str, w: float, h: float) -> Tuple[float, float]:
        center = self.screen_to_world(QPointF(self.width() * 0.5, self.height() * 0.5))
        if not self.objects:
            return center.x() - w * 0.5, center.y() - h * 0.5

        existing = [o.rect().adjusted(-28.0, -28.0, 28.0, 28.0) for o in self.objects.values()]
        candidates: List[Tuple[float, float]] = [
            (center.x() - w * 0.5, center.y() - h * 0.5),
            (center.x() + 210.0 - w * 0.5, center.y() - h * 0.5),
            (center.x() - 210.0 - w * 0.5, center.y() - h * 0.5),
        ]
        for ring in range(1, 7):
            rad = ring * 210.0
            for i in range(8):
                ang = (math.pi * 2.0 * i) / 8.0
                candidates.append(
                    (
                        center.x() + math.cos(ang) * rad - w * 0.5,
                        center.y() + math.sin(ang) * rad * 0.62 - h * 0.5,
                    )
                )
        for cx, cy in candidates:
            r = QRectF(cx, cy, w, h)
            if not any(r.intersects(other) for other in existing):
                return cx, cy
        n = len(self.objects)
        return center.x() - w * 0.5 + (n % 5) * 34.0, center.y() - h * 0.5 + (n % 5) * 26.0

    def upsert_object(
        self,
        obj_id: str,
        kind: str,
        title: str,
        content: Any = None,
        *,
        subtitle: str = "",
        status: str = "",
        verified: Optional[bool] = None,
        progress: Optional[float] = None,
        image_path: Optional[str] = None,
        depth_layer: Optional[float] = None,
        x: Optional[float] = None,
        y: Optional[float] = None,
        select: bool = False,
        connect_to: Optional[str] = None,
    ) -> SpatialObject:
        """Create or update a real spatial object while respecting user ownership."""
        norm_kind = kind if kind in _OBJECT_DEFAULTS else "note"
        existing = self.objects.get(obj_id)
        if existing is not None:
            existing.title = title or existing.title
            existing.content = content if content is not None else existing.content
            if subtitle:
                existing.subtitle = subtitle
            if status:
                existing.status = status
            if verified is not None:
                existing.verified = verified
            if progress is not None:
                existing.progress = max(0.0, min(1.0, float(progress)))
            if image_path is not None:
                existing.image_path = image_path
                self._pixmap_cache.pop(obj_id, None)
            if connect_to and connect_to in self.objects:
                self.connect_objects(existing.id, connect_to)
            self.update()
            return existing

        spec = _OBJECT_DEFAULTS[norm_kind]
        w_val, h_val = float(spec["w"]), float(spec["h"])
        if x is None or y is None:
            px, py = self._find_open_position(norm_kind, w_val, h_val)
            x = px if x is None else x
            y = py if y is None else y

        default_depth = {
            "workflow": 0.48,
            "research": 0.56,
            "data": 0.60,
            "code": 0.72,
            "terminal": 0.76,
            "image": 0.68,
            "agent": 0.80,
            "verification": 0.84,
            "note": 0.64,
        }.get(norm_kind, 0.65)

        self._z_counter += 1
        obj = SpatialObject(
            id=obj_id,
            kind=norm_kind,
            title=title or norm_kind.title(),
            x=x,
            y=y,
            w=w_val,
            h=h_val,
            z=self._z_counter,
            depth_layer=default_depth if depth_layer is None else max(0.1, min(1.0, float(depth_layer))),
            subtitle=subtitle,
            status=status,
            verified=verified,
            progress=max(0.0, min(1.0, float(progress))) if progress is not None else None,
            content=copy.deepcopy(content),
            image_path=image_path,
            anim_progress=1.0 if self.reduced_motion else 0.0,
            anim_duration=0.48 if norm_kind in ("workflow", "data") else 0.38,
        )
        self.objects[obj_id] = obj
        if connect_to and connect_to in self.objects:
            self.connect_objects(obj_id, connect_to)
        if select:
            self.select_object(obj_id)
        self._start_anim_loop()
        self.object_count_changed.emit(len(self.objects))
        self.update()
        return obj

    def select_object(self, obj_id: Optional[str]) -> None:
        self._selected_id = obj_id
        for obj in self.objects.values():
            obj.selected = obj.id == obj_id
        if obj_id and obj_id in self.objects:
            self._z_counter += 1
            self.objects[obj_id].z = self._z_counter
        self.update()

    def remove_object(self, obj_id: str) -> bool:
        obj = self.objects.pop(obj_id, None)
        if obj is None:
            return False
        self._pixmap_cache.pop(obj_id, None)
        if self._focus and self._focus.object_id == obj_id:
            self._focus = None
        if self._selected_id == obj_id:
            self._selected_id = None
        if self._hovered_id == obj_id:
            self._hovered_id = None
        if self._connecting_from_id == obj_id:
            self._connecting_from_id = None
        self.connections = [c for c in self.connections if c.source_id != obj_id and c.target_id != obj_id]
        valid_ids = {c.id for c in self.connections}
        for other in self.objects.values():
            other.connections = [cid for cid in other.connections if cid in valid_ids]
        self.object_count_changed.emit(len(self.objects))
        self.status_changed.emit(f"Removed {obj.title}")
        self.update()
        return True

    def clear_all(self) -> None:
        self.objects.clear()
        self.connections.clear()
        self._pixmap_cache.clear()
        self._selected_id = None
        self._hovered_id = None
        self._connecting_from_id = None
        self._focus = None
        self.pan = QPointF(0.0, 0.0)
        self.zoom = 1.0
        self.object_count_changed.emit(0)
        self.status_changed.emit("Workspace cleared")
        self.update()

    def duplicate_object(self, obj_id: str) -> Optional[SpatialObject]:
        src = self.objects.get(obj_id)
        if not src:
            return None
        new_id = f"{src.kind}_{uuid.uuid4().hex[:6]}"
        dup = self.upsert_object(
            new_id,
            src.kind,
            f"{src.title} Copy",
            copy.deepcopy(src.content),
            subtitle=src.subtitle,
            status=src.status,
            verified=src.verified,
            progress=src.progress,
            image_path=src.image_path,
            depth_layer=src.depth_layer,
            x=src.x + 36.0,
            y=src.y + 30.0,
            select=True,
        )
        dup.w, dup.h = src.w, src.h
        self.update()
        return dup

    def toggle_pin(self, obj_id: str) -> Optional[bool]:
        obj = self.objects.get(obj_id)
        if not obj:
            return None
        obj.pinned = not obj.pinned
        self.update()
        return obj.pinned

    def connect_objects(self, source_id: str, target_id: str) -> Optional[SpatialConnection]:
        if source_id == target_id or source_id not in self.objects or target_id not in self.objects:
            return None
        for existing in self.connections:
            if {existing.source_id, existing.target_id} == {source_id, target_id}:
                return existing
        conn = SpatialConnection(id=f"c_{uuid.uuid4().hex[:6]}", source_id=source_id, target_id=target_id)
        self.connections.append(conn)
        self.objects[source_id].connections.append(conn.id)
        self.objects[target_id].connections.append(conn.id)
        self.update()
        return conn

    def remove_connection(self, conn_id: str) -> bool:
        before = len(self.connections)
        self.connections = [c for c in self.connections if c.id != conn_id]
        for obj in self.objects.values():
            obj.connections = [cid for cid in obj.connections if cid != conn_id]
        if len(self.connections) < before:
            self.update()
            return True
        return False

    def disconnect_object(self, obj_id: str) -> None:
        for cid in [c.id for c in self.connections if c.source_id == obj_id or c.target_id == obj_id]:
            self.remove_connection(cid)

    def set_speech_highlight(self, obj_id: Optional[str]) -> None:
        for obj in self.objects.values():
            obj.speech_active = obj.id == obj_id if obj_id else False
        if obj_id:
            self._agent_state = "speaking"
            self._speech_energy = 0.85
        elif self._agent_state == "speaking":
            self._agent_state = "idle"
            self._speech_energy = 0.0
        self.update()

    def set_agent_state(self, state_text: str) -> None:
        """Update the central living SPIDY identity state & emotion (no mouth)."""
        low = str(state_text or "").strip().lower()
        for em in (
            "excited", "happy", "curious", "empathetic", "sad",
            "confident", "serious", "playful", "exhausted",
            "frustrated", "confused", "surprised", "worried",
            "calm", "motivated",
        ):
            if em in low:
                self._agent_state = em
                self.update()
                return
        if any(k in low for k in ("speak", "talking")):
            self._agent_state = "speaking"
        elif any(k in low for k in ("listen", "mic")):
            self._agent_state = "listening"
        elif any(k in low for k in ("think", "plan")):
            self._agent_state = "thinking"
        elif any(k in low for k in ("work", "execut", "running", "multi", "verify")):
            self._agent_state = "working"
        elif any(k in low for k in ("error", "fail")):
            self._agent_state = "error"
        else:
            self._agent_state = "idle"
        self.update()

    def _on_identity_tick(self) -> None:
        if self.reduced_motion:
            return
        if not self.isVisible():
            return
        dt = 0.033
        self._identity_phase += dt
        if self._speech_energy > 0.0:
            self._speech_energy = max(0.0, self._speech_energy - dt * 0.65)
        self._blink_timer -= dt
        if self._blink_timer <= 0.0:
            self._blink_timer = 3.8 + (math.sin(self._identity_phase * 1.7) * 0.9)
            self._blink_amount = 1.0
        elif self._blink_amount > 0.0:
            self._blink_amount = max(0.0, self._blink_amount - dt * 7.0)
        self.update()

    # ------------------------------------------------------------------
    # Focus Mode
    # ------------------------------------------------------------------

    def enter_focus(self, obj_id: str) -> bool:
        obj = self.objects.get(obj_id)
        if not obj:
            return False
        if self._focus and self._focus.object_id == obj_id:
            return self.exit_focus()
        if self._focus:
            self.exit_focus()
        self._focus = _FocusState(
            object_id=obj.id,
            x=obj.x,
            y=obj.y,
            w=obj.w,
            h=obj.h,
            pan=QPointF(self.pan),
            zoom=self.zoom,
        )
        self.select_object(obj.id)
        tw = min(max(self.width() * 0.68, obj.w), 900.0)
        th = min(max(self.height() * 0.64, obj.h), 600.0)
        self.zoom = 1.0
        self.pan = QPointF(0.0, 0.0)
        obj.w, obj.h = tw, th
        obj.x, obj.y = -tw * 0.5, -th * 0.5
        self.update()
        return True

    def exit_focus(self) -> bool:
        snap = self._focus
        if not snap:
            return False
        obj = self.objects.get(snap.object_id)
        if obj:
            obj.x, obj.y, obj.w, obj.h = snap.x, snap.y, snap.w, snap.h
        self.pan = QPointF(snap.pan)
        self.zoom = snap.zoom
        self._focus = None
        self.update()
        return True

    # ------------------------------------------------------------------
    # Local Command Execution
    # ------------------------------------------------------------------

    def find_objects(self, query: str) -> List[SpatialObject]:
        q = (query or "").strip().lower()
        exact = [o for o in self.objects.values() if o.title.lower() == q or o.id.lower() == q]
        if exact:
            return exact
        return [o for o in self.objects.values() if q in o.title.lower() or q in o.kind.lower()]

    def try_execute_local_command(self, text: str, *, confirm_clear: Optional[Callable[[], bool]] = None) -> Optional[str]:
        parsed = parse_local_spatial_command(text)
        if parsed is None:
            return None
        action = parsed["action"]
        if action == "empty":
            return ""
        if action == "clear":
            if not self.objects:
                return "Workspace is already empty"
            if confirm_clear() if confirm_clear else True:
                self.clear_all()
                return "Workspace cleared"
            return "Clear cancelled"
        if action == "reset_view":
            self.exit_focus()
            self.pan = QPointF(0.0, 0.0)
            self.zoom = 1.0
            self.update()
            return "View reset"
        if action == "focus":
            m = self.find_objects(parsed["target"])
            if len(m) == 1:
                self.enter_focus(m[0].id)
                return f"Focused {m[0].title}"
            return "No unique object matched" if not m else "Multiple matches — be more specific"
        if action == "remove":
            m = self.find_objects(parsed["target"])
            if len(m) == 1:
                title = m[0].title
                self.remove_object(m[0].id)
                return f"Removed {title}"
            return "No matching object" if not m else f"Multiple matches ({', '.join(o.title for o in m[:4])}) — specify title"
        if action == "connect":
            a = self.find_objects(parsed["source"])
            b = self.find_objects(parsed["target"])
            if len(a) == 1 and len(b) == 1:
                self.connect_objects(a[0].id, b[0].id)
                return f"Connected {a[0].title} → {b[0].title}"
            return "Could not uniquely match both objects"
        if action == "move":
            m = self.find_objects(parsed["target"])
            if len(m) != 1:
                return "No unique object matched"
            obj = m[0]
            d = parsed["direction"]
            if d == "right":
                obj.x += 190.0
            elif d == "left":
                obj.x -= 190.0
            elif d == "up":
                obj.y -= 130.0
            elif d == "down":
                obj.y += 130.0
            else:
                c = self.screen_to_world(QPointF(self.width() * 0.5, self.height() * 0.5))
                obj.x, obj.y = c.x() - obj.w * 0.5, c.y() - obj.h * 0.5
            self.select_object(obj.id)
            return f"Moved {obj.title} {d}"
        return None

    # ------------------------------------------------------------------
    # Animation Loop
    # ------------------------------------------------------------------

    def _start_anim_loop(self) -> None:
        if not self._anim_timer.isActive():
            self._last_tick = time.perf_counter()
            self._anim_timer.start()

    def _on_anim_tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, max(0.001, now - self._last_tick))
        self._last_tick = now
        active = False
        for obj in self.objects.values():
            if obj.anim_progress < 1.0:
                obj.anim_progress = min(1.0, obj.anim_progress + dt / max(0.08, obj.anim_duration))
                active = True
        self.update()
        if not active:
            self._anim_timer.stop()

    # ------------------------------------------------------------------
    # Hit Testing & Geometry
    # ------------------------------------------------------------------

    def _action_buttons(self, obj: SpatialObject, sr: QRectF) -> List[Tuple[str, str, QRectF]]:
        if obj.id != self._hovered_id and not obj.selected:
            return []
        specs = [("pin", "●" if obj.pinned else "○"), ("focus", "⤢"), ("connect", "☍"), ("remove", "×")]
        bw, bh, gap = 22.0, 22.0, 4.0
        sx = sr.right() - (len(specs) * bw + (len(specs) - 1) * gap) - 10.0
        sy = sr.top() + 9.0
        return [(a, lbl, QRectF(sx + i * (bw + gap), sy, bw, bh)) for i, (a, lbl) in enumerate(specs)]

    def _hit_resize_corner(self, sr: QRectF, pt: QPointF) -> Optional[str]:
        m = HANDLE_RADIUS + 4.0
        if abs(pt.x() - sr.right()) <= m and abs(pt.y() - sr.bottom()) <= m:
            return "se"
        if abs(pt.x() - sr.left()) <= m and abs(pt.y() - sr.bottom()) <= m:
            return "sw"
        if abs(pt.x() - sr.right()) <= m and abs(pt.y() - sr.top()) <= m:
            return "ne"
        if abs(pt.x() - sr.left()) <= m and abs(pt.y() - sr.top()) <= m:
            return "nw"
        return None

    def _hit_object(self, pt: QPointF) -> Optional[SpatialObject]:
        for obj in reversed(self._ordered_objects()):
            if self.object_screen_rect(obj).contains(pt):
                return obj
        return None

    def _connection_path(self, src: SpatialObject, dst: SpatialObject) -> QPainterPath:
        sc = self.world_to_screen(src.center(), src)
        dc = self.world_to_screen(dst.center(), dst)
        p1 = self.world_to_screen(
            QPointF(src.x + (src.w if dc.x() >= sc.x() else 0.0), src.y + src.h * 0.5), src
        )
        p2 = self.world_to_screen(
            QPointF(dst.x + (0.0 if dc.x() >= sc.x() else dst.w), dst.y + dst.h * 0.5), dst
        )
        dx = max(56.0 * self.zoom, abs(p2.x() - p1.x()) * 0.48)
        c1 = QPointF(p1.x() + (dx if dc.x() >= sc.x() else -dx), p1.y())
        c2 = QPointF(p2.x() - (dx if dc.x() >= sc.x() else -dx), p2.y())
        path = QPainterPath(p1)
        path.cubicTo(c1, c2, p2)
        return path

    def _hit_connection(self, pt: QPointF) -> Optional[SpatialConnection]:
        for c in self.connections:
            src, dst = self.objects.get(c.source_id), self.objects.get(c.target_id)
            if not src or not dst:
                continue
            path = self._connection_path(src, dst)
            for i in range(25):
                sp = path.pointAtPercent(i / 24.0)
                if math.hypot(sp.x() - pt.x(), sp.y() - pt.y()) <= 8.0:
                    return c
        return None

    # ------------------------------------------------------------------
    # Painting — Atmospheric 2.5D Void (NO Dotted Grid!)
    # ------------------------------------------------------------------

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        self._paint_atmosphere(p)
        self._paint_central_identity(p)
        self._paint_connections(p)
        for obj in self._ordered_objects():
            self._paint_object(p, obj)

        if self._connecting_from_id and self._connecting_from_id in self.objects:
            src = self.objects[self._connecting_from_id]
            start = self.world_to_screen(src.center(), src)
            end = self.world_to_screen(self._cursor_world)
            p.setPen(QPen(QColor(103, 232, 249, 190), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(start, end)
        p.end()

    def _paint_central_identity(self, p: QPainter) -> None:
        """Render the central luminous SPIDY identity (porcelain sphere, expressive eyes, NO mouth)."""
        state = self._agent_state
        t = self._identity_phase
        # Dim slightly when objects or focus mode occupy the foreground
        opacity = 0.24 if self._focus is not None else (0.58 if self.objects else 0.96)
        p.save()
        p.setOpacity(opacity)

        # Coordinated physical animation parameters per state (not just halo colors!)
        bob_speed = {
            "excited": 3.8, "playful": 3.4, "motivated": 3.0, "surprised": 4.2,
            "speaking": 2.6, "exhausted": 0.65, "sad": 0.75, "calm": 0.85,
            "empathetic": 0.95, "serious": 0.9, "confident": 1.2,
        }.get(state, 1.35)
        bob_amp = {
            "excited": 7.0, "playful": 5.5, "motivated": 5.0, "surprised": 6.5,
            "speaking": 4.0, "exhausted": 1.4, "sad": 1.6, "calm": 2.0,
            "serious": 1.2, "confident": 2.2,
        }.get(state, 2.8)

        # Gentle center anchor with subtle parallax & restrained micro-motion
        px = -self.pan.x() * 0.08
        py = -self.pan.y() * 0.08
        bob = 0.0 if self.reduced_motion else math.sin(t * bob_speed) * bob_amp
        micro_x = (0.0 if self.reduced_motion else math.sin(t * 14.0) * 1.4) if state == "frustrated" else 0.0
        cx = self.width() * 0.5 + px + micro_x
        cy = self.height() * 0.5 + py + bob
        r = 46.0 if not self.objects else 36.0
        if state == "surprised":
            r *= 1.07

        # State- & emotion-responsive ambient halo color (same porcelain identity, no mouth)
        halo_map = {
            "idle": QColor(148, 163, 184, 48),
            "listening": QColor(56, 189, 248, 92),
            "thinking": QColor(167, 139, 250, 96),
            "working": QColor(56, 189, 248, 86),
            "speaking": QColor(103, 232, 249, 118),
            "error": QColor(248, 113, 113, 92),
            "happy": QColor(52, 211, 153, 98),
            "excited": QColor(251, 191, 36, 120),
            "curious": QColor(96, 165, 250, 102),
            "empathetic": QColor(196, 181, 253, 92),
            "sad": QColor(100, 116, 139, 64),
            "confident": QColor(56, 189, 248, 112),
            "serious": QColor(148, 163, 184, 78),
            "playful": QColor(103, 232, 249, 108),
            "exhausted": QColor(71, 85, 105, 50),
            "frustrated": QColor(248, 113, 113, 86),
            "confused": QColor(167, 139, 250, 84),
            "surprised": QColor(253, 224, 71, 108),
            "worried": QColor(251, 191, 36, 78),
            "calm": QColor(125, 211, 252, 72),
            "motivated": QColor(52, 211, 153, 112),
        }
        halo_col = halo_map.get(state, halo_map["idle"])
        pulse_rate = 5.0 if state in ("excited", "surprised") else (1.5 if state in ("exhausted", "sad", "calm") else 3.4)
        pulse_amp = 0.14 if state in ("excited", "motivated") else (0.02 if state in ("exhausted", "sad") else 0.05)
        pulse = 1.0 if self.reduced_motion else (1.0 + math.sin(t * pulse_rate) * pulse_amp)
        halo_r = r * (2.15 if state == "exhausted" else 2.60) * pulse

        hg = QRadialGradient(cx, cy, halo_r)
        hg.setColorAt(0.0, halo_col)
        hg.setColorAt(0.45, QColor(halo_col.red(), halo_col.green(), halo_col.blue(), int(halo_col.alpha() * 0.28)))
        hg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(hg)
        p.drawEllipse(QPointF(cx, cy), halo_r, halo_r)

        # Coordinated orbital arc (lively for excited/motivated, slow for curious/thinking, off for exhausted/sad)
        if state in ("working", "thinking", "speaking", "excited", "motivated", "curious", "playful"):
            arc_pen = QPen(QColor(halo_col.red(), halo_col.green(), halo_col.blue(), 155), 1.6 if state in ("excited", "motivated") else 1.3)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            orb_r = r + 14.0
            orb_speed = 135.0 if state == "excited" else (95.0 if state in ("working", "motivated", "playful") else 42.0)
            start_deg = (t * orb_speed) % 360.0
            span_deg = 110 if state in ("excited", "motivated") else 84
            p.drawArc(QRectF(cx - orb_r, cy - orb_r, orb_r * 2, orb_r * 2), int(start_deg * 16), span_deg * 16)

        # Soft neutral elevation shadow under sphere
        sg = QRadialGradient(cx, cy + r * 1.18, r * 0.92)
        sg.setColorAt(0.0, QColor(0, 0, 0, 95))
        sg.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(sg)
        p.drawEllipse(QPointF(cx, cy + r * 1.18), r * 0.92, r * 0.26)

        # Luminous porcelain sphere (preserving original SPIDY character identity)
        body = QRadialGradient(cx - r * 0.28, cy - r * 0.30, r * 1.35)
        body.setColorAt(0.0, QColor("#FFFFFF"))
        body.setColorAt(0.55, QColor("#EEF2F8"))
        body.setColorAt(0.88, QColor("#CBD5E1"))
        body.setColorAt(1.0, QColor("#94A3B8"))
        p.setBrush(body)
        p.setPen(QPen(QColor(255, 255, 255, 95), 0.9))
        p.drawEllipse(QPointF(cx, cy), r, r)

        # Expressive dark eyes — eyelid heaviness, gaze & asymmetry (NO mouth)
        gaze_x = 0.0
        gaze_y = 0.0
        if state == "thinking":
            gaze_x, gaze_y = r * 0.14, -r * 0.13
        elif state == "curious":
            gaze_x, gaze_y = r * 0.12, -r * 0.08
        elif state == "listening":
            gaze_y = -r * 0.06
        elif state in ("sad", "exhausted"):
            gaze_y = r * 0.11
        elif state == "worried":
            gaze_x, gaze_y = -r * 0.08, r * 0.06
        elif state == "confused":
            gaze_x = r * 0.15
        elif state == "working":
            gaze_x = math.sin(t * 1.4) * r * 0.10
        elif state == "playful":
            gaze_x = math.sin(t * 2.4) * r * 0.08

        lid_scale = {
            "exhausted": 0.46,
            "sad": 0.72,
            "calm": 0.84,
            "empathetic": 0.86,
            "serious": 0.78,
            "frustrated": 0.72,
            "excited": 1.18,
            "surprised": 1.26,
            "happy": 1.06,
            "listening": 1.12,
        }.get(state, 1.0)

        eye_spacing = r * 0.33
        eye_w = r * 0.19
        eye_col = QColor("#0F172A")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(eye_col)
        for sx in (-1.0, 1.0):
            # Subtle asymmetry for confused/curious expression
            asym = 1.0
            if state == "confused" and sx > 0:
                asym = 0.72
            elif state == "curious" and sx > 0:
                asym = 1.14
            eye_h = max(2.2, r * 0.26 * lid_scale * asym * (1.0 - 0.88 * self._blink_amount))
            ex = cx + sx * eye_spacing + gaze_x
            ey = cy - r * 0.02 + gaze_y
            p.drawRoundedRect(QRectF(ex - eye_w * 0.5, ey - eye_h * 0.5, eye_w, eye_h), eye_w * 0.45, eye_w * 0.45)
            if self._blink_amount < 0.45 and eye_h > 4.0:
                p.setBrush(QColor(255, 255, 255, 210 if state in ("excited", "happy", "surprised") else 185))
                p.drawEllipse(QPointF(ex - eye_w * 0.16, ey - eye_h * 0.20), eye_w * 0.18, eye_w * 0.18)
                p.setBrush(eye_col)

        p.restore()

    def _paint_atmosphere(self, p: QPainter) -> None:
        r = QRectF(self.rect())
        w, h = r.width(), r.height()

        # Deep obsidian-midnight gradient base
        base = QLinearGradient(0, 0, 0, h)
        base.setColorAt(0.0, _C_BG_TOP)
        base.setColorAt(0.58, QColor("#060912"))
        base.setColorAt(1.0, _C_BG_BOT)
        p.fillRect(r, base)

        # Gentle volumetric ambient pools reacting with subtle parallax
        px = -self.pan.x() * 0.05 - ((self._cursor_screen.x() / max(1.0, w)) - 0.5) * 26.0
        py = -self.pan.y() * 0.05 - ((self._cursor_screen.y() / max(1.0, h)) - 0.5) * 18.0

        # Upper-left muted violet atmospheric haze
        g1 = QRadialGradient(w * 0.22 + px, h * 0.16 + py, max(w, h) * 0.56)
        g1.setColorAt(0.0, QColor(88, 60, 170, 38))
        g1.setColorAt(0.48, QColor(45, 36, 98, 16))
        g1.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(r, g1)

        # Right-lower restrained electric-cyan atmospheric pool
        g2 = QRadialGradient(w * 0.80 + px * 0.7, h * 0.72 + py * 0.7, max(w, h) * 0.50)
        g2.setColorAt(0.0, QColor(14, 116, 168, 34))
        g2.setColorAt(0.50, QColor(10, 56, 92, 14))
        g2.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(r, g2)

        # Ultra-faint central depth pool giving visionOS-like spatial horizon
        g3 = QRadialGradient(w * 0.50 + px * 0.3, h * 0.48 + py * 0.3, max(w, h) * 0.42)
        g3.setColorAt(0.0, QColor(148, 163, 184, 12))
        g3.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(r, g3)

        # Whisper-quiet curved depth horizon rings (replaces flat dotted grid)
        p.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = w * 0.5 + px * 0.45, h * 0.56 + py * 0.45
        for idx, scale in enumerate((0.46, 0.74, 1.06)):
            alpha = 15 - idx * 4
            p.setPen(QPen(QColor(148, 163, 184, max(5, alpha)), 0.8))
            rx, ry = w * scale * 0.58 * min(1.2, max(0.75, self.zoom)), h * scale * 0.44 * min(1.2, max(0.75, self.zoom))
            p.drawEllipse(QPointF(cx, cy), rx, ry)

    def _paint_connections(self, p: QPainter) -> None:
        for conn in self.connections:
            src, dst = self.objects.get(conn.source_id), self.objects.get(conn.target_id)
            if not src or not dst:
                continue
            path = self._connection_path(src, dst)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(56, 189, 248, 28), 6.0))
            p.drawPath(path)
            p.setPen(QPen(QColor(103, 232, 249, 155), 1.35))
            p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_C_CYAN_BRIGHT)
            p.drawEllipse(path.pointAtPercent(0.0), 3.0, 3.0)
            p.drawEllipse(path.pointAtPercent(1.0), 3.0, 3.0)

    def _paint_layered_shadow(self, p: QPainter, sr: QRectF, radius: float, elevation: float) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        for pass_idx, (dy, spread, alpha) in enumerate(((18.0, 14.0, 58), (8.0, 5.0, 72), (2.0, 1.0, 48))):
            e = elevation * (1.0 if pass_idx == 0 else 0.8)
            p.setBrush(QColor(0, 0, 0, int(alpha * e)))
            p.drawRoundedRect(sr.adjusted(-spread * 0.5, dy * 0.35, spread * 0.5, dy), radius + spread * 0.2, radius + spread * 0.2)

    def _paint_object(self, p: QPainter, obj: SpatialObject) -> None:
        sr = self.object_screen_rect(obj)
        if not sr.intersects(QRectF(self.rect()).adjusted(-60, -60, 60, 60)):
            return

        t = _ease_out_cubic(obj.anim_progress)
        dimmed = self._focus is not None and self._focus.object_id != obj.id
        base_alpha = (0.20 if dimmed else 1.0) * (0.08 + 0.92 * t if obj.anim_progress < 1.0 else 1.0)
        is_hov = obj.id == self._hovered_id

        p.save()
        p.setOpacity(base_alpha)
        if obj.anim_progress < 1.0:
            cx, cy = sr.center().x(), sr.center().y()
            scale = 0.93 + 0.07 * t
            p.translate(cx, cy)
            p.scale(scale, scale)
            p.translate(-cx, -cy)

        # Frameless workflow constellation skips heavy outer box
        if obj.kind == "workflow":
            self._paint_workflow_constellation(p, obj, sr, t, is_hov)
            self._paint_selection_chrome(p, obj, sr, is_hov, radius=18.0)
            p.restore()
            return

        radius = 20.0 if obj.kind in ("agent", "verification") else 16.0
        elev = 1.25 if (obj.selected or is_hov) else (0.75 + obj.depth_layer * 0.35)
        self._paint_layered_shadow(p, sr, radius, elev)

        # Distinct glass material per kind
        if obj.kind == "terminal":
            fill = QLinearGradient(sr.topLeft(), sr.bottomLeft())
            fill.setColorAt(0.0, QColor(9, 13, 22, 232))
            fill.setColorAt(1.0, QColor(5, 8, 15, 240))
        elif obj.kind == "research":
            fill = QLinearGradient(sr.topLeft(), sr.bottomRight())
            fill.setColorAt(0.0, QColor(24, 32, 52, 165))
            fill.setColorAt(1.0, QColor(12, 17, 30, 148))
        elif obj.kind in ("agent", "verification"):
            fill = QLinearGradient(sr.topLeft(), sr.bottomRight())
            fill.setColorAt(0.0, QColor(18, 28, 48, 206))
            fill.setColorAt(1.0, QColor(10, 15, 28, 196))
        else:
            focused_alpha = 248 if (self._focus and self._focus.object_id == obj.id) else 212
            fill = QLinearGradient(sr.topLeft(), sr.bottomLeft())
            fill.setColorAt(0.0, QColor(18, 24, 40, focused_alpha))
            fill.setColorAt(1.0, QColor(10, 14, 25, min(252, focused_alpha + 4)))

        p.setBrush(fill)
        if obj.speech_active:
            p.setPen(QPen(QColor(103, 232, 249, 210), 1.5))
        elif obj.selected:
            p.setPen(QPen(QColor(56, 189, 248, 190), 1.35))
        elif is_hov:
            p.setPen(QPen(QColor(226, 232, 240, 78), 1.0))
        elif obj.pinned:
            p.setPen(QPen(QColor(167, 139, 250, 120), 1.0))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 22), 0.9))
        p.drawRoundedRect(sr, radius, radius)

        # Fine top specular rim reflection (glass edge highlight)
        spec = QLinearGradient(sr.left() + 18, sr.top() + 1, sr.right() - 18, sr.top() + 1)
        spec.setColorAt(0.0, QColor(255, 255, 255, 0))
        spec.setColorAt(0.5, QColor(255, 255, 255, 42))
        spec.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(QPen(spec, 1.0))
        p.drawLine(QPointF(sr.left() + radius, sr.top() + 0.8), QPointF(sr.right() - radius, sr.top() + 0.8))

        # Left accent rail for code / terminal
        if obj.kind in ("code", "terminal"):
            ac = _status_color(obj.status, obj.verified) if obj.status else QColor(_OBJECT_DEFAULTS[obj.kind]["accent"])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ac.red(), ac.green(), ac.blue(), 170))
            p.drawRoundedRect(QRectF(sr.left() + 1.5, sr.top() + 18.0, 2.5, max(24.0, sr.height() - 36.0)), 1.2, 1.2)

        # Body & header rendering
        self._paint_object_header(p, obj, sr, is_hov)
        hdr_h = 38.0 * max(0.8, min(1.15, self.zoom))
        body = QRectF(sr.left() + 18.0, sr.top() + hdr_h + 2.0, sr.width() - 36.0, max(20.0, sr.height() - hdr_h - 18.0))

        if obj.kind == "code":
            self._paint_code(p, obj, body)
        elif obj.kind == "terminal":
            self._paint_terminal(p, obj, body)
        elif obj.kind == "data":
            self._paint_data(p, obj, body, t)
        elif obj.kind == "image":
            self._paint_image(p, obj, body)
        elif obj.kind in ("agent", "verification"):
            self._paint_agent_card(p, obj, body)
        else:
            self._paint_editorial_text(p, obj, body)

        self._paint_selection_chrome(p, obj, sr, is_hov, radius=radius)
        p.restore()

    def _paint_object_header(self, p: QPainter, obj: SpatialObject, sr: QRectF, is_hov: bool) -> None:
        clean_st = _clean_status(obj.status)
        dot_col = _status_color(clean_st, obj.verified) if (clean_st or obj.verified is not None) else QColor(_OBJECT_DEFAULTS[obj.kind]["accent"])
        if obj.speech_active:
            dot_col = _C_CYAN_BRIGHT
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dot_col)
        p.drawEllipse(QPointF(sr.left() + 20.0, sr.top() + 21.0), 3.4, 3.4)

        lbl = ""
        if not (is_hov or obj.selected) and (clean_st or obj.verified is not None):
            lbl = "VERIFIED" if obj.verified is True else clean_st

        status_reserve = 0.0
        if lbl:
            sf = QFont("Segoe UI", 7)
            sf.setWeight(QFont.Weight.DemiBold)
            p.setFont(sf)
            status_reserve = max(62.0, p.fontMetrics().horizontalAdvance(lbl) + 22.0)

        tf = QFont("Segoe UI", max(8, int(round(10.0 * min(1.15, self.zoom)))))
        tf.setWeight(QFont.Weight.DemiBold)
        p.setFont(tf)
        p.setPen(_C_TEXT)
        right_pad = 126.0 if (is_hov or obj.selected) else max(18.0, status_reserve + 10.0)
        title_w = max(40.0, sr.width() - 31.0 - right_pad)
        elided = p.fontMetrics().elidedText(obj.title, Qt.TextElideMode.ElideRight, int(title_w))
        p.drawText(
            QRectF(sr.left() + 31.0, sr.top() + 6.0, title_w, 30.0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )

        # Compact clean status pill when unselected and real status exists
        if lbl:
            sf = QFont("Segoe UI", 7)
            sf.setWeight(QFont.Weight.DemiBold)
            p.setFont(sf)
            p.setPen(dot_col)
            p.drawText(
                QRectF(sr.right() - status_reserve - 6.0, sr.top() + 6.0, status_reserve - 10.0, 30.0),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                lbl,
            )

    def _paint_selection_chrome(self, p: QPainter, obj: SpatialObject, sr: QRectF, is_hov: bool, *, radius: float) -> None:
        # Hybrid hover/selected controls
        for action, label, brect in self._action_buttons(obj, sr):
            hot = self._hovered_btn == (obj.id, action)
            p.setPen(QPen(QColor(255, 255, 255, 55 if hot else 24), 0.8))
            p.setBrush(QColor(56, 189, 248, 60) if hot else QColor(255, 255, 255, 14))
            p.drawRoundedRect(brect, 7.0, 7.0)
            p.setPen(_C_VIOLET if (action == "pin" and obj.pinned) else _C_TEXT_SEC)
            bf = QFont("Segoe UI", 8)
            p.setFont(bf)
            p.drawText(brect, Qt.AlignmentFlag.AlignCenter, label)

        if obj.selected:
            p.setBrush(_C_CYAN_BRIGHT)
            p.setPen(QPen(_C_BG_TOP, 1.3))
            for pt in (sr.topLeft(), sr.topRight(), sr.bottomLeft(), sr.bottomRight()):
                p.drawEllipse(pt, 3.8, 3.8)

    def _paint_code(self, p: QPainter, obj: SpatialObject, body: QRectF) -> None:
        font = QFont("Cascadia Code", max(7, int(round(8.8 * min(1.15, self.zoom)))))
        if not font.exactMatch():
            font = QFont("Consolas", max(7, int(round(8.8 * min(1.15, self.zoom)))))
        p.setFont(font)
        lh = max(13.0, 17.5 * min(1.15, self.zoom))
        lines = obj.content if isinstance(obj.content, list) else str(obj.content or "").splitlines()
        y = body.top() + 4.0
        for i, line in enumerate(lines):
            if y + lh > body.bottom():
                break
            p.setPen(_C_TEXT_MUTED)
            p.drawText(QRectF(body.left(), y, 24.0, lh), Qt.AlignmentFlag.AlignVCenter, f"{i + 1}")
            col = _C_CYAN if line.lstrip().startswith(("def ", "class ", "if ", "return ", "import ", "from ")) else _C_TEXT
            p.setPen(col)
            p.drawText(QRectF(body.left() + 28.0, y, body.width() - 30.0, lh), Qt.AlignmentFlag.AlignVCenter, line)
            y += lh

    def _paint_terminal(self, p: QPainter, obj: SpatialObject, body: QRectF) -> None:
        font = QFont("Cascadia Code", max(7, int(round(8.6 * min(1.15, self.zoom)))))
        if not font.exactMatch():
            font = QFont("Consolas", max(7, int(round(8.6 * min(1.15, self.zoom)))))
        p.setFont(font)
        lh = max(13.0, 17.5 * min(1.15, self.zoom))
        lines = obj.content if isinstance(obj.content, list) else str(obj.content or "").splitlines()
        y = body.top() + 4.0
        for line in lines:
            if y + lh > body.bottom():
                break
            if "error" in line.lower() or "fail" in line.lower():
                col = _C_RED
            elif "verified" in line.lower() or "succeeded" in line.lower():
                col = _C_GREEN
            elif line.lstrip().startswith((">", "$", "PS ")):
                col = _C_CYAN_BRIGHT
            else:
                col = _C_TEXT
            p.setPen(col)
            p.drawText(QRectF(body.left(), y, body.width(), lh), Qt.AlignmentFlag.AlignVCenter, line)
            y += lh

    def _paint_editorial_text(self, p: QPainter, obj: SpatialObject, body: QRectF) -> None:
        lines = obj.content if isinstance(obj.content, list) else str(obj.content or "").splitlines()
        f = QFont("Segoe UI", max(8, int(round(9.4 * min(1.15, self.zoom)))))
        p.setFont(f)
        y = body.top() + 2.0
        for line in lines:
            if y >= body.bottom() - 8.0:
                break
            p.setPen(_C_TEXT if y == body.top() + 2.0 else _C_TEXT_SEC)
            r = QRectF(body.left(), y, body.width(), max(20.0, body.bottom() - y))
            br = p.boundingRect(r, Qt.TextFlag.TextWordWrap, line)
            p.drawText(r, Qt.TextFlag.TextWordWrap, line)
            y += br.height() + 6.0

    def _paint_agent_card(self, p: QPainter, obj: SpatialObject, body: QRectF) -> None:
        f = QFont("Segoe UI", max(8, int(round(9.0 * min(1.15, self.zoom)))))
        p.setFont(f)
        text = obj.subtitle or (str(obj.content) if obj.content else "")
        if isinstance(obj.content, list):
            text = "\n".join(obj.content[:4])
        p.setPen(_C_TEXT_SEC)
        p.drawText(body.adjusted(0, 0, 0, -18), Qt.TextFlag.TextWordWrap, text)

        if obj.progress is not None:
            bar_rect = QRectF(body.left(), body.bottom() - 6.0, body.width(), 3.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 22))
            p.drawRoundedRect(bar_rect, 1.5, 1.5)
            p.setBrush(_status_color(obj.status, obj.verified))
            p.drawRoundedRect(QRectF(bar_rect.left(), bar_rect.top(), bar_rect.width() * obj.progress, 3.0), 1.5, 1.5)

    def _paint_workflow_constellation(self, p: QPainter, obj: SpatialObject, sr: QRectF, t: float, is_hov: bool) -> None:
        # Subtle mist halo instead of rigid box
        mist = QRadialGradient(sr.center(), max(sr.width(), sr.height()) * 0.56)
        mist.setColorAt(0.0, QColor(124, 58, 237, 24 if is_hov or obj.selected else 14))
        mist.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(sr.adjusted(-30, -30, 30, 30), mist)

        if obj.selected or is_hov:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(167, 139, 250, 120 if obj.selected else 55), 1.0, Qt.PenStyle.DashLine))
            p.drawRoundedRect(sr, 18.0, 18.0)

        self._paint_object_header(p, obj, sr, is_hov)
        data = obj.content if isinstance(obj.content, dict) else {"nodes": [], "edges": []}
        nodes = data.get("nodes", [])
        edges = data.get("edges", [])
        body = sr.adjusted(24.0, 46.0, -24.0, -20.0)
        pts = [QPointF(body.left() + nx * body.width(), body.top() + ny * body.height()) for _, nx, ny in nodes]

        for a, b in edges:
            if a < len(pts) and b < len(pts):
                pa, pb = pts[a], pts[b]
                cp1 = QPointF((pa.x() + pb.x()) * 0.5, pa.y())
                cp2 = QPointF((pa.x() + pb.x()) * 0.5, pb.y())
                path = QPainterPath(pa)
                path.cubicTo(cp1, cp2, pb)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(167, 139, 250, 145), 1.4))
                p.drawPath(path)

        nf = QFont("Segoe UI", 8)
        nf.setWeight(QFont.Weight.DemiBold)
        p.setFont(nf)
        for (lbl, _, _), pt in zip(nodes, pts):
            nr = QRectF(pt.x() - 42.0, pt.y() - 16.0, 84.0, 32.0)
            p.setPen(QPen(QColor(103, 232, 249, 135), 1.0))
            p.setBrush(QColor(16, 23, 42, 218))
            p.drawRoundedRect(nr, 16.0, 16.0)
            p.setPen(_C_TEXT)
            p.drawText(nr, Qt.AlignmentFlag.AlignCenter, lbl)

    def _paint_data(self, p: QPainter, obj: SpatialObject, body: QRectF, t: float) -> None:
        data = obj.content if isinstance(obj.content, dict) else {"values": [], "labels": []}
        vals = data.get("values", [])
        labels = data.get("labels", [])
        if not vals:
            self._paint_editorial_text(p, obj, body)
            return
        max_v = max(vals) or 1.0
        chart = body.adjusted(6.0, 8.0, -6.0, -20.0)
        n = len(vals)
        pts = [
            QPointF(
                chart.left() + (i / max(1, n - 1)) * chart.width(),
                chart.bottom() - (v / max_v) * (chart.height() - 8.0) * _ease_out_quint(t),
            )
            for i, v in enumerate(vals)
        ]
        line_path = QPainterPath(pts[0])
        for i in range(1, len(pts)):
            mid = (pts[i - 1].x() + pts[i].x()) * 0.5
            line_path.cubicTo(QPointF(mid, pts[i - 1].y()), QPointF(mid, pts[i].y()), pts[i])

        area_path = QPainterPath(line_path)
        area_path.lineTo(pts[-1].x(), chart.bottom())
        area_path.lineTo(pts[0].x(), chart.bottom())
        area_path.closeSubpath()

        ag = QLinearGradient(0, chart.top(), 0, chart.bottom())
        ag.setColorAt(0.0, QColor(56, 189, 248, 72))
        ag.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(ag)
        p.drawPath(area_path)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_C_CYAN_BRIGHT, 1.8))
        p.drawPath(line_path)

        p.setPen(QPen(QColor(255, 255, 255, 28), 0.8))
        p.drawLine(chart.bottomLeft(), chart.bottomRight())
        lf = QFont("Segoe UI", 7)
        p.setFont(lf)
        p.setPen(_C_TEXT_MUTED)
        for i, pt in enumerate(pts):
            if i < len(labels):
                p.drawText(QRectF(pt.x() - 18, chart.bottom() + 2, 36, 14), Qt.AlignmentFlag.AlignCenter, str(labels[i]))

    def _paint_image(self, p: QPainter, obj: SpatialObject, body: QRectF) -> None:
        if obj.image_path:
            pm = self._pixmap_cache.get(obj.id)
            if pm is None:
                loaded = QPixmap(obj.image_path)
                if not loaded.isNull():
                    self._pixmap_cache[obj.id] = loaded
                    pm = loaded
            if pm is not None and not pm.isNull():
                scaled = pm.scaled(body.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                ox = body.left() + (body.width() - scaled.width()) * 0.5
                oy = body.top() + (body.height() - scaled.height()) * 0.5
                p.drawPixmap(QPointF(ox, oy), scaled)
                return
        self._paint_editorial_text(p, obj, body)

    # ------------------------------------------------------------------
    # Mouse, Wheel, Context Menu, Keyboard
    # ------------------------------------------------------------------

    def mousePressEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        self._cursor_screen = pos
        self._cursor_world = self.screen_to_world(pos)
        if event.button() != Qt.MouseButton.LeftButton:
            return

        if self._connecting_from_id:
            tgt = self._hit_object(pos)
            if tgt and tgt.id != self._connecting_from_id:
                self.connect_objects(self._connecting_from_id, tgt.id)
            self._connecting_from_id = None
            self.update()
            return

        hit = self._hit_object(pos)
        if hit is not None:
            sr = self.object_screen_rect(hit)
            for action, _, brect in self._action_buttons(hit, sr):
                if brect.contains(pos):
                    if action == "pin":
                        self.toggle_pin(hit.id)
                    elif action == "focus":
                        self.enter_focus(hit.id)
                    elif action == "connect":
                        self._connecting_from_id = hit.id
                        self.status_changed.emit(f"Click another object to connect from {hit.title}")
                    elif action == "remove":
                        self.remove_object(hit.id)
                    return

            if hit.selected:
                corner = self._hit_resize_corner(sr, pos)
                if corner:
                    self._drag_mode = "resize"
                    self._drag_obj_id = hit.id
                    self._resize_corner = corner
                    self._drag_start_screen = pos
                    self._drag_start_rect = hit.rect()
                    return

            self.select_object(hit.id)
            self._drag_mode = "move"
            self._drag_obj_id = hit.id
            self._drag_start_screen = pos
            self._drag_start_rect = hit.rect()
            return

        self.select_object(None)
        self._drag_mode = "pan"
        self._drag_start_screen = pos
        self._drag_start_pan = QPointF(self.pan)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        self._cursor_screen = pos
        self._cursor_world = self.screen_to_world(pos)

        if self._drag_mode == "pan":
            delta = pos - self._drag_start_screen
            self.pan = QPointF(self._drag_start_pan.x() + delta.x() / self.zoom, self._drag_start_pan.y() + delta.y() / self.zoom)
            self.update()
            return

        if self._drag_mode == "move" and self._drag_obj_id in self.objects:
            obj = self.objects[self._drag_obj_id]
            delta = (pos - self._drag_start_screen) / self.zoom
            obj.x = self._drag_start_rect.x() + delta.x()
            obj.y = self._drag_start_rect.y() + delta.y()
            self.update()
            return

        if self._drag_mode == "resize" and self._drag_obj_id in self.objects:
            obj = self.objects[self._drag_obj_id]
            spec = _OBJECT_DEFAULTS.get(obj.kind, {"min_w": 200.0, "min_h": 120.0})
            delta = (pos - self._drag_start_screen) / self.zoom
            r = QRectF(self._drag_start_rect)
            if "e" in (self._resize_corner or ""):
                r.setWidth(max(float(spec["min_w"]), r.width() + delta.x()))
            if "s" in (self._resize_corner or ""):
                r.setHeight(max(float(spec["min_h"]), r.height() + delta.y()))
            if "w" in (self._resize_corner or ""):
                nw = max(float(spec["min_w"]), r.width() - delta.x())
                r.setLeft(r.right() - nw)
            if "n" in (self._resize_corner or ""):
                nh = max(float(spec["min_h"]), r.height() - delta.y())
                r.setTop(r.bottom() - nh)
            obj.x, obj.y, obj.w, obj.h = r.x(), r.y(), r.width(), r.height()
            self.update()
            return

        hit = self._hit_object(pos)
        new_hov = hit.id if hit else None
        new_btn = None
        if hit:
            sr = self.object_screen_rect(hit)
            for action, _, brect in self._action_buttons(hit, sr):
                if brect.contains(pos):
                    new_btn = (hit.id, action)
                    break
            corner = self._hit_resize_corner(sr, pos) if hit.selected else None
            if corner in ("nw", "se"):
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            elif corner in ("ne", "sw"):
                self.setCursor(Qt.CursorShape.SizeBDiagCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor if new_btn else Qt.CursorShape.OpenHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

        self._hovered_id = new_hov
        self._hovered_btn = new_btn
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_mode = None
        self._drag_obj_id = None
        self._resize_corner = None

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        hit = self._hit_object(event.position())
        if hit:
            self.enter_focus(hit.id)
        elif self._focus:
            self.exit_focus()

    def wheelEvent(self, event) -> None:  # noqa: N802
        pos = event.position()
        before = self.screen_to_world(pos)
        factor = 1.10 if event.angleDelta().y() > 0 else 1.0 / 1.10
        nz = max(MIN_ZOOM, min(MAX_ZOOM, self.zoom * factor))
        if abs(nz - self.zoom) < 1e-4:
            return
        self.zoom = nz
        after = self.screen_to_world(pos)
        self.pan = QPointF(self.pan.x() + (after.x() - before.x()), self.pan.y() + (after.y() - before.y()))
        self.update()

    def confirm_and_clear(self) -> bool:
        if not self.objects:
            return False
        ans = QMessageBox.question(
            self,
            "Clear Spatial Workspace",
            "Remove all floating objects and connections? Underlying files are never deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.clear_all()
            return True
        return False

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        pos = QPointF(event.pos())
        menu = QMenu(self)
        menu.setStyleSheet(
            """
            QMenu {
                background-color: rgba(11, 16, 28, 245);
                color: #EBF1FA;
                border: 1px solid rgba(255, 255, 255, 34);
                border-radius: 12px;
                padding: 6px;
                font-family: 'Segoe UI';
                font-size: 12px;
            }
            QMenu::item { padding: 6px 16px; border-radius: 7px; }
            QMenu::item:selected { background-color: rgba(56, 189, 248, 52); color: #FFFFFF; }
            QMenu::separator { height: 1px; background: rgba(255, 255, 255, 20); margin: 4px 8px; }
            """
        )

        hit = self._hit_object(pos)
        if hit:
            self.select_object(hit.id)
            menu.addAction("Exit Focus" if (self._focus and self._focus.object_id == hit.id) else "Focus").triggered.connect(
                lambda: self.enter_focus(hit.id)
            )
            rm = menu.addMenu("Resize")
            rm.setStyleSheet(menu.styleSheet())
            rm.addAction("Larger (+20%)").triggered.connect(lambda: self._scale(hit.id, 1.2))
            rm.addAction("Smaller (-20%)").triggered.connect(lambda: self._scale(hit.id, 0.8))
            rm.addAction("Reset Size").triggered.connect(lambda: self._reset_size(hit.id))
            menu.addAction("Duplicate").triggered.connect(lambda: self.duplicate_object(hit.id))
            cm = menu.addMenu("Connect to…")
            cm.setStyleSheet(menu.styleSheet())
            cm.addAction("Pick on canvas").triggered.connect(lambda: self._begin_connect(hit.id))
            for other in [o for o in self.objects.values() if o.id != hit.id]:
                cm.addAction(other.title).triggered.connect(lambda _=False, s=hit.id, t=other.id: self.connect_objects(s, t))
            if any(c.source_id == hit.id or c.target_id == hit.id for c in self.connections):
                menu.addAction("Remove Connections").triggered.connect(lambda: self.disconnect_object(hit.id))
            menu.addAction("Unpin" if hit.pinned else "Pin").triggered.connect(lambda: self.toggle_pin(hit.id))
            menu.addSeparator()
            menu.addAction("Ask SPIDY about this").triggered.connect(lambda: self.ask_spidy_requested.emit(hit.title))
            menu.addAction("Remove").triggered.connect(lambda: self.remove_object(hit.id))
        else:
            ch = self._hit_connection(pos)
            if ch:
                menu.addAction("Remove Connection").triggered.connect(lambda: self.remove_connection(ch.id))
            else:
                menu.addAction("Command SPIDY  (Ctrl+Space)").triggered.connect(self.command_summon_requested.emit)
                if self.objects:
                    menu.addSeparator()
                    menu.addAction("Clear Workspace…").triggered.connect(self.confirm_and_clear)
        menu.exec(event.globalPos())

    def _begin_connect(self, obj_id: str) -> None:
        self._connecting_from_id = obj_id
        self.update()

    def _scale(self, obj_id: str, factor: float) -> None:
        obj = self.objects.get(obj_id)
        if obj:
            spec = _OBJECT_DEFAULTS.get(obj.kind, {"min_w": 200.0, "min_h": 120.0})
            obj.w = max(float(spec["min_w"]), min(1000.0, obj.w * factor))
            obj.h = max(float(spec["min_h"]), min(760.0, obj.h * factor))
            self.update()

    def _reset_size(self, obj_id: str) -> None:
        obj = self.objects.get(obj_id)
        if obj:
            spec = _OBJECT_DEFAULTS[obj.kind]
            obj.w, obj.h = float(spec["w"]), float(spec["h"])
            self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if self._connecting_from_id:
                self._connecting_from_id = None
                self.update()
                return
            if self._focus:
                self.exit_focus()
                return
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self._selected_id:
            self.remove_object(self._selected_id)
            return
        super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# Summonable Translucent Spatial Command Capsule (Hidden on Launch)
# ---------------------------------------------------------------------------


class SpatialCommandCapsule(QFrame):
    """Refined pill-shaped glass command surface summoned with Ctrl+Space."""

    submitted = Signal(str)
    dismissed = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._drag_offset: Optional[QPoint] = None
        self.setObjectName("SpatialCommandCapsule")
        self.setFixedWidth(540)
        self.setStyleSheet(
            """
            QFrame#SpatialCommandCapsule {
                background-color: rgba(12, 17, 30, 232);
                border: 1px solid rgba(103, 232, 249, 88);
                border-radius: 26px;
            }
            QLineEdit {
                background: transparent;
                border: none;
                color: #EBF1FA;
                font-family: 'Segoe UI';
                font-size: 13px;
                padding: 2px 4px;
            }
            QLabel#OrbDot {
                background-color: #38BDF8;
                border-radius: 5px;
            }
            QPushButton#SendBtn {
                background-color: rgba(56, 189, 248, 48);
                color: #EBF1FA;
                border: 1px solid rgba(103, 232, 249, 90);
                border-radius: 14px;
                padding: 4px 14px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton#SendBtn:hover {
                background-color: rgba(56, 189, 248, 86);
            }
            QPushButton#DismissBtn {
                background: transparent;
                border: none;
                color: #9AA6B8;
                font-size: 15px;
                padding: 0px 6px;
            }
            QPushButton#DismissBtn:hover { color: #EBF1FA; }
            QLabel#RespLbl {
                color: #9AA6B8;
                font-size: 11px;
                padding: 0px 8px 2px 22px;
            }
            """
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 10, 12, 10)
        outer.setSpacing(4)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.orb = QLabel(self)
        self.orb.setObjectName("OrbDot")
        self.orb.setFixedSize(10, 10)
        row.addWidget(self.orb)

        self.input = QLineEdit(self)
        self.input.setFixedHeight(28)
        self.input.setPlaceholderText("Ask SPIDY or control space…")
        self.input.returnPressed.connect(self._emit_submit)
        row.addWidget(self.input, 1)

        self.btn_send = QPushButton("Ask", self)
        self.btn_send.setObjectName("SendBtn")
        self.btn_send.setFixedHeight(28)
        self.btn_send.clicked.connect(self._emit_submit)
        row.addWidget(self.btn_send)

        self.btn_close = QPushButton("×", self)
        self.btn_close.setObjectName("DismissBtn")
        self.btn_close.clicked.connect(self.dismiss)
        row.addWidget(self.btn_close)
        outer.addLayout(row)

        self.response_label = QLabel("", self)
        self.response_label.setObjectName("RespLbl")
        self.response_label.setWordWrap(True)
        self.response_label.hide()
        outer.addWidget(self.response_label)

        self.hide()

    def summon(self, prefill: str = "") -> None:
        self.adjustSize()
        parent = self.parentWidget()
        if parent and not self.isVisible():
            self.move(max(20, (parent.width() - self.width()) // 2), max(28, int(parent.height() * 0.12)))
        if prefill:
            self.input.setText(prefill)
        self.show()
        self.raise_()
        self.input.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.input.end(False)

    def dismiss(self) -> None:
        self.hide()
        self.response_label.hide()
        self.adjustSize()
        self.dismissed.emit()

    def set_response(self, text: str) -> None:
        if text:
            self.response_label.setText(text)
            self.response_label.show()
        else:
            self.response_label.hide()
        self.adjustSize()

    def _emit_submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.submitted.emit(text)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
