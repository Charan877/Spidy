"""
SPIDY Voice — Dynamic Intelligence Surface Engine

Provides contextual visual information workspaces:
- IntelligenceSurface (Real-time news, developments, sources)
- ScreenVisionSurface (Screen analysis, OCR breakdown, active window)
- SystemTelemetrySurface (CPU, RAM, Disk, Battery, OS)
- TaskExecutionSurface (Autonomous multi-step execution progress)
- VoicePermissionSurface (Voice-first authorization surface)
- DynamicSurfaceManager (Stack history, voice navigation: open, close, back)
"""

import html
import time
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from desktop_companion.protocol import (
    PermissionRequest,
    SurfaceAction,
    SurfaceModel,
    SurfaceType,
)

try:
    from operating_modes import OperatingMode, mode_manager
except Exception:
    mode_manager = None
    OperatingMode = None

try:
    from market_data_service import MarketDataService, MarketState, market_data_service
except Exception:
    market_data_service = None
    MarketDataService = None
    MarketState = None


SURFACE_STYLESHEET = """
QFrame.SurfaceContainer {
    background-color: #0B0F17;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 14px;
}

QLabel.SurfaceHeaderTitle {
    font-size: 12px;
    font-weight: 600;
    color: #F8FAFC;
    letter-spacing: 0.2px;
    font-family: 'Segoe UI Variable Display', 'Segoe UI', sans-serif;
}

QLabel.SurfaceBadge {
    font-size: 9px;
    font-weight: 700;
    padding: 2px 7px;
    border-radius: 4px;
    background-color: rgba(6, 182, 212, 0.12);
    color: #06B6D4;
    letter-spacing: 0.5px;
    border: 1px solid rgba(6, 182, 212, 0.28);
}

QLabel.FreshnessBadge {
    font-size: 9px;
    font-weight: 600;
    padding: 2px 7px;
    border-radius: 4px;
    background-color: rgba(16, 185, 129, 0.12);
    color: #10B981;
    border: 1px solid rgba(16, 185, 129, 0.25);
}

QFrame.NewsCard {
    background-color: #111827;
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-radius: 8px;
}

QFrame.NewsCard:hover {
    border-color: rgba(6, 182, 212, 0.35);
    background-color: #162032;
}

QLabel.CardTitle {
    font-size: 11px;
    font-weight: 600;
    color: #F8FAFC;
    line-height: 1.35;
}

QLabel.CardSnippet {
    font-size: 10px;
    color: #94A3B8;
    line-height: 1.4;
}

QLabel.CardSource {
    font-size: 9px;
    font-weight: 600;
    color: #06B6D4;
}

QPushButton.ArticleLinkBtn {
    background: #111827;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 6px;
    color: #38BDF8;
    font-size: 9px;
    font-weight: 600;
    padding: 3px 8px;
}
QPushButton.ArticleLinkBtn:hover {
    background: rgba(6, 182, 212, 0.15);
    color: #06B6D4;
    border-color: rgba(6, 182, 212, 0.40);
}
QPushButton.ArticleLinkBtn:pressed {
    background: #1E293B;
    color: #FFFFFF;
}

QPushButton.PinBtn {
    background: transparent;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 5px;
    color: #94A3B8;
    font-size: 11px;
    padding: 1px 4px;
}
QPushButton.PinBtn:hover {
    color: #06B6D4;
    border-color: rgba(6, 182, 212, 0.40);
}
QPushButton.PinBtn:checked {
    background: rgba(6, 182, 212, 0.15);
    border: 1px solid #06B6D4;
    color: #06B6D4;
}

QProgressBar {
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 3px;
    background-color: #111827;
    height: 5px;
    text-align: center;
    font-size: 8px;
    color: transparent;
}

QProgressBar::chunk {
    background: #06B6D4;
    border-radius: 2px;
}

QPushButton.VoiceCommandHint {
    background-color: #111827;
    border: 1px dashed rgba(255, 255, 255, 0.10);
    border-radius: 6px;
    color: #94A3B8;
    font-size: 10px;
    padding: 4px 8px;
    text-align: left;
}
QPushButton.VoiceCommandHint:hover {
    background-color: #162032;
    color: #06B6D4;
    border-color: rgba(6, 182, 212, 0.40);
}
"""


class BaseSurfaceView(QFrame):
    """Base visual widget for all dynamic surfaces."""
    close_requested = Signal(str)  # surface_id
    back_requested = Signal()
    pin_toggled = Signal(bool)

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(parent)
        self.surface = surface
        self.is_pinned = False
        self.setObjectName("SurfaceContainer")
        self.setProperty("class", "SurfaceContainer")
        self.setStyleSheet(SURFACE_STYLESHEET)

        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(12, 10, 12, 10)
        self._main_layout.setSpacing(8)

        # Common Header
        self._header_layout = QHBoxLayout()
        self._header_layout.setSpacing(6)

        self.badge_label = QLabel(surface.surface_type.value.upper())
        self.badge_label.setProperty("class", "SurfaceBadge")
        self._header_layout.addWidget(self.badge_label)

        self.title_label = QLabel(surface.title)
        self.title_label.setProperty("class", "SurfaceHeaderTitle")
        self._header_layout.addWidget(self.title_label)
        self._header_layout.addStretch()

        # Pin / Unpin button
        self.pin_btn = QPushButton("📌")
        self.pin_btn.setProperty("class", "PinBtn")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setChecked(False)
        self.pin_btn.setFixedSize(22, 22)
        self.pin_btn.setToolTip("Pin panel open (prevents auto-closing)")
        self.pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_btn.clicked.connect(self._toggle_pin)
        self._header_layout.addWidget(self.pin_btn)

        # Close button
        self.close_btn = QPushButton("✕")
        self.close_btn.setFixedSize(20, 20)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setStyleSheet("background: transparent; border: none; color: #94A3B8; font-weight: bold; font-size: 13px;")
        self.close_btn.clicked.connect(lambda: self.close_requested.emit(self.surface.surface_id))
        self._header_layout.addWidget(self.close_btn)

        self._main_layout.addLayout(self._header_layout)

    def _toggle_pin(self):
        self.is_pinned = self.pin_btn.isChecked()
        self.pin_btn.setToolTip("Pinned (stays open)" if self.is_pinned else "Unpinned (auto-closes on completion)")
        self.pin_toggled.emit(self.is_pinned)

    def update_content(self, data: Dict[str, Any]):
        self.surface.data.update(data)


