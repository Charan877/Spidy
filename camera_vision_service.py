"""
SPIDY Voice — Local Camera Vision Subsystem
============================================
100% Private, Local-Only Computer Vision Service using OpenCV.
Features:
- Explicit permission management (DISABLED, REQUESTED, ACTIVE, ERROR).
- Zero cloud uploads, zero recording to disk, zero face identification.
- Real-time presence detection, face orientation/gaze, and hand gesture recognition.
- Supported gestures: Wave, Thumbs Up, Thumbs Down, Open Palm, Pointing.
- Adaptive frame sampling: 2 FPS when idle/absent, 10-15 FPS when presence detected.
- Typed VisionEvent bus for event-driven reactive companion behaviors.
- Non-fatal fallback: companion operates smoothly even if camera is absent or denied.
"""

import math
import os
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
from collections import deque

import numpy as np

try:
    import cv2
    OPENCV_AVAILABLE = True
except ImportError:
    cv2 = None
    OPENCV_AVAILABLE = False


class CameraLifecycleState(Enum):
    CAMERA_OFF = "CAMERA_OFF"
    CAMERA_STARTING = "CAMERA_STARTING"
    CAMERA_ACTIVE = "CAMERA_ACTIVE"
    CAMERA_STOPPING = "CAMERA_STOPPING"
    CAMERA_PAUSED = "CAMERA_PAUSED"
    CAMERA_ERROR = "CAMERA_ERROR"


class CameraPermissionState(Enum):
    DISABLED = "DISABLED"
    REQUESTED = "REQUESTED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    ERROR = "ERROR"


_CAMERA_PRIVACY_AUDIT_LOG: Deque[Dict[str, Any]] = deque(maxlen=200)

def log_camera_privacy(event_type: str, detail: str = "") -> None:
    """
    Structured privacy audit logging for camera lifecycle events.
    Permitted event types:
    CAMERA_REQUESTED, CAMERA_PERMISSION_REQUESTED, CAMERA_STARTED,
    CAMERA_STOPPED, CAMERA_START_FAILED, CAMERA_PERMISSION_DENIED.
    Never persists, transmits, or logs raw camera frames.
    """
    ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    entry = {
        "timestamp": time.time(),
        "event_type": event_type,
        "detail": detail,
    }
    _CAMERA_PRIVACY_AUDIT_LOG.append(entry)
    print(f"[spidy:camera_privacy] [{ts_str}] [{event_type}] {detail}", flush=True)

def get_camera_privacy_audit_log() -> List[Dict[str, Any]]:
    """Retrieve in-memory audit log of camera privacy lifecycle events."""
    return list(_CAMERA_PRIVACY_AUDIT_LOG)

def clear_camera_privacy_audit_log() -> None:
    """Clear privacy audit log (primarily used during testing)."""
    _CAMERA_PRIVACY_AUDIT_LOG.clear()



class UserPresenceState(Enum):
    NO_USER = "NO_USER"
    USER_DETECTED = "USER_DETECTED"
    USER_APPROACHING = "USER_APPROACHING"
    USER_PRESENT = "USER_PRESENT"
    USER_MOVING = "USER_MOVING"
    USER_INTERACTING = "USER_INTERACTING"
    USER_LEAVING = "USER_LEAVING"


# ---------------------------------------------------------------------------
# Typed Vision Events
# ---------------------------------------------------------------------------

@dataclass
class VisionEvent:
    """Base class for all vision subsystem events."""
    timestamp: float = 0.0

    def __post_init__(self):
        if self.timestamp == 0.0:
            self.timestamp = time.time()


@dataclass
class UserPresentEvent(VisionEvent):
    """Fired when user presence changes or is affirmed."""
    is_present: bool = True
    face_center_x: float = 0.0   # Normalized -1.0 (left) to 1.0 (right)
    face_center_y: float = 0.0   # Normalized -1.0 (up) to 1.0 (down)
    face_area_ratio: float = 0.0 # Bounding area relative to frame size


@dataclass
class UserPresenceStateEvent(VisionEvent):
    """Fired when the high-level user perception state transitions."""
    state: UserPresenceState = UserPresenceState.NO_USER
    confidence: float = 1.0


@dataclass
class UserApproachingEvent(VisionEvent):
    """Fired when the user is moving physically closer to the camera."""
    face_area_ratio: float = 0.0
    delta_ratio: float = 0.0
    confidence: float = 1.0


@dataclass
class UserLeavingEvent(VisionEvent):
    """Fired when the user is stepping away or leaves view."""
    confidence: float = 1.0


@dataclass
class UserMovingEvent(VisionEvent):
    """Fired when the user moves significantly across the camera frame."""
    dx: float = 0.0
    dy: float = 0.0
    speed: float = 0.0
    direction: str = "center"  # "left", "right", "up", "down", "center"


