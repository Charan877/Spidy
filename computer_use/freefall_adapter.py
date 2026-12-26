"""SPIDY Stage 3B — Isolated Freefall Protocol Bridge Foundation.

Implements a SPIDY-owned loopback WebSocket server speaking Freefall's v1 wire
contract (`/v1/session`, JSON Envelope, and `>BdI` binary frame header) without
importing Freefall's MCP/audio/LLM modules or injecting live desktop input.
"""

from __future__ import annotations

import asyncio
import json
import math
import secrets
import struct
import time
import uuid
from dataclasses import asdict, dataclass, field
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image
from websockets.asyncio.server import Server, ServerConnection, serve as ws_serve
from websockets.exceptions import ConnectionClosed

SESSION_PATH = "/v1/session"
BINARY_HEADER = struct.Struct(">BdI")  # (kind: uint8, ts: float64, seq: uint32)
ALLOWED_MODES = {"dry-run", "background", "guide"}  # Drive mode strictly disabled in Stage 3B

_ROLE_DEFAULT_PATTERNS: Dict[str, List[str]] = {
    "button": ["Invoke"],
    "checkbox": ["Toggle"],
    "toggle": ["Toggle"],
    "radiobutton": ["SelectionItem"],
    "listitem": ["SelectionItem"],
    "tabitem": ["SelectionItem"],
    "combobox": ["SelectionItem", "ExpandCollapse"],
    "menuitem": ["Invoke", "ExpandCollapse"],
    "edit": ["Value", "SetFocus"],
    "textbox": ["Value", "SetFocus"],
    "textfield": ["Value", "SetFocus"],
    "document": ["Value", "Text", "SetFocus"],
}