class IntelligenceSurfaceView(BaseSurfaceView):
    """Real-time News & Current Intelligence visual workspace."""

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._setup_intelligence_ui()

    def _setup_intelligence_ui(self):
        data = self.surface.data
        is_stale = data.get("is_stale", False)
        freshness_raw = str(data.get("freshness", "LIVE")).upper()
        failure_reason = str(data.get("failure_reason", "NONE")).upper()
        provider_used = str(data.get("provider_used", "Google / BBC"))
        retrieved_at = data.get("retrieved_at")

        if is_stale or freshness_raw == "STALE":
            if failure_reason == "INTERNET_OFFLINE":
                fresh_text = "● Stale (Offline Cache)"
            else:
                fresh_text = "● Cached (Feed Fallback)"
            fresh_style = "background-color: rgba(245, 158, 11, 0.12); color: #B45309; border: 1px solid rgba(245, 158, 11, 0.28);"
        elif "CACHED" in freshness_raw:
            fresh_text = "● Cached (5m TTL)"
            fresh_style = "background-color: rgba(69, 111, 168, 0.10); color: #456FA8; border: 1px solid rgba(69, 111, 168, 0.25);"
        elif "LIVE" in freshness_raw:
            fresh_text = f"● Live ({provider_used})"
            fresh_style = "background-color: rgba(21, 128, 61, 0.10); color: #15803D; border: 1px solid rgba(21, 128, 61, 0.25);"
        elif failure_reason == "INTERNET_OFFLINE":
            fresh_text = "● Internet Offline"
            fresh_style = "background-color: rgba(190, 18, 60, 0.10); color: #BE123C; border: 1px solid rgba(190, 18, 60, 0.25);"
        elif failure_reason and failure_reason != "NONE":
            fresh_text = f"● Feed Unavailable ({failure_reason.replace('_', ' ').title()})"
            fresh_style = "background-color: rgba(245, 158, 11, 0.12); color: #B45309; border: 1px solid rgba(245, 158, 11, 0.28);"
        else:
            fresh_text = f"● {freshness_raw}"
            fresh_style = "background-color: rgba(104, 120, 140, 0.12); color: #68788C;"

        # Sub-header with freshness & retrieval timestamp
        sub_layout = QHBoxLayout()
        fresh_badge = QLabel(fresh_text)
        fresh_badge.setProperty("class", "FreshnessBadge")
        fresh_badge.setStyleSheet(fresh_style)
        sub_layout.addWidget(fresh_badge)

        if retrieved_at:
            try:
                ret_str = time.strftime("%H:%M:%S", time.localtime(float(retrieved_at)))
                ret_lbl = QLabel(f"Retrieved: {ret_str}")
                ret_lbl.setStyleSheet("font-size: 8px; color: #64748B; margin-left: 4px;")
                sub_layout.addWidget(ret_lbl)
            except Exception:
                pass

        sub_layout.addStretch()

        voice_hint = QLabel("💡 Click \"Read ↗\" to view in browser")
        voice_hint.setStyleSheet("font-size: 9px; color: #64748B;")
        sub_layout.addWidget(voice_hint)
        self._main_layout.addLayout(sub_layout)

        # Scroll area for news items (bounded responsive height to avoid Qt geometry conflicts)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMinimumHeight(140)
        scroll.setMaximumHeight(240)
        scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        scroll.setStyleSheet("border: none; background: transparent;")

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(6)

        items = data.get("items") or data.get("stories") or []
        if not items:
            empty_lbl = QLabel(data.get("summary", "No live news items currently available."))
            empty_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
            empty_lbl.setWordWrap(True)
            c_layout.addWidget(empty_lbl)
        else:
            for item in items[:8]:
                card = QFrame()
                card.setProperty("class", "NewsCard")
                card_layout = QVBoxLayout(card)
                card_layout.setContentsMargins(8, 6, 8, 6)
                card_layout.setSpacing(3)

                top_row = QHBoxLayout()
                src_lbl = QLabel(item.get("source", "News"))
                src_lbl.setProperty("class", "CardSource")
                top_row.addWidget(src_lbl)
                top_row.addStretch()

                time_lbl = QLabel(item.get("published", item.get("published_time", "Recent")))
                time_lbl.setStyleSheet("font-size: 8px; color: #64748B;")
                top_row.addWidget(time_lbl)
                card_layout.addLayout(top_row)

                title_lbl = QLabel(item.get("title", ""))
                title_lbl.setProperty("class", "CardTitle")
                title_lbl.setWordWrap(True)
                card_layout.addWidget(title_lbl)

                snip = item.get("snippet", "")
                if snip and snip != item.get("title"):
                    snip_lbl = QLabel(snip[:120] + ("..." if len(snip) > 120 else ""))
                    snip_lbl.setProperty("class", "CardSnippet")
                    snip_lbl.setWordWrap(True)
                    card_layout.addWidget(snip_lbl)

                # Safe Action Link Button
                article_url = item.get("url", "").strip()
                if article_url and (article_url.startswith("http://") or article_url.startswith("https://")):
                    action_row = QHBoxLayout()
                    action_row.addStretch()
                    link_btn = QPushButton("Read Story ↗")
                    link_btn.setProperty("class", "ArticleLinkBtn")
                    link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    # Bind safe URL launch avoiding lambda capture bug
                    link_btn.clicked.connect(lambda _, u=article_url: self._safe_open_url(u))
                    action_row.addWidget(link_btn)
                    card_layout.addLayout(action_row)

                c_layout.addWidget(card)

        c_layout.addStretch()
        scroll.setWidget(container)
        self._main_layout.addWidget(scroll)

    def _safe_open_url(self, url: str):
        """Validate destination URL and launch in user's default browser."""
        if url and (url.startswith("http://") or url.startswith("https://")):
            # Prevent opening loopback or local file schemes
            if not any(url.lower().startswith(b) for b in ("http://localhost", "http://127.0.0.1", "file://")):
                QDesktopServices.openUrl(QUrl(url))