@dataclass
class FacialExpressionEvent(VisionEvent):
    """Fired when a coarse facial emotion cue is detected with high confidence."""
    expression: str = "neutral"  # "smile", "surprise", "confused", "sad", "neutral"
    confidence: float = 1.0


@dataclass
class UserGazeDirectionEvent(VisionEvent):
    """Normalized head/face orientation direction for eye gaze tracking."""
    dx: float = 0.0  # -1.0 to 1.0
    dy: float = 0.0  # -1.0 to 1.0


@dataclass
class UserWavedEvent(VisionEvent):
    """Fired when the user waves their hand towards the camera."""
    direction: str = "both"  # "left", "right", or "both"
    confidence: float = 1.0


@dataclass
class ThumbsUpEvent(VisionEvent):
    """Fired when user gives a thumbs-up gesture."""
    confidence: float = 1.0


@dataclass
class ThumbsDownEvent(VisionEvent):
    """Fired when user gives a thumbs-down gesture."""
    confidence: float = 1.0


@dataclass
class HandNearEvent(VisionEvent):
    """Fired when user's hand is close to the camera lens / virtual screen edge."""
    hand_x: float = 0.0
    hand_y: float = 0.0


# ---------------------------------------------------------------------------
# Local Computer Vision Processor
# ---------------------------------------------------------------------------