def normalize_ax_element(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Normalize a Freefall AxElement dict into SPIDY's UIA element format."""
    if not isinstance(raw, dict):
        return None
    role = str(raw.get("role") or raw.get("control_type") or "").strip()
    name = str(raw.get("title") or raw.get("name") or raw.get("label") or raw.get("placeholder") or "").strip()
    auto_id = str(raw.get("id") or raw.get("automation_id") or "").strip()
    role_low = role.lower()
    ident_low = f"{name} {auto_id}".lower()

    is_password = (
        bool(raw.get("is_password"))
        or role_low in ("securetext", "password", "passwordbox")
        or any(tok in ident_low for tok in ("password", "passcode", "pin code", "secret"))
    )

    if "bounding_rect" in raw and isinstance(raw["bounding_rect"], (list, tuple)) and len(raw["bounding_rect"]) == 4:
        rx, ry, rw, rh = [int(v) for v in raw["bounding_rect"]]
    else:
        rx = int(raw.get("x", 0))
        ry = int(raw.get("y", 0))
        rw = int(raw.get("w", 0))
        rh = int(raw.get("h", 0))

    enabled = True if raw.get("enabled") is None else bool(raw.get("enabled"))
    visible = bool(raw.get("visible")) if "visible" in raw else (rw > 0 and rh > 0)

    raw_patterns = raw.get("patterns")
    if isinstance(raw_patterns, list):
        patterns = [str(p) for p in raw_patterns if isinstance(p, str)]
    else:
        patterns = list(_ROLE_DEFAULT_PATTERNS.get(role_low, []))

    out: Dict[str, Any] = {
        "name": name,
        "automation_id": auto_id,
        "control_type": role,
        "bounding_rect": [rx, ry, rw, rh],
        "enabled": enabled,
        "visible": visible,
        "patterns": patterns,
        "is_password": is_password,
        # Never expose password values
        "value": None if is_password else raw.get("value"),
    }
    if raw.get("n") is not None:
        out["n"] = int(raw["n"])
    if isinstance(raw.get("children"), list):
        out["children"] = [c for c in (normalize_ax_element(ch) for ch in raw["children"]) if c is not None]
    return out


@dataclass
class FreefallFrame:
    """Validated JPEG frame received over the Freefall binary channel."""

    seq: int
    ts: float
    width: int
    height: int
    jpeg_bytes: bytes
    meta: Dict[str, Any] = field(default_factory=dict)
    received_at: float = field(default_factory=time.time)


@dataclass
class FreefallSessionInfo:
    """Metadata negotiated during Freefall `session.create` handshake."""

    session_id: str
    client: str
    mode: str
    platform: Optional[str]
    displays: List[Dict[str, Any]]
    capabilities: List[str]
    target_app: Optional[str] = None
    connected_at: float = field(default_factory=time.time)


class FreefallProtocolError(ValueError):
    """Raised when an incoming Freefall message violates the v1 wire contract."""


class FreefallProtocolBridge:
    """Loopback-only (`127.0.0.1`) WebSocket bridge speaking Freefall's v1 protocol."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        handshake_timeout_sec: float = 10.0,
        require_token: bool = True,
    ):
        if host != "127.0.0.1":
            raise ValueError("FreefallProtocolBridge must bind exclusively to 127.0.0.1.")
        self.host = host
        self.requested_port = int(port)
        self.handshake_timeout_sec = float(handshake_timeout_sec)
        self.require_token = require_token
        self._session_token: Optional[str] = secrets.token_urlsafe(24) if require_token else None

        self._server: Optional[Server] = None
        self._active_ws: Optional[ServerConnection] = None
        self._session: Optional[FreefallSessionInfo] = None
        self._running: bool = False

        self._frames: List[FreefallFrame] = []
        self._max_frames: int = 8
        self._last_frame_seq: int = -1
        self._latest_ax_elements: List[Dict[str, Any]] = []
        self._latest_ax_table: Optional[str] = None
        self._latest_client_state: Dict[str, Any] = {}
        self._pending_commands: Dict[str, asyncio.Future] = {}
        self._pending_captures: Dict[str, asyncio.Future] = {}
        self._nacks: List[Dict[str, Any]] = []
        self._confirm_replies: List[Dict[str, Any]] = []
        self._takeover_active: bool = False
        self._dispatched_commands: set[str] = set()

    @property
    def port(self) -> Optional[int]:
        if self._server is None or not self._server.sockets:
            return None
        return int(self._server.sockets[0].getsockname()[1])

    @property
    def ws_url(self) -> Optional[str]:
        p = self.port
        return f"ws://{self.host}:{p}{SESSION_PATH}" if p is not None else None

    @property
    def is_connected(self) -> bool:
        return self._active_ws is not None and self._session is not None

    @property
    def session_token(self) -> Optional[str]:
        return self._session_token

    @property
    def session_info(self) -> Optional[FreefallSessionInfo]:
        return self._session

    @property
    def latest_frame(self) -> Optional[FreefallFrame]:
        return self._frames[-1] if self._frames else None

    @property
    def latest_ax_elements(self) -> List[Dict[str, Any]]:
        return list(self._latest_ax_elements)

    def health(self) -> Dict[str, Any]:
        last_cap = self._frames[-1].received_at if self._frames else None
        caps = list(self._session.capabilities) if self._session else []
        return {
            "running": self._running,
            "host": self.host,
            "port": self.port,
            "connected": self.is_connected,
            "session_id": self._session.session_id if self._session else None,
            "mode": self._session.mode if self._session else None,
            "capture_available": self.is_connected,
            "uia_available": self.is_connected and ("ax.query" in caps or "ax.elements" in caps),
            "last_capture_at": last_cap,
            "pending_commands": len(self._pending_commands),
            "pending_captures": len(self._pending_captures),
            "takeover_active": self._takeover_active,
            "frame_count": len(self._frames),
            "last_frame_seq": self._last_frame_seq if self._last_frame_seq >= 0 else None,
        }

    async def start(self) -> int:
        """Start the loopback WebSocket server on 127.0.0.1 and return bound port."""
        if self._running and self.port is not None:
            return self.port
        self._server = await ws_serve(self._handle_connection, self.host, self.requested_port)
        self._running = True
        return int(self.port)

    async def stop(self) -> None:
        """Gracefully close active session, fail pending commands, and shut down server."""
        self._running = False
        self._fail_pending_commands("Bridge shutting down")
        self._fail_pending_captures("Bridge shutting down")
        ws = self._active_ws
        self._active_ws = None
        self._session = None
        if ws is not None:
            try:
                await ws.close(1001, "Bridge shutdown")
            except Exception:
                pass
        if self._server is not None:
            self._server.close()
            try:
                await self._server.wait_closed()
            except Exception:
                pass
            self._server = None

    def _fail_pending_commands(self, reason: str, *, disconnect_unknown: bool = False) -> None:
        for cmd_id, fut in list(self._pending_commands.items()):
            if not fut.done():
                was_dispatched = cmd_id in self._dispatched_commands
                if disconnect_unknown and was_dispatched:
                    fut.set_result({
                        "cmd_id": cmd_id,
                        "ok": False,
                        "executed": False,
                        "verified": False,
                        "outcome": "unknown",
                        "error": f"{reason}; command outcome is unknown.",
                    })
                else:
                    fut.set_result({
                        "cmd_id": cmd_id,
                        "ok": False,
                        "executed": False,
                        "verified": False,
                        "outcome": "cancelled" if "cancel" in reason.lower() else "failed",
                        "error": reason,
                    })
        self._pending_commands.clear()
        self._dispatched_commands.clear()

    def _fail_pending_captures(self, reason: str) -> None:
        for qid, fut in list(self._pending_captures.items()):
            if not fut.done():
                fut.set_result({"ok": False, "query_id": qid, "error": reason})
        self._pending_captures.clear()

    @staticmethod
    def _make_envelope(kind: str, session_id: Optional[str], data: Dict[str, Any], msg_id: Optional[str] = None) -> str:
        payload = {
            "type": kind,
            "id": msg_id or f"evt_{uuid.uuid4().hex[:12]}",
            "session": session_id,
            "ts": time.time(),
            "data": data,
        }
        return json.dumps(payload, allow_nan=False)

    async def _emit(self, ws: ServerConnection, kind: str, data: Dict[str, Any], session_id: Optional[str] = None) -> None:
        raw = self._make_envelope(kind, session_id or (self._session.session_id if self._session else None), data)
        await ws.send(raw)

    def _validate_session_create(self, envelope: Any) -> FreefallSessionInfo:
        if not isinstance(envelope, dict) or envelope.get("type") != "session.create":
            raise FreefallProtocolError("First message must be a 'session.create' envelope.")
        data = envelope.get("data")
        if not isinstance(data, dict):
            raise FreefallProtocolError("session.create 'data' must be an object.")

        if self.require_token and data.get("token") != self._session_token:
            raise FreefallProtocolError("Invalid or missing bridge authentication token.")

        client_name = str(data.get("client") or "").strip()
        if not client_name:
            raise FreefallProtocolError("session.create missing 'client' name.")

        mode = str(data.get("mode") or "dry-run").strip()
        if mode == "drive" or data.get("drive_consent") is True:
            raise FreefallProtocolError("Drive mode is disabled in Stage 3B bridge.")
        if mode not in ALLOWED_MODES:
            raise FreefallProtocolError(f"Unsupported mode '{mode}'.")

        displays = data.get("displays", [])
        modes = data.get("modes", [])
        if not isinstance(displays, list) or not isinstance(modes, list):
            raise FreefallProtocolError("Invalid displays or modes list.")
        if displays:
            d0 = displays[0]
            if not isinstance(d0, dict) or type(d0.get("id")) is not int or not (0 <= d0["id"] <= 0xFFFFFFFF):
                raise FreefallProtocolError("Invalid primary display descriptor.")

        caps = [c for c in (data.get("capabilities") or []) if isinstance(c, str)]
        return FreefallSessionInfo(
            session_id=f"ff_{uuid.uuid4().hex[:12]}",
            client=client_name,
            mode=mode,
            platform=data.get("platform"),
            displays=displays,
            capabilities=caps,
            target_app=data.get("target_app"),
        )

    def _handle_binary_frame(self, msg: bytes) -> None:
        if len(msg) < BINARY_HEADER.size:
            raise FreefallProtocolError("Binary frame shorter than 13-byte header.")
        kind, ts, seq = BINARY_HEADER.unpack_from(msg)
        if not math.isfinite(ts) or ts < 0:
            raise FreefallProtocolError("Invalid binary frame timestamp.")
        payload = msg[BINARY_HEADER.size:]
        if kind != 1:
            raise FreefallProtocolError(f"Unsupported binary frame kind {kind} (expected 1=JPEG).")
        if self._last_frame_seq >= 0 and seq <= self._last_frame_seq:
            raise FreefallProtocolError(f"Non-monotonic frame sequence {seq} <= {self._last_frame_seq}.")

        try:
            with Image.open(BytesIO(payload), formats=["JPEG"]) as im:
                if im.width * im.height > 16_000_000:
                    raise FreefallProtocolError("JPEG frame exceeds 16MP limit.")
                im.load()
                w, h = im.size
        except FreefallProtocolError:
            raise
        except Exception as exc:
            raise FreefallProtocolError(f"Invalid JPEG payload: {exc}") from exc

        self._last_frame_seq = seq
        self._frames.append(FreefallFrame(seq=seq, ts=ts, width=w, height=h, jpeg_bytes=bytes(payload)))
        if len(self._frames) > self._max_frames:
            self._frames.pop(0)

    def _handle_json_message(self, raw: str) -> None:
        try:
            event = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise FreefallProtocolError(f"Malformed JSON: {exc}") from exc
        if not isinstance(event, dict) or not isinstance(event.get("type"), str) or not isinstance(event.get("data"), dict):
            raise FreefallProtocolError("Envelope must contain string 'type' and dict 'data'.")

        ev_type = event["type"]
        data = event["data"]

        if ev_type == "media.frame.meta":
            seq = data.get("seq")
            if type(seq) is not int:
                raise FreefallProtocolError("media.frame.meta requires integer 'seq'.")
            for frame in reversed(self._frames):
                if frame.seq == seq:
                    for key in ("width", "height", "display", "scale", "changed_rect", "region", "windows", "captured"):
                        if key in data:
                            frame.meta[key] = data[key]
                    break
        elif ev_type in ("ax.elements", "ax.result"):
            elems = data.get("elements")
            if isinstance(elems, list):
                self._latest_ax_elements = list(elems)
            if ev_type == "ax.elements" and data.get("table"):
                self._latest_ax_table = str(data["table"])
            if ev_type == "ax.result":
                qid = str(data.get("query_id") or "")
                fut = self._pending_captures.pop(qid, None)
                if fut is not None and not fut.done():
                    fut.set_result(dict(data))
        elif ev_type == "client.state":
            self._latest_client_state = dict(data)
        elif ev_type == "computer.command.results":
            results = data.get("results")
            if not isinstance(results, list):
                raise FreefallProtocolError("computer.command.results requires 'results' list.")
            for item in results:
                if not isinstance(item, dict) or "cmd_id" not in item:
                    continue
                cid = str(item["cmd_id"])
                fut = self._pending_commands.pop(cid, None)
                if fut is not None and not fut.done():
                    ok_exec = bool(item.get("ok", False))
                    # Execution over the wire never implies independent verification on its own
                    fut.set_result({
                        "cmd_id": cid,
                        "ok": ok_exec,
                        "executed": ok_exec,
                        "verified": False,
                        "at": item.get("at"),
                        "error": item.get("error"),
                        "observed": item.get("observed"),
                    })
        elif ev_type == "computer.input.nack":
            self._nacks.append(dict(data))
            self._takeover_active = True
            for cid in data.get("cmd_ids") or []:
                self._dispatched_commands.discard(str(cid))
                fut = self._pending_commands.pop(str(cid), None)
                if fut is not None and not fut.done():
                    fut.set_result({
                        "cmd_id": str(cid),
                        "ok": False,
                        "executed": False,
                        "verified": False,
                        "cancelled": True,
                        "outcome": "cancelled",
                        "takeover": True,
                        "nack_scope": data.get("scope"),
                        "error": f"Input aborted ({data.get('scope', 'nack')}).",
                    })
        elif ev_type == "confirm.reply":
            self._confirm_replies.append(dict(data))

    async def _handle_connection(self, ws: ServerConnection) -> None:
        req_path = getattr(getattr(ws, "request", None), "path", None)
        if req_path != SESSION_PATH:
            await ws.close(1008, "expected /v1/session")
            return

        if self._active_ws is not None:
            await ws.close(1008, "single active session already connected")
            return

        self._active_ws = ws
        try:
            raw_hello = await asyncio.wait_for(ws.recv(), timeout=self.handshake_timeout_sec)
            if not isinstance(raw_hello, str):
                raise FreefallProtocolError("Handshake must be JSON text.")
            hello_env = json.loads(raw_hello)
            session_info = self._validate_session_create(hello_env)
            self._session = session_info
            await self._emit(
                ws,
                "session.created",
                {
                    "session": session_info.session_id,
                    "brain": "spidy-bridge/1.0",
                    "session_id": session_info.session_id,
                    "mode": session_info.mode,
                    "capabilities": session_info.capabilities,
                },
                session_id=session_info.session_id,
            )

            async for msg in ws:
                try:
                    if isinstance(msg, bytes):
                        self._handle_binary_frame(msg)
                    else:
                        self._handle_json_message(msg)
                except FreefallProtocolError as proto_err:
                    await self._emit(ws, "error", {"code": "protocol_error", "message": str(proto_err)})
        except (asyncio.TimeoutError, json.JSONDecodeError, FreefallProtocolError) as err:
            try:
                await self._emit(ws, "error", {"code": "handshake_error", "message": str(err)})
            except Exception:
                pass
            try:
                await ws.close(1008, str(err)[:120])
            except Exception:
                pass
        except ConnectionClosed:
            pass
        finally:
            if self._active_ws is ws:
                self._active_ws = None
                self._session = None
                self._fail_pending_commands("Client disconnected", disconnect_unknown=True)
                self._fail_pending_captures("Client disconnected")

    @property
    def takeover_active(self) -> bool:
        return self._takeover_active

    def clear_takeover(self) -> None:
        self._takeover_active = False

    async def cancel_active_operations(self, reason: str = "Cancelled by user") -> Dict[str, Any]:
        """Cancel queued/pending commands and instruct worker to release held inputs."""
        self._takeover_active = True
        released_sent = False
        if self.is_connected and self._active_ws is not None:
            try:
                await self._emit(self._active_ws, "computer.label.updated", {"label": "Paused", "detail": reason})
                released_sent = True
            except Exception:
                released_sent = False
        self._fail_pending_commands(reason)
        self._fail_pending_captures(reason)
        return {"cancelled": True, "released_inputs_notified": released_sent, "reason": reason}

    async def send_command_batch(
        self,
        commands: List[Dict[str, Any]],
        timeout_sec: float = 5.0,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> Dict[str, Any]:
        """Dispatch structured `computer.commands` and await `computer.command.results` (never auto-verifies)."""
        if self._takeover_active:
            return {"ok": False, "executed": False, "verified": False, "cancelled": True, "outcome": "cancelled", "error": "Blocked: user takeover or cancellation active."}
        if cancel_event is not None and cancel_event.is_set():
            return {"ok": False, "executed": False, "verified": False, "cancelled": True, "outcome": "cancelled", "error": "Cancelled before dispatch."}
        if not self.is_connected or self._active_ws is None or self._session is None:
            return {"ok": False, "executed": False, "verified": False, "outcome": "failed", "error": "No active computer control worker connected."}
        if self._session.mode == "drive":
            return {"ok": False, "executed": False, "verified": False, "outcome": "failed", "error": "Drive mode is disabled."}

        cmd_id = f"cmd_{uuid.uuid4().hex[:10]}"
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._pending_commands[cmd_id] = fut
        self._dispatched_commands.add(cmd_id)

        wire_cmds: List[Dict[str, Any]] = []
        for idx, cmd in enumerate(commands):
            if isinstance(cmd, dict) and "line" in cmd:
                entry = dict(cmd)
                entry.setdefault("cmd_id", cmd_id if idx == 0 else f"{cmd_id}_{idx}")
            else:
                # Backward-compatible translation for structured fake-client dicts
                kind = str(cmd.get("kind", "wait")) if isinstance(cmd, dict) else "wait"
                line = f"{kind} {cmd.get('ms', 0)}".strip() if kind == "wait" else json.dumps(cmd)
                entry = {"cmd_id": cmd_id if idx == 0 else f"{cmd_id}_{idx}", "line": line}
            wire_cmds.append(entry)

        await self._emit(
            self._active_ws,
            "computer.commands",
            {"cmds": wire_cmds},
        )

        wait_tasks = [fut]
        cancel_task = asyncio.create_task(cancel_event.wait()) if cancel_event is not None else None
        if cancel_task is not None:
            wait_tasks.append(cancel_task)

        try:
            done, pending = await asyncio.wait(wait_tasks, timeout=timeout_sec, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            if cancel_task is not None and cancel_task in done:
                self._pending_commands.pop(cmd_id, None)
                self._dispatched_commands.discard(cmd_id)
                try:
                    await self._emit(self._active_ws, "computer.label.updated", {"label": "Paused", "detail": "Cancelled by caller"})
                except Exception:
                    pass
                return {"cmd_id": cmd_id, "ok": False, "executed": False, "verified": False, "cancelled": True, "outcome": "cancelled", "error": "Cancelled by caller."}
            if fut in done:
                self._dispatched_commands.discard(cmd_id)
                return fut.result()
            self._pending_commands.pop(cmd_id, None)
            self._dispatched_commands.discard(cmd_id)
            return {"cmd_id": cmd_id, "ok": False, "executed": False, "verified": False, "outcome": "unknown", "error": f"Command timed out after {timeout_sec}s; outcome unknown."}
        except Exception as exc:
            self._pending_commands.pop(cmd_id, None)
            return {"cmd_id": cmd_id, "ok": False, "executed": False, "verified": False, "error": str(exc)}

    async def request_capture(
        self,
        timeout_sec: float = 3.0,
        cancel_event: Optional[asyncio.Event] = None,
        max_frame_age_sec: float = 2.0,
        app: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Request an on-demand screen capture frame and correlate it to query_id.

        Never substitutes a previously cached frame when capture fails, times out,
        is cancelled, or yields a stale/malformed frame.
        """
        if cancel_event is not None and cancel_event.is_set():
            return {"ok": False, "cancelled": True, "error": "Capture cancelled before dispatch."}
        if not self.is_connected or self._active_ws is None or self._session is None:
            return {"ok": False, "error": "Computer control worker is not connected."}

        query_id = f"cap_{uuid.uuid4().hex[:10]}"
        min_seq = self._last_frame_seq
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._pending_captures[query_id] = fut

        payload: Dict[str, Any] = {"query_id": query_id}
        if app is not None:
            payload["app"] = app

        try:
            await self._emit(self._active_ws, "ax.query", payload)
        except Exception as exc:
            self._pending_captures.pop(query_id, None)
            return {"ok": False, "query_id": query_id, "error": f"Capture request failed: {exc}"}

        wait_tasks = [fut]
        cancel_task = asyncio.create_task(cancel_event.wait()) if cancel_event is not None else None
        if cancel_task is not None:
            wait_tasks.append(cancel_task)

        try:
            done, pending = await asyncio.wait(wait_tasks, timeout=timeout_sec, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            if cancel_task is not None and cancel_task in done:
                self._pending_captures.pop(query_id, None)
                return {"ok": False, "query_id": query_id, "cancelled": True, "error": "Capture cancelled by caller."}
            if fut not in done:
                self._pending_captures.pop(query_id, None)
                return {"ok": False, "query_id": query_id, "error": f"Capture timed out after {timeout_sec}s."}

            res = fut.result()
            if isinstance(res, dict) and res.get("ok") is False:
                return res

            frame = self.latest_frame
            if frame is None or frame.seq <= min_seq or not res.get("frame"):
                return {
                    "ok": False,
                    "query_id": query_id,
                    "error": "No fresh screen frame was captured for this request.",
                }
            age = time.time() - frame.received_at
            if max_frame_age_sec <= 0 or age < 0 or age > max_frame_age_sec:
                return {
                    "ok": False,
                    "query_id": query_id,
                    "error": f"Captured frame is stale ({age:.2f}s > {max_frame_age_sec}s).",
                }
            if frame.width <= 0 or frame.height <= 0 or not frame.jpeg_bytes:
                return {"ok": False, "query_id": query_id, "error": "Captured frame is empty or invalid."}

            return {
                "ok": True,
                "query_id": query_id,
                "image_bytes": frame.jpeg_bytes,
                "image_format": "jpeg",
                "width": frame.width,
                "height": frame.height,
                "display": frame.meta.get("display"),
                "scale": frame.meta.get("scale"),
                "seq": frame.seq,
                "captured_at": frame.received_at,
                "frame_meta": dict(frame.meta),
                "app": res.get("app"),
            }
        except Exception as exc:
            self._pending_captures.pop(query_id, None)
            return {"ok": False, "query_id": query_id, "error": str(exc)}

    async def request_uia_query(
        self,
        timeout_sec: float = 3.0,
        cancel_event: Optional[asyncio.Event] = None,
        app: Optional[str] = None,
        include_passwords: bool = False,
    ) -> Dict[str, Any]:
        """Request correlated UI Automation elements from the connected worker.

        Normalizes control properties and filters out password/sensitive fields by default.
        """
        if cancel_event is not None and cancel_event.is_set():
            return {"ok": False, "cancelled": True, "error": "UI inspection cancelled before dispatch."}
        if not self.is_connected or self._active_ws is None or self._session is None:
            return {"ok": False, "error": "Computer control worker is not connected."}

        query_id = f"uia_{uuid.uuid4().hex[:10]}"
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._pending_captures[query_id] = fut

        payload: Dict[str, Any] = {"query_id": query_id}
        if app is not None:
            payload["app"] = app

        try:
            await self._emit(self._active_ws, "ax.query", payload)
        except Exception as exc:
            self._pending_captures.pop(query_id, None)
            return {"ok": False, "query_id": query_id, "error": f"UI inspection request failed: {exc}"}

        wait_tasks = [fut]
        cancel_task = asyncio.create_task(cancel_event.wait()) if cancel_event is not None else None
        if cancel_task is not None:
            wait_tasks.append(cancel_task)

        try:
            done, pending = await asyncio.wait(wait_tasks, timeout=timeout_sec, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            if cancel_task is not None and cancel_task in done:
                self._pending_captures.pop(query_id, None)
                return {"ok": False, "query_id": query_id, "cancelled": True, "error": "UI inspection cancelled by caller."}
            if fut not in done:
                self._pending_captures.pop(query_id, None)
                return {"ok": False, "query_id": query_id, "error": f"UI inspection timed out after {timeout_sec}s."}

            res = fut.result()
            if isinstance(res, dict) and res.get("ok") is False:
                return res

            raw_elems = res.get("elements") if isinstance(res, dict) else []
            normalized: List[Dict[str, Any]] = []
            filtered_sensitive = 0
            for raw in raw_elems or []:
                norm = normalize_ax_element(raw)
                if norm is None:
                    continue
                if norm.get("is_password") and not include_passwords:
                    filtered_sensitive += 1
                    continue
                if self._latest_ax_table is not None:
                    norm["table"] = self._latest_ax_table
                normalized.append(norm)

            return {
                "ok": True,
                "query_id": query_id,
                "table": self._latest_ax_table,
                "app": res.get("app") if isinstance(res, dict) else None,
                "elements": normalized,
                "filtered_sensitive_count": filtered_sensitive,
                "captured_at": time.time(),
            }
        except Exception as exc:
            self._pending_captures.pop(query_id, None)
            return {"ok": False, "query_id": query_id, "error": str(exc)}