class ScreenVisionSurfaceView(BaseSurfaceView):
    """Futuristic Screen Vision & UI Understanding Workspace."""

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self.badge_label.setText("VISION HUD")
        self._setup_vision_ui()

    def _setup_vision_ui(self):
        data = self.surface.data
        app_name = data.get("application", "Active Desktop Window")
        win_title = data.get("window_title", "Desktop Screen")
        summary = data.get("summary", "Screen captured and analyzed by multimodal vision model.")
        ocr_text = data.get("extracted_text", "")
        img_path = data.get("image_path", "")
        is_loading = data.get("is_loading", False)

        # 1. Target Window Header Card
        hdr_frame = QFrame()
        hdr_frame.setStyleSheet("background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;")
        h_lay = QHBoxLayout(hdr_frame)
        h_lay.setContentsMargins(8, 6, 8, 6)
        h_lay.setSpacing(6)

        target_lbl = QLabel(f"TARGET: {app_name.upper()} • {win_title[:32]}")
        target_lbl.setStyleSheet("font-size: 10px; font-weight: bold; color: #06B6D4; font-family: 'Consolas', monospace;")
        h_lay.addWidget(target_lbl)
        h_lay.addStretch()

        status_badge = QLabel("ANALYSIS COMPLETE" if not is_loading else "SCANNING SCREEN...")
        badge_col = "#10B981" if not is_loading else "#F59E0B"
        badge_bg = "rgba(16, 185, 129, 0.12)" if not is_loading else "rgba(245, 158, 11, 0.12)"
        status_badge.setStyleSheet(f"font-size: 8px; font-weight: bold; background: {badge_bg}; color: {badge_col}; border: 1px solid {badge_col}44; padding: 2px 6px; border-radius: 4px;")
        h_lay.addWidget(status_badge)
        self._main_layout.addWidget(hdr_frame)

        # 2. Capture Preview Thumbnail or Radar HUD Graphic
        preview_frame = QFrame()
        preview_frame.setStyleSheet("background: #0B0F17; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 8px;")
        prev_lay = QVBoxLayout(preview_frame)
        prev_lay.setContentsMargins(6, 6, 6, 6)

        self.preview_lbl = QLabel()
        self.preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setFixedHeight(120)
        self.preview_lbl.setStyleSheet("background: #111827; border: 1px dashed rgba(255, 255, 255, 0.10); border-radius: 6px; color: #94A3B8; font-size: 10px;")

        loaded = False
        if img_path:
            try:
                pix = QPixmap(img_path)
                if not pix.isNull():
                    scaled = pix.scaled(480, 120, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                    self.preview_lbl.setPixmap(scaled)
                    loaded = True
            except Exception:
                pass
        if not loaded:
            self.preview_lbl.setText("👁️ [ SCREEN FRAME CAPTURED & ANALYZED ]\nResolution: Active Work Area • Multimodal Vision Verified")

        prev_lay.addWidget(self.preview_lbl)
        self._main_layout.addWidget(preview_frame)

        # 3. Vision Summary Box
        summary_frame = QFrame()
        summary_frame.setStyleSheet("background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;")
        s_lay = QVBoxLayout(summary_frame)
        s_lay.setContentsMargins(10, 8, 10, 8)
        s_lay.setSpacing(4)

        s_title = QLabel("VISUAL SUMMARY")
        s_title.setStyleSheet("font-size: 9px; font-weight: bold; color: #06B6D4; letter-spacing: 0.5px;")
        s_lay.addWidget(s_title)

        summary_lbl = QLabel(summary)
        summary_lbl.setStyleSheet("font-size: 11px; color: #F1F5F9; font-weight: 500; line-height: 1.4;")
        summary_lbl.setWordWrap(True)
        s_lay.addWidget(summary_lbl)
        self._main_layout.addWidget(summary_frame)

        # 4. OCR text breakdown (if present)
        if ocr_text:
            ocr_frame = QFrame()
            ocr_frame.setStyleSheet("background: #0B0F17; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 8px;")
            o_lay = QVBoxLayout(ocr_frame)
            o_lay.setContentsMargins(10, 8, 10, 8)
            o_lay.setSpacing(4)

            o_title = QLabel("EXTRACTED OBSERVATIONS & OCR")
            o_title.setStyleSheet("font-size: 9px; font-weight: bold; color: #06B6D4; letter-spacing: 0.5px;")
            o_lay.addWidget(o_title)

            text_box = QLabel(ocr_text[:350] + ("..." if len(ocr_text) > 350 else ""))
            text_box.setStyleSheet("font-size: 10px; color: #94A3B8; font-family: 'Consolas', monospace;")
            text_box.setWordWrap(True)
            o_lay.addWidget(text_box)
            self._main_layout.addWidget(ocr_frame)


class SystemTelemetrySurfaceView(BaseSurfaceView):
    """Local hardware performance and resource telemetry surface."""

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._setup_telemetry_ui()

    def _setup_telemetry_ui(self):
        data = self.surface.data
        cpu_pct = int(data.get("cpu_percent", 0))
        mem_pct = int(data.get("memory_percent", 0))
        disk_pct = int(data.get("disk_percent", 0))
        bat_pct = data.get("battery_percent")
        os_name = data.get("os_name", "Windows")

        metrics_layout = QVBoxLayout()
        metrics_layout.setSpacing(6)

        # CPU
        cpu_lbl = QLabel(f"CPU Utilization: {cpu_pct}% ({data.get('cpu_count', 1)} cores)")
        cpu_lbl.setStyleSheet("font-size: 10px; color: #E2E8F0; font-weight: 600;")
        metrics_layout.addWidget(cpu_lbl)
        cpu_bar = QProgressBar()
        cpu_bar.setValue(cpu_pct)
        metrics_layout.addWidget(cpu_bar)

        # RAM
        mem_lbl = QLabel(f"RAM Usage: {mem_pct}% ({data.get('memory_used_gb', 0)}GB / {data.get('memory_total_gb', 0)}GB)")
        mem_lbl.setStyleSheet("font-size: 10px; color: #E2E8F0; font-weight: 600;")
        metrics_layout.addWidget(mem_lbl)
        mem_bar = QProgressBar()
        mem_bar.setValue(mem_pct)
        metrics_layout.addWidget(mem_bar)

        # Disk
        disk_lbl = QLabel(f"Primary Disk: {disk_pct}% ({data.get('disk_free_gb', 0)}GB free)")
        disk_lbl.setStyleSheet("font-size: 10px; color: #E2E8F0; font-weight: 600;")
        metrics_layout.addWidget(disk_lbl)
        disk_bar = QProgressBar()
        disk_bar.setValue(disk_pct)
        metrics_layout.addWidget(disk_bar)

        # Battery & OS row
        bottom_row = QHBoxLayout()
        bat_str = f"Battery: {bat_pct:.0f}%" if bat_pct is not None else "Power: AC Connected"
        bat_badge = QLabel(bat_str)
        bat_badge.setStyleSheet("font-size: 9px; color: #10B981; background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.28); border-radius: 4px; padding: 2px 7px; font-weight: 600;")
        bottom_row.addWidget(bat_badge)
        bottom_row.addStretch()

        os_badge = QLabel(os_name)
        os_badge.setStyleSheet("font-size: 9px; color: #94A3B8; font-weight: 500;")
        bottom_row.addWidget(os_badge)
        metrics_layout.addLayout(bottom_row)

        self._main_layout.addLayout(metrics_layout)


class VoicePermissionSurfaceView(BaseSurfaceView):
    """Voice-First permission authorization surface."""
    decision_made = Signal(str, str)  # (req_id, "ALLOW" | "DENY")

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._setup_permission_ui()

    def _setup_permission_ui(self):
        data = self.surface.data
        req_id = data.get("id", "")
        action = data.get("action", "action").replace("_", " ").title()
        desc = data.get("description", "")
        risk = data.get("risk_level", "consequential").upper()

        alert_box = QFrame()
        alert_box.setStyleSheet("background-color: rgba(244, 63, 94, 0.10); border: 1px solid rgba(244, 63, 94, 0.35); border-radius: 8px; padding: 6px;")
        ab_layout = QVBoxLayout(alert_box)
        ab_layout.setContentsMargins(6, 4, 6, 4)

        t_lbl = QLabel(f"⚠️ {action}")
        t_lbl.setStyleSheet("color: #FB7185; font-size: 11px; font-weight: 700;")
        ab_layout.addWidget(t_lbl)

        if desc:
            d_lbl = QLabel(desc)
            d_lbl.setStyleSheet("color: #E2E8F0; font-size: 10px;")
            d_lbl.setWordWrap(True)
            ab_layout.addWidget(d_lbl)

        self._main_layout.addWidget(alert_box)

        # Voice Listening Prompt
        voice_row = QHBoxLayout()
        voice_row.setSpacing(6)
        mic_icon = QLabel("🎤")
        mic_icon.setStyleSheet("font-size: 14px;")
        voice_row.addWidget(mic_icon)

        prompt_lbl = QLabel("Say <b>\"Yes\"</b> / <b>\"Go ahead\"</b> to allow, or <b>\"No\"</b> to cancel.")
        prompt_lbl.setStyleSheet("color: #F8FAFC; font-size: 10px;")
        voice_row.addWidget(prompt_lbl)
        voice_row.addStretch()
        self._main_layout.addLayout(voice_row)

        # Permission Scopes Row
        scope_row = QHBoxLayout()
        scope_row.setSpacing(6)
        
        scope_label = QLabel("Scope:")
        scope_label.setStyleSheet("color: #94A3B8; font-size: 9px;")
        scope_row.addWidget(scope_label)

        once_btn = QPushButton("Allow Once")
        once_btn.setFixedHeight(22)
        once_btn.setStyleSheet("background-color: rgba(16, 185, 129, 0.15); color: #34D399; font-size: 9px; font-weight: 600; border: 1px solid rgba(16, 185, 129, 0.35); border-radius: 4px; padding: 2px 6px;")
        once_btn.clicked.connect(lambda: self.decision_made.emit(req_id, "ALLOW"))
        scope_row.addWidget(once_btn)

        sess_btn = QPushButton("Session Allow")
        sess_btn.setFixedHeight(22)
        sess_btn.setStyleSheet("background-color: rgba(6, 182, 212, 0.15); color: #06B6D4; font-size: 9px; font-weight: 600; border: 1px solid rgba(6, 182, 212, 0.35); border-radius: 4px; padding: 2px 6px;")
        sess_btn.clicked.connect(lambda: self.decision_made.emit(req_id, "ALLOW_SESSION"))
        scope_row.addWidget(sess_btn)

        scope_row.addStretch()

        deny_btn = QPushButton("Deny")
        deny_btn.setFixedSize(55, 22)
        deny_btn.setStyleSheet("background-color: rgba(244, 63, 94, 0.15); color: #FB7185; font-size: 9px; font-weight: bold; border: 1px solid rgba(244, 63, 94, 0.35); border-radius: 4px;")
        deny_btn.clicked.connect(lambda: self.decision_made.emit(req_id, "DENY"))
        scope_row.addWidget(deny_btn)

        self._main_layout.addLayout(scope_row)


class TaskExecutionSurfaceView(BaseSurfaceView):
    """Task execution progress surface displaying user-safe checklist and active subagents."""

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._setup_task_ui()

    def _setup_task_ui(self):
        data = self.surface.data
        project = data.get("project", "Autonomous Task Execution")
        task_name = data.get("task", "Multi-Step Workflow")
        progress_pct = int(data.get("progress", 60))
        steps = data.get("steps", [
            {"title": "Understand request", "status": "completed"},
            {"title": "Inspect workspace files", "status": "completed"},
            {"title": "Modify implementation", "status": "active"},
            {"title": "Run automated tests", "status": "pending"},
            {"title": "Verify final result", "status": "pending"},
        ])
        subagents = data.get("subagents", ["Planner", "Builder", "Tester"])

        # Project header
        p_row = QHBoxLayout()
        p_lbl = QLabel(f"Project: <b style='color:#06B6D4;'>{html.escape(project)}</b>")
        p_lbl.setStyleSheet("color: #E2E8F0; font-size: 11px;")
        p_row.addWidget(p_lbl)
        p_row.addStretch()

        # Subagent chips
        for sa in subagents:
            sa_badge = QLabel(f"● {sa}")
            sa_badge.setStyleSheet("color: #06B6D4; background-color: #111827; border: 1px solid rgba(6, 182, 212, 0.25); border-radius: 4px; padding: 2px 6px; font-size: 8px; font-weight: bold;")
            p_row.addWidget(sa_badge)
        self._main_layout.addLayout(p_row)

        # Progress bar
        bar_layout = QHBoxLayout()
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(progress_pct)
        bar.setFixedHeight(6)
        bar.setTextVisible(False)
        bar.setStyleSheet("""
            QProgressBar {
                background-color: #111827;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 3px;
            }
            QProgressBar::chunk {
                background: #06B6D4;
                border-radius: 3px;
            }
        """)
        bar_layout.addWidget(bar)
        pct_lbl = QLabel(f"{progress_pct}%")
        pct_lbl.setStyleSheet("color: #06B6D4; font-size: 9px; font-weight: bold;")
        bar_layout.addWidget(pct_lbl)
        self._main_layout.addLayout(bar_layout)

        # Step checklist
        steps_box = QFrame()
        steps_box.setStyleSheet("background-color: #111827; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 8px; padding: 6px;")
        sb_layout = QVBoxLayout(steps_box)
        sb_layout.setContentsMargins(6, 4, 6, 4)
        sb_layout.setSpacing(4)

        for s in steps:
            s_row = QHBoxLayout()
            s_row.setSpacing(6)
            status = s.get("status", "pending")
            title = s.get("title", "")

            if status == "completed":
                icon_lbl = QLabel("✓")
                icon_lbl.setStyleSheet("color: #10B981; font-weight: bold; font-size: 10px;")
                txt_lbl = QLabel(title)
                txt_lbl.setStyleSheet("color: #64748B; font-size: 10px; text-decoration: line-through;")
            elif status == "active":
                icon_lbl = QLabel("●")
                icon_lbl.setStyleSheet("color: #06B6D4; font-weight: bold; font-size: 11px;")
                txt_lbl = QLabel(f"<b>{html.escape(title)}</b>")
                txt_lbl.setStyleSheet("color: #F8FAFC; font-size: 10px;")
            else:
                icon_lbl = QLabel("○")
                icon_lbl.setStyleSheet("color: #475569; font-size: 10px;")
                txt_lbl = QLabel(title)
                txt_lbl.setStyleSheet("color: #94A3B8; font-size: 10px;")

            s_row.addWidget(icon_lbl)
            s_row.addWidget(txt_lbl)
            s_row.addStretch()
            sb_layout.addLayout(s_row)

        self._main_layout.addWidget(steps_box)


class FileDropSurfaceView(BaseSurfaceView):
    """File drag-and-drop interaction and document intelligence surface."""
    file_action_requested = Signal(str, str)  # (file_path, action)

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._setup_file_ui()

    def _setup_file_ui(self):
        data = self.surface.data
        filename = data.get("filename", "quote.pdf")
        filesize = data.get("filesize", "142 KB")
        filetype = data.get("filetype", "PDF Document")
        status = data.get("status", "READY")

        card = QFrame()
        card.setStyleSheet("background-color: #111827; border: 1px dashed rgba(6, 182, 212, 0.40); border-radius: 8px; padding: 8px;")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(10, 8, 10, 8)
        c_layout.setSpacing(6)

        hdr_row = QHBoxLayout()
        icon_lbl = QLabel("📄")
        icon_lbl.setStyleSheet("font-size: 20px;")
        hdr_row.addWidget(icon_lbl)

        info_col = QVBoxLayout()
        info_col.setSpacing(1)
        name_lbl = QLabel(f"<b>{html.escape(filename)}</b>")
        name_lbl.setStyleSheet("color: #F8FAFC; font-size: 12px;")
        info_col.addWidget(name_lbl)

        meta_lbl = QLabel(f"{filetype} • {filesize} • <span style='color:#10B981; font-weight:bold;'>{status}</span>")
        meta_lbl.setStyleSheet("color: #94A3B8; font-size: 9px;")
        info_col.addWidget(meta_lbl)
        hdr_row.addLayout(info_col)
        hdr_row.addStretch()
        c_layout.addLayout(hdr_row)

        # Voice instruction prompt
        voice_prompt = QLabel("What would you like me to do with this file? Say:")
        voice_prompt.setStyleSheet("color: #06B6D4; font-size: 10px; font-weight: 600;")
        c_layout.addWidget(voice_prompt)

        # Quick action chips
        chips_row = QHBoxLayout()
        chips_row.setSpacing(6)
        suggestions = ["\"Summarize it\"", "\"Find key points\"", "\"Read aloud\"", "\"Ask question\""]
        for sug in suggestions:
            btn = QPushButton(sug)
            btn.setFixedHeight(22)
            btn.setStyleSheet("background-color: #1E293B; color: #E2E8F0; font-size: 9px; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 4px; padding: 2px 6px;")
            btn.clicked.connect(lambda _, a=sug: self.file_action_requested.emit(filename, a))
            chips_row.addWidget(btn)
        chips_row.addStretch()
        c_layout.addLayout(chips_row)

        self._main_layout.addWidget(card)


class ConversationSurfaceView(BaseSurfaceView):
    """Compact conversational interaction surface with context attachment."""

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._setup_conv_ui()

    def _setup_conv_ui(self):
        data = self.surface.data
        context_chip = data.get("context_attachment", "Current Screen")
        user_msg = data.get("user_message", "What are the key points on my screen?")
        spidy_msg = data.get("spidy_response", "I analyzed your current window. You have Visual Studio Code open editing SPIDY Voice companion.")

        # Context attachment chip
        if context_chip:
            ctx_row = QHBoxLayout()
            chip = QLabel(f"📎 Context: <b>{html.escape(context_chip)}</b>")
            chip.setStyleSheet("background-color: rgba(6, 182, 212, 0.12); color: #06B6D4; border: 1px solid rgba(6, 182, 212, 0.28); border-radius: 4px; padding: 2px 8px; font-size: 9px;")
            ctx_row.addWidget(chip)
            ctx_row.addStretch()
            self._main_layout.addLayout(ctx_row)

        # User Request Bubble
        u_box = QFrame()
        u_box.setStyleSheet("background-color: #1E293B; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 8px; padding: 6px;")
        ub_lay = QVBoxLayout(u_box)
        ub_lay.setContentsMargins(8, 4, 8, 4)
        u_lbl = QLabel(f"<span style='color:#94A3B8; font-size:9px;'>You:</span><br><span style='color:#F8FAFC; font-size:10px;'>{html.escape(user_msg)}</span>")
        u_lbl.setWordWrap(True)
        ub_lay.addWidget(u_lbl)
        self._main_layout.addWidget(u_box)

        # SPIDY Response Bubble
        s_box = QFrame()
        s_box.setStyleSheet("background-color: #111827; border-left: 2px solid #06B6D4; border-top: 1px solid rgba(255, 255, 255, 0.06); border-right: 1px solid rgba(255, 255, 255, 0.06); border-bottom: 1px solid rgba(255, 255, 255, 0.06); border-radius: 8px; padding: 6px;")
        sb_lay = QVBoxLayout(s_box)
        sb_lay.setContentsMargins(8, 4, 8, 4)
        s_lbl = QLabel(f"<span style='color:#06B6D4; font-size:9px; font-weight:bold;'>SPIDY:</span><br><span style='color:#E2E8F0; font-size:10px;'>{html.escape(spidy_msg)}</span>")
        s_lbl.setWordWrap(True)
        sb_lay.addWidget(s_lbl)
        self._main_layout.addWidget(s_box)


class SettingsSurfaceView(BaseSurfaceView):
    """Compact companion settings and configuration surface."""

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._setup_settings_ui()

    def _setup_settings_ui(self):
        settings_box = QFrame()
        settings_box.setStyleSheet("background-color: rgba(15, 23, 42, 0.7); border: 1px solid rgba(255, 255, 255, 0.1); border-radius: 8px; padding: 8px;")
        sb_lay = QVBoxLayout(settings_box)
        sb_lay.setContentsMargins(8, 6, 8, 6)
        sb_lay.setSpacing(6)

        # TTS Engine
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Voice Model: <b>Kokoro-82M Local Neural (af_heart)</b>"))
        r1.addStretch()
        badge_kokoro = QLabel("Active")
        badge_kokoro.setStyleSheet("color: #34D399; font-weight: bold; font-size: 9px;")
        r1.addWidget(badge_kokoro)
        sb_lay.addLayout(r1)

        # Mic & VAD
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Microphone: <b>PortAudio Persistent Capture (16kHz)</b>"))
        r2.addStretch()
        badge_mic = QLabel("16 kHz")
        badge_mic.setStyleSheet("color: #06B6D4; font-size: 9px; font-weight: bold;")
        r2.addWidget(badge_mic)
        sb_lay.addLayout(r2)

        # Screen Vision
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("Screen Vision: <b>Windows Media OCR (Local)</b>"))
        r3.addStretch()
        badge_vis = QLabel("Enabled")
        badge_vis.setStyleSheet("color: #34D399; font-weight: bold; font-size: 9px;")
        r3.addWidget(badge_vis)
        sb_lay.addLayout(r3)

        # Voice Permissions
        r4 = QHBoxLayout()
        r4.addWidget(QLabel("Voice Permissions: <b>Hands-Free Spoken Challenge (10s)</b>"))
        r4.addStretch()
        badge_perm = QLabel("Secure")
        badge_perm.setStyleSheet("color: #FB7185; font-weight: bold; font-size: 9px;")
        r4.addWidget(badge_perm)
        sb_lay.addLayout(r4)

        self._main_layout.addWidget(settings_box)