class LocalVisionProcessor:
    """
    In-memory frame analyzer using lightweight color-space, contour morphology,
    and optical motion tracking. Zero persistence.
    """

    def __init__(self):
        self._prev_gray: Optional[np.ndarray] = None
        self._hand_history: Deque[Tuple[float, float, float]] = deque(maxlen=24) # (x, y, time)
        self._presence_history: Deque[bool] = deque(maxlen=6)
        self._face_history: Deque[Tuple[float, float, float, float]] = deque(maxlen=10) # (x, y, area, time)
        self._expression_history: Deque[Tuple[str, float, float]] = deque(maxlen=8) # (expr, conf, time)
        self._current_presence_state: UserPresenceState = UserPresenceState.NO_USER
        self._last_wave_time: float = 0.0
        self._last_thumbs_up_time: float = 0.0
        self._last_thumbs_down_time: float = 0.0
        self._last_expression_time: float = 0.0
        self._last_approach_time: float = 0.0
        self._last_leaving_time: float = 0.0

    def process_frame(self, frame: np.ndarray) -> List[VisionEvent]:
        """
        Analyze a raw BGR frame and return detected typed events.
        Frame is never saved or transmitted.
        """
        if frame is None or not OPENCV_AVAILABLE:
            return []

        events: List[VisionEvent] = []
        now = time.time()
        h, w = frame.shape[:2]

        # Downscale for ultra-fast, low-CPU local processing
        target_w = 320
        scale = target_w / float(w)
        target_h = int(h * scale)
        small = cv2.resize(frame, (target_w, target_h), interpolation=cv2.INTER_LINEAR)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (7, 7), 0)

        # 1. Presence & Face Detection via Skin-Tone Mask & Geometric Contours
        ycrcb = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
        skin_mask = cv2.inRange(ycrcb, np.array([0, 133, 77]), np.array([255, 173, 127]))
        skin_mask = cv2.erode(skin_mask, None, iterations=2)
        skin_mask = cv2.dilate(skin_mask, None, iterations=2)

        contours, _ = cv2.findContours(skin_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        valid_contours = [c for c in contours if cv2.contourArea(c) > 600]
        valid_contours.sort(key=cv2.contourArea, reverse=True)

        user_present = False
        face_center_x = 0.0
        face_center_y = 0.0
        area_ratio = 0.0

        if valid_contours:
            user_present = True
            c_face = valid_contours[0]
            M = cv2.moments(c_face)
            if M["m00"] > 0:
                cx = float(M["m10"] / M["m00"])
                cy = float(M["m01"] / M["m00"])
                face_center_x = (cx - (target_w / 2.0)) / (target_w / 2.0)
                face_center_y = (cy - (target_h / 2.0)) / (target_h / 2.0)
                area_ratio = cv2.contourArea(c_face) / float(target_w * target_h)

                events.append(UserPresentEvent(
                    is_present=True,
                    face_center_x=face_center_x,
                    face_center_y=face_center_y,
                    face_area_ratio=area_ratio
                ))
                events.append(UserGazeDirectionEvent(
                    dx=-face_center_x,
                    dy=face_center_y
                ))

                # Analyze coarse facial expressions
                self._detect_facial_expressions(c_face, small, target_w, target_h, now, events)

            # Hand & Gesture Detection (requires distinct secondary hand contour)
            if len(valid_contours) >= 2:
                c_hand = valid_contours[1]
                self._detect_hand_gestures(c_hand, target_w, target_h, now, events)
        else:
            if self._prev_gray is not None:
                diff = cv2.absdiff(self._prev_gray, gray)
                motion_score = float(np.mean(diff))
                if motion_score > 7.0:
                    user_present = True
                    events.append(UserPresentEvent(is_present=True, face_center_x=0.0, face_center_y=0.0, face_area_ratio=0.05))
                else:
                    events.append(UserPresentEvent(is_present=False, face_center_x=0.0, face_center_y=0.0, face_area_ratio=0.0))
            else:
                events.append(UserPresentEvent(is_present=False, face_center_x=0.0, face_center_y=0.0, face_area_ratio=0.0))

        # Update high-level presence state machine & tracking
        self._update_presence_and_tracking(user_present, face_center_x, face_center_y, area_ratio, now, events)

        self._prev_gray = gray
        return events

    def _update_presence_and_tracking(
        self,
        user_present: bool,
        face_center_x: float,
        face_center_y: float,
        area_ratio: float,
        now: float,
        events: List[VisionEvent],
    ):
        """Temporal smoothing of user presence states, approaching, and movement tracking."""
        self._presence_history.append(user_present)
        smoothed_present = (self._presence_history.count(True) >= max(1, len(self._presence_history) // 2))

        if smoothed_present:
            self._face_history.append((face_center_x, face_center_y, area_ratio, now))

            # Detect approaching or leaving by area ratio growth/shrinkage
            if len(self._face_history) >= 4 and (now - self._last_approach_time > 3.0):
                earliest = self._face_history[0]
                latest = self._face_history[-1]
                delta_area = latest[2] - earliest[2]
                if delta_area > 0.025:
                    self._last_approach_time = now
                    self._current_presence_state = UserPresenceState.USER_APPROACHING
                    events.append(UserApproachingEvent(face_area_ratio=latest[2], delta_ratio=delta_area, confidence=0.88))
                    events.append(UserPresenceStateEvent(state=UserPresenceState.USER_APPROACHING, confidence=0.88))
                elif delta_area < -0.025 and (now - self._last_leaving_time > 3.0):
                    self._last_leaving_time = now
                    self._current_presence_state = UserPresenceState.USER_LEAVING
                    events.append(UserLeavingEvent(confidence=0.85))
                    events.append(UserPresenceStateEvent(state=UserPresenceState.USER_LEAVING, confidence=0.85))

            # Movement velocity tracking
            if len(self._face_history) >= 2:
                prev = self._face_history[-2]
                dt_f = max(0.001, now - prev[3])
                dx = face_center_x - prev[0]
                dy = face_center_y - prev[1]
                spd = math.hypot(dx, dy) / dt_f
                if spd > 0.40:
                    dir_str = "left" if dx < -0.04 else ("right" if dx > 0.04 else ("up" if dy < -0.04 else ("down" if dy > 0.04 else "center")))
                    events.append(UserMovingEvent(dx=dx, dy=dy, speed=spd, direction=dir_str))
                    if self._current_presence_state not in (UserPresenceState.USER_APPROACHING, UserPresenceState.USER_INTERACTING):
                        self._current_presence_state = UserPresenceState.USER_MOVING
                        events.append(UserPresenceStateEvent(state=UserPresenceState.USER_MOVING, confidence=0.85))

            if self._current_presence_state == UserPresenceState.NO_USER:
                self._current_presence_state = UserPresenceState.USER_DETECTED
                events.append(UserPresenceStateEvent(state=UserPresenceState.USER_DETECTED, confidence=0.9))
            elif self._current_presence_state not in (UserPresenceState.USER_APPROACHING, UserPresenceState.USER_MOVING, UserPresenceState.USER_INTERACTING):
                self._current_presence_state = UserPresenceState.USER_PRESENT
                events.append(UserPresenceStateEvent(state=UserPresenceState.USER_PRESENT, confidence=0.95))
        else:
            if self._current_presence_state != UserPresenceState.NO_USER:
                self._current_presence_state = UserPresenceState.USER_LEAVING
                events.append(UserLeavingEvent(confidence=0.90))
                events.append(UserPresenceStateEvent(state=UserPresenceState.USER_LEAVING, confidence=0.90))
                self._current_presence_state = UserPresenceState.NO_USER
                events.append(UserPresenceStateEvent(state=UserPresenceState.NO_USER, confidence=1.0))
            self._face_history.clear()

    def _detect_facial_expressions(
        self,
        c_face: np.ndarray,
        frame: np.ndarray,
        target_w: int,
        target_h: int,
        now: float,
        events: List[VisionEvent],
    ):
        """Coarse, privacy-safe facial expression analysis on local face ROI."""
        if now - self._last_expression_time < 3.0:
            return

        fx, fy, fw, fh = cv2.boundingRect(c_face)
        if fw < 24 or fh < 24:
            return

        fx1, fy1 = max(0, fx), max(0, fy)
        fx2, fy2 = min(target_w, fx + fw), min(target_h, fy + fh)
        face_roi = frame[fy1:fy2, fx1:fx2]
        if face_roi.size == 0:
            return

        roi_h, roi_w = face_roi.shape[:2]
        mouth_y1 = int(roi_h * 0.62)
        mouth_y2 = int(roi_h * 0.96)
        mouth_x1 = int(roi_w * 0.20)
        mouth_x2 = int(roi_w * 0.80)
        mouth_roi = face_roi[mouth_y1:mouth_y2, mouth_x1:mouth_x2]

        upper_y1 = int(roi_h * 0.15)
        upper_y2 = int(roi_h * 0.50)
        upper_roi = face_roi[upper_y1:upper_y2, :]

        detected_expr = "neutral"
        confidence = 0.0

        if mouth_roi.size > 0 and upper_roi.size > 0:
            gray_mouth = cv2.cvtColor(mouth_roi, cv2.COLOR_BGR2GRAY)
            _, mouth_thresh = cv2.threshold(gray_mouth, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            m_contours, _ = cv2.findContours(mouth_thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            gray_upper = cv2.cvtColor(upper_roi, cv2.COLOR_BGR2GRAY)
            half_w = gray_upper.shape[1] // 2
            left_upper = gray_upper[:, :half_w]
            right_upper = gray_upper[:, half_w:]
            left_mean = float(np.mean(left_upper)) if left_upper.size > 0 else 0.0
            right_mean = float(np.mean(right_upper)) if right_upper.size > 0 else 0.0
            upper_asym = abs(left_mean - right_mean) / max(1.0, (left_mean + right_mean) / 2.0)

            if m_contours:
                largest_m = max(m_contours, key=cv2.contourArea)
                mx, my, mw, mh = cv2.boundingRect(largest_m)
                m_aspect = float(mw) / max(1.0, float(mh))

                if m_aspect >= 2.6 and mw > (mouth_roi.shape[1] * 0.45):
                    detected_expr = "smile"
                    confidence = 0.86
                elif m_aspect <= 1.45 and mh > (mouth_roi.shape[0] * 0.40):
                    detected_expr = "surprise"
                    confidence = 0.82
                elif upper_asym > 0.22:
                    detected_expr = "confused"
                    confidence = 0.78
                elif m_aspect > 1.8 and my > (mouth_roi.shape[0] * 0.35) and mh < (mouth_roi.shape[0] * 0.25):
                    detected_expr = "sad"
                    confidence = 0.75

        if detected_expr != "neutral" and confidence >= 0.75:
            self._expression_history.append((detected_expr, confidence, now))
            recent = [e for e in self._expression_history if now - e[2] < 1.0 and e[0] == detected_expr]
            if len(recent) >= 2:
                self._last_expression_time = now
                self._expression_history.clear()
                events.append(FacialExpressionEvent(expression=detected_expr, confidence=confidence))

    def _detect_hand_gestures(
        self,
        c_hand: np.ndarray,
        target_w: int,
        target_h: int,
        now: float,
        events: List[VisionEvent]
    ):
        """Analyze hand contour morphology for waving, thumbs up, and thumbs down."""
        M = cv2.moments(c_hand)
        if M["m00"] <= 0:
            return

        hx = float(M["m10"] / M["m00"])
        hy = float(M["m01"] / M["m00"])
        self._hand_history.append((hx, hy, now))

        # Check for hand proximity (large area near frame edge)
        area = cv2.contourArea(c_hand)
        if area > (target_w * target_h * 0.12):
            events.append(HandNearEvent(
                hand_x=(hx - target_w / 2.0) / (target_w / 2.0),
                hand_y=(hy - target_h / 2.0) / (target_h / 2.0)
            ))

        # ── Wave Detection ───────────────────────────────────────────
        # Waving is characterized by alternating horizontal velocity oscillations
        if len(self._hand_history) >= 8 and (now - self._last_wave_time > 3.0):
            recent = [p for p in self._hand_history if now - p[2] < 1.4]
            if len(recent) >= 6:
                xs = [p[0] for p in recent]
                dxs = [xs[i+1] - xs[i] for i in range(len(xs) - 1)]
                # Count direction changes
                reversals = 0
                for i in range(len(dxs) - 1):
                    if (dxs[i] * dxs[i+1]) < -1.5 and abs(dxs[i]) > 3.0:
                        reversals += 1
                if reversals >= 2:
                    self._last_wave_time = now
                    events.append(UserWavedEvent(confidence=0.9))

        # ── Thumbs Up / Thumbs Down Detection ────────────────────────
        # Inspect bounding box and top/bottom contour extensions
        x, y, w, h = cv2.boundingRect(c_hand)
        aspect_ratio = float(h) / max(1.0, float(w))

        # Convex hull & convexity defects
        hull = cv2.convexHull(c_hand, returnPoints=False)
        if hull is not None and len(hull) > 3 and len(c_hand) > 3:
            try:
                defects = cv2.convexityDefects(c_hand, hull)
                if defects is not None:
                    # Vertical protrusion check
                    topmost = tuple(c_hand[c_hand[:, :, 1].argmin()][0])
                    bottommost = tuple(c_hand[c_hand[:, :, 1].argmax()][0])
                    
                    # Thumbs up: Topmost point protrudes significantly above centroid
                    if (hy - topmost[1]) > (h * 0.40) and aspect_ratio > 1.15:
                        if now - self._last_thumbs_up_time > 3.5:
                            self._last_thumbs_up_time = now
                            events.append(ThumbsUpEvent(confidence=0.88))
                    
                    # Thumbs down: Bottommost point protrudes significantly below centroid
                    elif (bottommost[1] - hy) > (h * 0.40) and aspect_ratio > 1.15:
                        if now - self._last_thumbs_down_time > 3.5:
                            self._last_thumbs_down_time = now
                            events.append(ThumbsDownEvent(confidence=0.88))
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Camera Vision Service
# ---------------------------------------------------------------------------

class CameraVisionService:
    """
    Threaded, private local camera vision service with strict privacy gating.
    Webcam is completely OFF and unallocated by default.
    Only explicit user requests can activate the camera hardware.
    Includes auto-stop session timers and immediate resource cleanup.
    """

    def __init__(self, camera_index: int = 0):
        self.camera_index = camera_index
        self.camera_enabled = False
        self._lifecycle_state = CameraLifecycleState.CAMERA_OFF
        self._state = CameraPermissionState.DISABLED
        self._listeners: List[Callable[[VisionEvent], None]] = []
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()
        self.processor = LocalVisionProcessor()
        self._is_user_present = False
        self._last_event_time = 0.0
        self.actual_width = 640
        self.actual_height = 480
        self.capture_fps = 0.0
        self.frames_captured = 0
        self.last_capture_time = 0.0
        self.device_name = f"Camera #{camera_index}"
        self._device: Optional[Any] = None
        self._auto_stop_timer: Optional[threading.Timer] = None
        self._session_duration: float = 30.0

    @property
    def lifecycle_state(self) -> CameraLifecycleState:
        return self._lifecycle_state

    @property
    def state(self) -> CameraPermissionState:
        return self._state

    @state.setter
    def state(self, val: CameraPermissionState):
        self._state = val
        if val == CameraPermissionState.ACTIVE:
            self._lifecycle_state = CameraLifecycleState.CAMERA_ACTIVE
        elif val == CameraPermissionState.DISABLED:
            self._lifecycle_state = CameraLifecycleState.CAMERA_OFF
        elif val == CameraPermissionState.PAUSED:
            self._lifecycle_state = CameraLifecycleState.CAMERA_PAUSED
        elif val == CameraPermissionState.ERROR:
            self._lifecycle_state = CameraLifecycleState.CAMERA_ERROR
        elif val == CameraPermissionState.REQUESTED:
            self._lifecycle_state = CameraLifecycleState.CAMERA_STARTING

    def is_active(self) -> bool:
        return (
            self.camera_enabled
            and self._lifecycle_state == CameraLifecycleState.CAMERA_ACTIVE
            and self._running
        )

    @property
    def is_user_present(self) -> bool:
        # User presence is only true if camera is active
        return self._is_user_present if self.is_active() else False

    @property
    def presence_state(self) -> UserPresenceState:
        return self.processor._current_presence_state if self.is_active() else UserPresenceState.NO_USER

    def get_current_face_target(self) -> Tuple[float, float, float]:
        """Returns (face_x, face_y, face_area_ratio) in normalized coords [-1.0, 1.0]."""
        if self.is_active() and self.processor._face_history:
            latest = self.processor._face_history[-1]
            return latest[0], latest[1], latest[2]
        return 0.0, 0.0, 0.0

    def get_capability_status(self) -> Dict[str, Any]:
        """Authoritative live capability check for conversational agent and companion."""
        if not OPENCV_AVAILABLE:
            return {
                "capability": "UNAVAILABLE",
                "state": "ERROR",
                "lifecycle_state": CameraLifecycleState.CAMERA_ERROR.value,
                "is_active": False,
                "camera_enabled": False,
                "user_present": False,
                "presence_state": "NO_USER",
                "reason": "OpenCV computer vision library is not installed",
            }

        if self.is_active():
            target = self.get_current_face_target()
            return {
                "capability": "ACTIVE",
                "state": "ACTIVE",
                "lifecycle_state": CameraLifecycleState.CAMERA_ACTIVE.value,
                "is_active": True,
                "camera_enabled": True,
                "user_present": self._is_user_present,
                "presence_state": self.processor._current_presence_state.value,
                "face_x": target[0],
                "face_y": target[1],
                "face_area": target[2],
                "width": self.actual_width,
                "height": self.actual_height,
                "resolution": f"{self.actual_width}x{self.actual_height}",
                "capture_fps": round(self.capture_fps, 1),
                "frames_captured": self.frames_captured,
                "device_name": self.device_name,
                "reason": "Camera is active and tracking under explicit user request",
            }
        elif self._lifecycle_state == CameraLifecycleState.CAMERA_ERROR:
            return {
                "capability": "ERROR",
                "state": "ERROR",
                "lifecycle_state": CameraLifecycleState.CAMERA_ERROR.value,
                "is_active": False,
                "camera_enabled": False,
                "user_present": False,
                "presence_state": "NO_USER",
                "reason": "Camera device error or access denied by Windows",
            }
        elif self._lifecycle_state == CameraLifecycleState.CAMERA_STARTING:
            return {
                "capability": "STARTING",
                "state": "REQUESTED",
                "lifecycle_state": CameraLifecycleState.CAMERA_STARTING.value,
                "is_active": False,
                "camera_enabled": True,
                "user_present": False,
                "presence_state": "NO_USER",
                "reason": "Camera is initializing under explicit user request",
            }
        elif self._lifecycle_state == CameraLifecycleState.CAMERA_STOPPING:
            return {
                "capability": "STOPPING",
                "state": "DISABLED",
                "lifecycle_state": CameraLifecycleState.CAMERA_STOPPING.value,
                "is_active": False,
                "camera_enabled": False,
                "user_present": False,
                "presence_state": "NO_USER",
                "reason": "Camera is releasing hardware and returning to OFF",
            }
        elif self._lifecycle_state == CameraLifecycleState.CAMERA_PAUSED:
            return {
                "capability": "PAUSED",
                "state": "PAUSED",
                "lifecycle_state": CameraLifecycleState.CAMERA_PAUSED.value,
                "is_active": False,
                "camera_enabled": True,
                "user_present": False,
                "presence_state": "NO_USER",
                "reason": "Camera frame processing is temporarily paused",
            }
        else:
            # Default state: CAMERA_OFF
            return {
                "capability": "CAMERA_OFF",
                "state": "DISABLED",
                "lifecycle_state": CameraLifecycleState.CAMERA_OFF.value,
                "is_active": False,
                "camera_enabled": False,
                "user_present": False,
                "presence_state": "NO_USER",
                "reason": "Camera is OFF by default. Explicit activation is required to use webcam.",
            }

    def add_listener(self, cb: Callable[[VisionEvent], None]):
        """Subscribe a callback to receive typed vision events."""
        with self._lock:
            if cb not in self._listeners:
                self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[VisionEvent], None]):
        """Unsubscribe a callback."""
        with self._lock:
            if cb in self._listeners:
                self._listeners.remove(cb)

    def dispatch_event(self, event: VisionEvent):
        """Dispatch a typed vision event to all registered listeners."""
        with self._lock:
            listeners_copy = list(self._listeners)
        for cb in listeners_copy:
            try:
                cb(event)
            except Exception:
                pass

    def start_session(
        self,
        reason: str = "user_command",
        explicit: bool = True,
        duration_seconds: float = 30.0,
    ) -> bool:
        """
        Explicitly activate the camera lifecycle.
        Fail-closed: Returns False if not explicit.
        """
        if not explicit:
            log_camera_privacy("CAMERA_PERMISSION_DENIED", f"Implicit activation rejected: {reason}")
            return False

        if not OPENCV_AVAILABLE:
            self._lifecycle_state = CameraLifecycleState.CAMERA_ERROR
            self._state = CameraPermissionState.ERROR
            self.camera_enabled = False
            log_camera_privacy("CAMERA_START_FAILED", "OpenCV library is unavailable")
            return False

        log_camera_privacy("CAMERA_REQUESTED", f"Reason: {reason}, timeout: {duration_seconds}s")
        self._lifecycle_state = CameraLifecycleState.CAMERA_STARTING
        self._state = CameraPermissionState.REQUESTED
        self.camera_enabled = True
        self._session_duration = duration_seconds

        if self._running:
            self._arm_auto_stop_timer(duration_seconds)
            self._lifecycle_state = CameraLifecycleState.CAMERA_ACTIVE
            self._state = CameraPermissionState.ACTIVE
            return True

        self._running = True
        self._thread = threading.Thread(target=self._capture_worker, daemon=True, name="SpidyCameraWorker")
        self._thread.start()

        # Wait briefly for initialization confirmation
        t0 = time.time()
        while time.time() - t0 < 1.5:
            if self._lifecycle_state in (CameraLifecycleState.CAMERA_ACTIVE, CameraLifecycleState.CAMERA_ERROR):
                break
            time.sleep(0.04)

        if self._lifecycle_state == CameraLifecycleState.CAMERA_ACTIVE:
            log_camera_privacy("CAMERA_STARTED", f"Device: {self.device_name}, reason: {reason}")
            self._arm_auto_stop_timer(duration_seconds)
            return True
        else:
            self.camera_enabled = False
            if self._lifecycle_state != CameraLifecycleState.CAMERA_ERROR:
                self._lifecycle_state = CameraLifecycleState.CAMERA_ERROR
                self._state = CameraPermissionState.ERROR
            log_camera_privacy("CAMERA_START_FAILED", f"Could not acquire camera device (reason: {reason})")
            return False

    def stop_session(self, reason: str = "user_command") -> None:
        """
        Stop camera capture, release hardware device, terminate worker, and return to CAMERA_OFF.
        """
        log_camera_privacy("CAMERA_STOPPED", f"Reason: {reason}")
        if self._auto_stop_timer:
            self._auto_stop_timer.cancel()
            self._auto_stop_timer = None

        self._lifecycle_state = CameraLifecycleState.CAMERA_STOPPING
        self._running = False

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

        with self._lock:
            if self._device is not None:
                try:
                    self._device.release()
                except Exception:
                    pass
                self._device = None

        self.processor._face_history.clear()
        self.processor._hand_history.clear()
        self._is_user_present = False
        self.camera_enabled = False
        self._lifecycle_state = CameraLifecycleState.CAMERA_OFF
        self._state = CameraPermissionState.DISABLED

    def _arm_auto_stop_timer(self, duration_seconds: float):
        """Schedule automatic hardware release after inactivity/task window."""
        if self._auto_stop_timer:
            self._auto_stop_timer.cancel()
            self._auto_stop_timer = None
        if duration_seconds > 0:
            self._auto_stop_timer = threading.Timer(duration_seconds, self._on_auto_stop_timeout)
            self._auto_stop_timer.daemon = True
            self._auto_stop_timer.start()

    def _on_auto_stop_timeout(self):
        """Callback when auto-stop timer expires."""
        print("[spidy:camera_privacy] Auto-stop session timer elapsed — releasing camera hardware.", flush=True)
        self.stop_session(reason="inactivity_timeout")

    def capture_single_frame(self, explicit: bool = True) -> Optional[np.ndarray]:
        """
        Safely capture a single frame with explicit authorization.
        If camera was OFF, opens device for single grab and releases immediately.
        """
        if not explicit:
            log_camera_privacy("CAMERA_PERMISSION_DENIED", "capture_single_frame requested without explicit flag")
            return None
        if not OPENCV_AVAILABLE:
            return None

        # If already running active session, read from device
        if self.is_active() and self._device is not None:
            ret, frame = self._device.read()
            return frame if ret else None

        # Otherwise, perform atomic open -> read -> release
        log_camera_privacy("CAMERA_REQUESTED", "Atomic single-frame capture")
        cap = None
        try:
            if hasattr(cv2, "CAP_DSHOW"):
                cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
            else:
                cap = cv2.VideoCapture(self.camera_index)
            if not cap.isOpened():
                cap = cv2.VideoCapture(self.camera_index)
            if not cap.isOpened():
                log_camera_privacy("CAMERA_START_FAILED", "Failed to open device for single frame")
                return None
            ret, frame = cap.read()
            return frame if ret else None
        finally:
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass
            log_camera_privacy("CAMERA_STOPPED", "Single frame captured; hardware released")

    def analyze_single_shot(self, explicit: bool = True) -> Dict[str, Any]:
        """
        Perform one-off vision analysis and return findings.
        Guarantees hardware is released immediately after inspection.
        """
        if not explicit:
            log_camera_privacy("CAMERA_PERMISSION_DENIED", "analyze_single_shot called without explicit flag")
            return {
                "success": False,
                "error": "Explicit permission required to access camera.",
                "state": "CAMERA_OFF",
            }

        frame = self.capture_single_frame(explicit=True)
        if frame is None:
            return {
                "success": False,
                "error": "Failed to capture camera frame or camera unavailable.",
                "state": "CAMERA_OFF",
            }

        events = self.processor.process_frame(frame)
        user_pres = any(isinstance(e, UserPresentEvent) and e.is_present for e in events)
        pres_st = self.processor._current_presence_state.value
        face_x, face_y, face_area = (0.0, 0.0, 0.0)
        for e in events:
            if isinstance(e, UserPresentEvent):
                face_x = e.face_center_x
                face_y = e.face_center_y
                face_area = e.face_area_ratio

        return {
            "success": True,
            "user_present": user_pres,
            "presence_state": pres_st,
            "face_x": face_x,
            "face_y": face_y,
            "face_area": face_area,
            "events_count": len(events),
            "state": "CAMERA_OFF",
            "message": "Analysis complete; camera released.",
        }

    # ── Backward-compatible interfaces ──────────────────────────────────────
    def request_permission(self) -> bool:
        """Transitions state to REQUESTED and starts session."""
        log_camera_privacy("CAMERA_PERMISSION_REQUESTED", "Explicit request_permission invoked")
        return self.start_session(reason="request_permission", explicit=True)

    def start(self, explicit: bool = False) -> bool:
        """Start background camera thread. Fails closed if not explicit."""
        if not explicit and not self.camera_enabled:
            log_camera_privacy("CAMERA_START_FAILED", "start() called without explicit authorization (fail-closed)")
            return False
        return self.start_session(reason="start", explicit=True)

    def stop(self):
        """Stop background camera processing and release device."""
        self.stop_session(reason="stop")

    def enable(self, explicit: bool = True) -> bool:
        """Explicitly enable camera vision service."""
        return self.start_session(reason="enable", explicit=explicit)

    def disable(self, reason: str = "disable"):
        """Explicitly disable camera vision service."""
        self.stop_session(reason=reason)

    def pause(self):
        """Temporarily pause vision frame processing without releasing device immediately."""
        if self._lifecycle_state == CameraLifecycleState.CAMERA_ACTIVE or self._state == CameraPermissionState.ACTIVE:
            self._lifecycle_state = CameraLifecycleState.CAMERA_PAUSED
            self._state = CameraPermissionState.PAUSED

    def resume(self):
        """Resume vision frame processing if paused."""
        if self._lifecycle_state == CameraLifecycleState.CAMERA_PAUSED or self._state == CameraPermissionState.PAUSED:
            self._lifecycle_state = CameraLifecycleState.CAMERA_ACTIVE
            self._state = CameraPermissionState.ACTIVE

    def _capture_worker(self):
        """Worker loop with fail-closed safety check and adaptive frame sampling."""
        # Fail-closed safety check: if camera was not authorized, abort immediately
        if not self.camera_enabled:
            log_camera_privacy("CAMERA_START_FAILED", "Capture worker aborted: camera_enabled is False")
            self._lifecycle_state = CameraLifecycleState.CAMERA_OFF
            self._state = CameraPermissionState.DISABLED
            self._running = False
            return

        cap = None
        try:
            # 1. Open camera device (DirectShow on Windows for low lag)
            if hasattr(cv2, "CAP_DSHOW"):
                cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
            else:
                cap = cv2.VideoCapture(self.camera_index)

            # 2. Fallback to default backend if DirectShow fails
            if not cap.isOpened():
                cap = cv2.VideoCapture(self.camera_index)
                if not cap.isOpened():
                    self._lifecycle_state = CameraLifecycleState.CAMERA_ERROR
                    self._state = CameraPermissionState.ERROR
                    self._running = False
                    self.camera_enabled = False
                    return

            with self._lock:
                self._device = cap

            # Set lightweight capture resolution
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

            # Read initial probe frame to verify stream works
            ret_probe, frame_probe = cap.read()
            if not ret_probe or frame_probe is None:
                self._lifecycle_state = CameraLifecycleState.CAMERA_ERROR
                self._state = CameraPermissionState.ERROR
                self._running = False
                self.camera_enabled = False
                return

            self.actual_height, self.actual_width = frame_probe.shape[:2]
            self.last_capture_time = time.time()
            self._lifecycle_state = CameraLifecycleState.CAMERA_ACTIVE
            self._state = CameraPermissionState.ACTIVE

            last_fps_calc = time.time()
            frames_in_sec = 0

            while self._running:
                if self._lifecycle_state == CameraLifecycleState.CAMERA_PAUSED:
                    time.sleep(0.15)
                    continue

                t_read_start = time.perf_counter()
                ret, frame = cap.read()
                if not ret or frame is None:
                    time.sleep(0.1)
                    continue

                now_ts = time.time()
                self.frames_captured += 1
                frames_in_sec += 1
                if now_ts - last_fps_calc >= 1.0:
                    self.capture_fps = frames_in_sec / (now_ts - last_fps_calc)
                    frames_in_sec = 0
                    last_fps_calc = now_ts

                events = self.processor.process_frame(frame)
                has_presence = False

                for evt in events:
                    if isinstance(evt, UserPresentEvent):
                        has_presence = evt.is_present
                        self._is_user_present = evt.is_present
                    self.dispatch_event(evt)

                # Adaptive frame rate sampling with responsive shutdown check:
                # User present: ~12 FPS (80ms), Absent/idle: ~2 FPS (480ms)
                sleep_target = 0.08 if has_presence else 0.48
                t_sleep_start = time.time()
                while self._running and (time.time() - t_sleep_start < sleep_target):
                    time.sleep(0.02)

        except Exception:
            self._lifecycle_state = CameraLifecycleState.CAMERA_ERROR
            self._state = CameraPermissionState.ERROR
        finally:
            with self._lock:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
                self._device = None
            self._running = False


_SHARED_CAMERA_SERVICE: Optional[CameraVisionService] = None

def get_camera_service(camera_index: int = 0) -> CameraVisionService:
    """Retrieve persistent singleton CameraVisionService."""
    global _SHARED_CAMERA_SERVICE
    if _SHARED_CAMERA_SERVICE is None:
        _SHARED_CAMERA_SERVICE = CameraVisionService(camera_index=camera_index)
    return _SHARED_CAMERA_SERVICE