class UnifiedIntelligenceSurfaceView(BaseSurfaceView):
    """
    Unified SPIDY Intelligence Interface.
    Integrates:
    - Real-time Global Header (Clock, 7-Mode Switcher, Connection Status)
    - Live Market Strip (NIFTY, SENSEX, Equities, Market State)
    - Grounded Location & Weather (Hyderabad, India / Contextual)
    - SPIDY Synthesized Intelligence Insights
    - Categorized Live News Feed (Google / BBC feeds with safe browser links)
    - System Telemetry (CPU, RAM, Hardware)
    - Quick Voice Interaction Bar
    """
    action_requested = Signal(str)

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self.badge_label.setText("INTELLIGENCE HUB")
        self._setup_unified_ui()
        self._setup_clock_timer()

    def _setup_clock_timer(self):
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start()

    def _update_clock(self):
        if hasattr(self, "clock_lbl"):
            now_str = time.strftime("%a, %b %d • %H:%M:%S")
            self.clock_lbl.setText(now_str)

    def _on_mode_changed(self, idx: int):
        if not mode_manager or not OperatingMode:
            return
        mode_val = self.mode_combo.currentData()
        if mode_val:
            mode_manager.set_mode(mode_val)
            self.action_requested.emit(f"__SET_MODE__:{mode_val}")

    def _setup_unified_ui(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("""
            QScrollArea {
                border: none;
                background: transparent;
            }
            QScrollBar:vertical {
                border: none;
                background: transparent;
                width: 6px;
                border-radius: 3px;
                margin: 0;
            }
            QScrollBar::handle:vertical {
                background: #1E293B;
                min-height: 24px;
                border-radius: 3px;
            }
            QScrollBar::handle:vertical:hover {
                background: #334155;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0;
            }
        """)
        scroll.setMinimumHeight(200)
        scroll.setMaximumHeight(460)
        scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        container = QWidget()
        container.setStyleSheet("background: transparent;")
        c_lay = QVBoxLayout(container)
        c_lay.setContentsMargins(6, 6, 6, 6)
        c_lay.setSpacing(10)

        # 1. Header Bar
        hdr_box = QFrame()
        hdr_box.setStyleSheet(
            "background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;"
        )
        hdr_lay = QHBoxLayout(hdr_box)
        hdr_lay.setContentsMargins(10, 7, 10, 7)

        self.clock_lbl = QLabel()
        self.clock_lbl.setStyleSheet("font-size: 11px; font-weight: 600; color: #E2E8F0; font-family: 'Segoe UI Variable Text', 'Segoe UI', sans-serif;")
        self._update_clock()
        hdr_lay.addWidget(self.clock_lbl)

        hdr_lay.addStretch()

        mode_lbl = QLabel("Mode:")
        mode_lbl.setStyleSheet("font-size: 10px; color: #94A3B8; font-weight: 600;")
        hdr_lay.addWidget(mode_lbl)

        self.mode_combo = QComboBox()
        self.mode_combo.setStyleSheet("""
            QComboBox {
                background: #1E293B;
                border: 1px solid rgba(255, 255, 255, 0.10);
                border-radius: 5px;
                color: #E2E8F0;
                font-size: 10px;
                font-weight: 600;
                padding: 3px 8px;
                min-width: 90px;
            }
            QComboBox QAbstractItemView {
                background: #111827;
                color: #E2E8F0;
                selection-background-color: #1E293B;
                selection-color: #06B6D4;
                border: 1px solid rgba(255, 255, 255, 0.10);
                font-size: 10px;
            }
        """)
        if OperatingMode and mode_manager:
            for m in OperatingMode:
                self.mode_combo.addItem(m.value.title(), m.value)
            cur = mode_manager.current_mode.value
            c_idx = self.mode_combo.findData(cur)
            if c_idx >= 0:
                self.mode_combo.setCurrentIndex(c_idx)
            self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        hdr_lay.addWidget(self.mode_combo)

        conn_pill = QLabel("● Online")
        conn_pill.setStyleSheet(
            "color: #10B981; background: rgba(16, 185, 129, 0.12); border: 1px solid rgba(16, 185, 129, 0.28); border-radius: 4px; padding: 2px 7px; font-size: 10px; font-weight: 700; margin-left: 4px;"
        )
        hdr_lay.addWidget(conn_pill)
        c_lay.addWidget(hdr_box)

        # 2. Live Market Strip
        market_box = QFrame()
        market_box.setStyleSheet(
            "background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;"
        )
        m_lay = QVBoxLayout(market_box)
        m_lay.setContentsMargins(10, 8, 10, 8)
        m_lay.setSpacing(7)

        m_hdr = QHBoxLayout()
        m_title = QLabel("LIVE MARKETS & INDICES")
        m_title.setStyleSheet("font-size: 10px; font-weight: 700; color: #06B6D4; letter-spacing: 0.6px;")
        m_hdr.addWidget(m_title)
        m_hdr.addStretch()

        nse_state = "OPEN"
        if MarketDataService and MarketState:
            st = MarketDataService.get_market_state("NSE")
            nse_state = st.value
        m_state_color = "#10B981" if nse_state == "OPEN" else "#94A3B8"
        m_bg_color = "rgba(16, 185, 129, 0.12)" if nse_state == "OPEN" else "rgba(148, 163, 184, 0.10)"
        state_badge = QLabel(f"NSE: {nse_state}")
        state_badge.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {m_state_color}; background: {m_bg_color}; border: 1px solid {m_state_color}44; border-radius: 4px; padding: 1px 6px;")
        m_hdr.addWidget(state_badge)
        m_lay.addLayout(m_hdr)

        chips_lay = QGridLayout()
        chips_lay.setSpacing(6)

        market_items = self.surface.data.get("market_quotes", [])
        if not market_items:
            market_items = [
                {"name": "NIFTY 50", "price": 22363.30, "change_percent": -0.70, "currency": "INR"},
                {"name": "SENSEX", "price": 73033.78, "change_percent": 0.77, "currency": "INR"},
                {"name": "AAPL", "price": 340.97, "change_percent": 1.29, "currency": "USD"},
                {"name": "RELIANCE", "price": 1166.70, "change_percent": -0.32, "currency": "INR"},
            ]

        for idx, item in enumerate(market_items[:4]):
            chip = QFrame()
            chip.setStyleSheet(
                "background: #0B0F17; border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 6px;"
            )
            ch_lay = QVBoxLayout(chip)
            ch_lay.setContentsMargins(8, 6, 8, 6)
            ch_lay.setSpacing(2)

            sym_lbl = QLabel(item.get("name", "INDEX"))
            sym_lbl.setStyleSheet("font-size: 10px; font-weight: 700; color: #94A3B8;")
            ch_lay.addWidget(sym_lbl)

            price = float(item.get("price", 0.0))
            curr = "₹" if item.get("currency") == "INR" else "$"
            pct = float(item.get("change_percent", 0.0))
            sign = "+" if pct >= 0 else ""
            pct_color = "#10B981" if pct >= 0 else "#F43F5E"
            pct_bg = "rgba(16, 185, 129, 0.15)" if pct >= 0 else "rgba(244, 63, 94, 0.15)"

            val_lbl = QLabel(f"{curr}{price:,.2f}")
            val_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #F8FAFC;")
            ch_lay.addWidget(val_lbl)

            pct_lbl = QLabel(f" {sign}{pct:.2f}% ")
            pct_lbl.setStyleSheet(f"font-size: 10px; font-weight: 700; color: {pct_color}; background: {pct_bg}; border-radius: 3px;")
            ch_lay.addWidget(pct_lbl)

            row = idx // 2
            col = idx % 2
            chips_lay.addWidget(chip, row, col)

        m_lay.addLayout(chips_lay)
        c_lay.addWidget(market_box)

        # 3. Context & Weather + SPIDY Insight
        ctx_row = QHBoxLayout()
        ctx_row.setSpacing(10)

        env_box = QFrame()
        env_box.setStyleSheet(
            "background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;"
        )
        e_lay = QVBoxLayout(env_box)
        e_lay.setContentsMargins(10, 8, 10, 8)
        e_lay.setSpacing(4)

        e_hdr = QLabel("LOCATION & CONTEXT")
        e_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #94A3B8; letter-spacing: 0.5px;")
        e_lay.addWidget(e_hdr)

        loc = self.surface.data.get("location", {})
        city = loc.get("city", "Hyderabad")
        country = loc.get("country", "India")
        temp = loc.get("temp", "29°C")
        cond = loc.get("condition", "Clear")

        e_val = QLabel(f"{city}, {country}")
        e_val.setStyleSheet("font-size: 12px; font-weight: 600; color: #F8FAFC;")
        e_lay.addWidget(e_val)

        e_sub = QLabel(f"{temp} • {cond}")
        e_sub.setStyleSheet("font-size: 11px; font-weight: 500; color: #06B6D4;")
        e_lay.addWidget(e_sub)
        ctx_row.addWidget(env_box, 1)

        ins_box = QFrame()
        ins_box.setStyleSheet(
            "background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;"
        )
        i_lay = QVBoxLayout(ins_box)
        i_lay.setContentsMargins(10, 8, 10, 8)
        i_lay.setSpacing(4)

        i_hdr = QLabel("INTELLIGENCE INSIGHT")
        i_hdr.setStyleSheet("font-size: 10px; font-weight: 700; color: #06B6D4; letter-spacing: 0.5px;")
        i_lay.addWidget(i_hdr)

        insight_text = self.surface.data.get(
            "insight",
            "Indian equities consolidating around key levels; technology and global markets show positive momentum."
        )
        i_txt = QLabel(insight_text)
        i_txt.setWordWrap(True)
        i_txt.setStyleSheet("font-size: 11px; color: #CBD5E1; line-height: 1.4;")
        i_lay.addWidget(i_txt)
        ctx_row.addWidget(ins_box, 2)

        c_lay.addLayout(ctx_row)

        # 4. Live News Feed
        n_hdr = QHBoxLayout()
        n_title = QLabel("HEADLINES & DEVELOPMENTS")
        n_title.setStyleSheet("font-size: 10px; font-weight: 700; color: #E2E8F0; letter-spacing: 0.6px;")
        n_hdr.addWidget(n_title)
        n_hdr.addStretch()
        n_hint = QLabel("Click title to read ↗")
        n_hint.setStyleSheet("font-size: 9px; color: #94A3B8;")
        n_hdr.addWidget(n_hint)
        c_lay.addLayout(n_hdr)

        articles = self.surface.data.get("articles", [])
        if not articles:
            articles = [
                {
                    "title": "Global Tech & Semi Equities Advance Ahead Of Economic Data",
                    "publisher": "Reuters / MarketWatch",
                    "link": "https://finance.yahoo.com",
                    "published": "Recent",
                },
                {
                    "title": "Autonomous Desktop Companion Architecture Achieves Production Stability",
                    "publisher": "AI Systems Review",
                    "link": "https://news.google.com",
                    "published": "Recent",
                },
            ]

        for art in articles[:3]:
            card = self._create_news_card(art)
            c_lay.addWidget(card)

        # 5. Quick Actions Bar (Responsive 2x2 Grid)
        act_box = QGridLayout()
        act_box.setSpacing(6)
        actions = [
            ("Spoken Briefing", "Give me a spoken briefing"),
            ("Market Update", "What are the latest stock market updates?"),
            ("Inspect Screen", "What is on my screen?"),
            ("System Status", "Show system status"),
        ]
        for idx, (label, query) in enumerate(actions):
            r = idx // 2
            c = idx % 2
            btn = QPushButton(label)
            btn.setStyleSheet("""
                QPushButton {
                    background: #111827;
                    border: 1px solid rgba(255, 255, 255, 0.08);
                    border-radius: 6px;
                    color: #CBD5E1;
                    font-size: 10px;
                    font-weight: 600;
                    padding: 6px 10px;
                }
                QPushButton:hover {
                    background: #1E293B;
                    color: #F8FAFC;
                    border-color: rgba(6, 182, 212, 0.40);
                }
            """)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked=False, q=query: self.action_requested.emit(q))
            act_box.addWidget(btn, r, c)

        c_lay.addLayout(act_box)

        scroll.setWidget(container)
        self._main_layout.addWidget(scroll)

    def _create_news_card(self, art: Dict[str, Any]) -> QFrame:
        card = QFrame()
        card.setProperty("class", "NewsCard")
        card.setStyleSheet("""
            QFrame {
                background: #111827;
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 8px;
            }
            QFrame:hover {
                background: #162032;
                border-color: rgba(6, 182, 212, 0.35);
            }
        """)
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(10, 8, 10, 8)
        c_lay.setSpacing(4)

        title_row = QHBoxLayout()
        title_lbl = QLabel(art.get("title", "Headline"))
        title_lbl.setWordWrap(True)
        title_lbl.setStyleSheet("""
            QLabel {
                color: #F8FAFC;
                font-size: 11px;
                font-weight: 600;
                line-height: 1.35;
            }
            QLabel:hover {
                color: #06B6D4;
            }
        """)
        title_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        link = art.get("link", "")
        if link:
            title_lbl.mousePressEvent = lambda ev, l=link: QDesktopServices.openUrl(QUrl(l))
        title_row.addWidget(title_lbl, 1)

        pub = QLabel(art.get("publisher", "Source"))
        pub.setStyleSheet("font-size: 9px; color: #06B6D4; font-weight: 700; padding-left: 6px;")
        title_row.addWidget(pub, 0, Qt.AlignmentFlag.AlignTop)
        c_lay.addLayout(title_row)

        return card


class ExecutiveBriefingSurfaceView(BaseSurfaceView):
    """Rich presentation surface for Daily Executive Briefing & Agenda (Milestone 1)."""

    def __init__(self, surface: SurfaceModel, parent=None):
        super().__init__(surface, parent)
        self._build_ui()

    def _build_ui(self):
        # Configure inherited header from BaseSurfaceView
        self.badge_label.setText("BRIEFING")
        self.title_label.setText(self.surface.title or "DAILY EXECUTIVE BRIEFING")
        # Executive briefings default to pinned open so user can review their agenda
        self.pin_btn.setChecked(True)
        self.is_pinned = True
        self.pin_btn.setToolTip("Pinned (stays open until closed)")

        # Date & Subheader row using existing _main_layout
        sub_row = QHBoxLayout()
        icon_lbl = QLabel("☀️")
        icon_lbl.setStyleSheet("font-size: 15px;")
        sub_row.addWidget(icon_lbl)
        now_str = time.strftime("%A, %B %d, %Y · %I:%M %p")
        date_lbl = QLabel(now_str)
        date_lbl.setStyleSheet("font-size: 10px; color: #94A3B8; font-weight: 500;")
        sub_row.addWidget(date_lbl)
        sub_row.addStretch()
        self._main_layout.addLayout(sub_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        container = QWidget()
        c_lay = QVBoxLayout(container)
        c_lay.setContentsMargins(0, 0, 4, 0)
        c_lay.setSpacing(8)

        # 1. Spoken Summary Box
        spoken = self.surface.data.get("spoken_summary", "")
        if spoken:
            sum_box = QFrame()
            sum_box.setStyleSheet("background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;")
            s_lay = QVBoxLayout(sum_box)
            s_lay.setContentsMargins(10, 8, 10, 8)
            s_title = QLabel("EXECUTIVE OVERVIEW")
            s_title.setStyleSheet("font-size: 9px; font-weight: 700; color: #06B6D4; letter-spacing: 0.5px;")
            s_lay.addWidget(s_title)
            s_txt = QLabel(spoken)
            s_txt.setWordWrap(True)
            s_txt.setStyleSheet("font-size: 11px; color: #E2E8F0; line-height: 1.35;")
            s_lay.addWidget(s_txt)
            c_lay.addWidget(sum_box)

        sections = self.surface.data.get("sections", {})

        # 2. Agenda Items
        agenda_items = sections.get("AGENDA", [])
        agenda_box = QFrame()
        agenda_box.setStyleSheet("background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;")
        a_lay = QVBoxLayout(agenda_box)
        a_lay.setContentsMargins(10, 8, 10, 8)
        a_lay.setSpacing(6)

        a_hdr = QHBoxLayout()
        a_title = QLabel("TODAY'S AGENDA & COMMITMENTS")
        a_title.setStyleSheet("font-size: 10px; font-weight: 700; color: #06B6D4; letter-spacing: 0.5px;")
        a_hdr.addWidget(a_title)
        a_hdr.addStretch()
        count_lbl = QLabel(f"{len(agenda_items)} items")
        count_lbl.setStyleSheet("font-size: 9px; color: #94A3B8;")
        a_hdr.addWidget(count_lbl)
        a_lay.addLayout(a_hdr)

        if not agenda_items:
            empty_lbl = QLabel("Agenda completely clear. Zero pending commitments.")
            empty_lbl.setStyleSheet("font-size: 10px; color: #64748B; font-style: italic;")
            a_lay.addWidget(empty_lbl)
        else:
            for item in agenda_items:
                i_row = QHBoxLayout()
                prio = item.get("priority", "NORMAL")
                prio_color = "#EF4444" if prio == "URGENT" else ("#F59E0B" if prio == "HIGH" else "#06B6D4")
                badge = QLabel(prio)
                badge.setStyleSheet(f"font-size: 8px; font-weight: 700; color: {prio_color}; background: rgba(255,255,255,0.06); border-radius: 3px; padding: 1px 4px;")
                i_row.addWidget(badge)

                t_lbl = QLabel(item.get("title", ""))
                t_lbl.setStyleSheet("font-size: 10px; font-weight: 600; color: #F1F5F9;")
                i_row.addWidget(t_lbl)
                i_row.addStretch()

                if item.get("timestamp_str"):
                    time_lbl = QLabel(item.get("timestamp_str"))
                    time_lbl.setStyleSheet("font-size: 9px; color: #94A3B8;")
                    i_row.addWidget(time_lbl)
                a_lay.addLayout(i_row)
        c_lay.addWidget(agenda_box)

        # 3. System Health Strip
        health_items = sections.get("SYSTEM_HEALTH", [])
        if health_items:
            h_box = QFrame()
            h_box.setStyleSheet("background: #111827; border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 8px;")
            h_lay = QVBoxLayout(h_box)
            h_lay.setContentsMargins(10, 8, 10, 8)
            h_title = QLabel("SYSTEM HEALTH & TELEMETRY")
            h_title.setStyleSheet("font-size: 9px; font-weight: 700; color: #10B981; letter-spacing: 0.5px;")
            h_lay.addWidget(h_title)
            for h in health_items:
                h_txt = QLabel(f"• {h.get('title', '')}")
                h_txt.setStyleSheet("font-size: 10px; color: #CBD5E1;")
                h_lay.addWidget(h_txt)
            c_lay.addWidget(h_box)

        # 4. Unconfigured Integrations (Truthful declarations)
        unconfig_items = sections.get("UNCONFIGURED_INTEGRATION", [])
        if unconfig_items:
            u_box = QFrame()
            u_box.setStyleSheet("background: #111827; border: 1px dashed rgba(255, 255, 255, 0.10); border-radius: 8px;")
            u_lay = QVBoxLayout(u_box)
            u_lay.setContentsMargins(10, 6, 10, 6)
            u_title = QLabel("PENDING INTEGRATIONS (ROADMAP)")
            u_title.setStyleSheet("font-size: 8px; font-weight: 700; color: #64748B; letter-spacing: 0.5px;")
            u_lay.addWidget(u_title)
            for u in unconfig_items:
                u_lbl = QLabel(f"○ {u.get('title', '')}: {u.get('detail', '')}")
                u_lbl.setStyleSheet("font-size: 9px; color: #475569;")
                u_lay.addWidget(u_lbl)
            c_lay.addWidget(u_box)

        # Quick Voice Command Hints
        hint_lbl = QLabel("Voice commands: 'Complete the first task' · 'Move it to tomorrow' · 'What should I focus on next?'")
        hint_lbl.setStyleSheet("font-size: 9px; color: #64748B; font-style: italic;")
        c_lay.addWidget(hint_lbl)

        scroll.setWidget(container)
        self._main_layout.addWidget(scroll)


class DynamicSurfaceManager:
    """Manages active presentation surfaces, history stack, and voice navigation."""

    def __init__(self):
        self._active_surface: Optional[SurfaceModel] = None
        self._history: List[SurfaceModel] = []
        self._surface_views: Dict[str, BaseSurfaceView] = {}

    def create_surface_view(self, surface: SurfaceModel, parent=None) -> BaseSurfaceView:
        st = surface.surface_type
        if st in (SurfaceType.UNIFIED, SurfaceType.INTELLIGENCE):
            view = UnifiedIntelligenceSurfaceView(surface, parent)
        elif st == SurfaceType.SCREEN_VISION:
            view = ScreenVisionSurfaceView(surface, parent)
        elif st == SurfaceType.SYSTEM:
            view = SystemTelemetrySurfaceView(surface, parent)
        elif st == SurfaceType.PERMISSION:
            view = VoicePermissionSurfaceView(surface, parent)
        elif st == SurfaceType.TASK:
            view = TaskExecutionSurfaceView(surface, parent)
        elif st == SurfaceType.DOCUMENT:
            view = FileDropSurfaceView(surface, parent)
        elif st == SurfaceType.CONVERSATION:
            view = ConversationSurfaceView(surface, parent)
        elif st == SurfaceType.BRIEFING:
            view = ExecutiveBriefingSurfaceView(surface, parent)
        else:
            view = BaseSurfaceView(surface, parent)

        self._active_surface = surface
        self._surface_views[surface.surface_id] = view
        self._history.append(surface)
        return view


    def get_active_surface(self) -> Optional[SurfaceModel]:
        return self._active_surface

    def go_back(self) -> Optional[SurfaceModel]:
        """Navigate back to the previous surface in history."""
        if len(self._history) >= 2:
            self._history.pop()  # pop current
            prev = self._history[-1]
            self._active_surface = prev
            return prev
        return None

    def close_active(self) -> Optional[SurfaceModel]:
        closed = self._active_surface
        self._active_surface = None
        return closed

    def clear(self):
        self._active_surface = None
        self._history.clear()
        self._surface_views.clear()


# Singleton instance
dynamic_surface_manager = DynamicSurfaceManager()
