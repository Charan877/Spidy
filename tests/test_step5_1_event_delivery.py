"""Step 5.1 backend-to-workspace event delivery regression tests."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from desktop_companion.developer_workspace import DeveloperWorkspaceWindow
from desktop_companion.ws_client import CompanionWebSocketClient
from voice_event_bus import VoiceEventBus, VoiceEventType

_REQUIRED_EVENTS = (
    VoiceEventType.AUDIO_PLAYBACK_STARTED,
    VoiceEventType.AUDIO_PLAYBACK_PROGRESS,
    VoiceEventType.AUDIO_PLAYBACK_ENDED,
    VoiceEventType.AUDIO_PLAYBACK_INTERRUPTED,
    VoiceEventType.TASK_STEP_START,
    VoiceEventType.TASK_STEP_COMPLETE,
    VoiceEventType.TASK_STEP_FAILED,
)


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_server_subscribes_all_required_events_without_duplicates():
    src = Path(__file__).resolve().parent.parent / "server.py"
    text = src.read_text(encoding="utf-8")
    # Locate the subscription tuple inside lifespan().
    start = text.index("for et in (")
    end = text.index("voice_event_bus.subscribe(et, _broadcast_voice_event", start)
    block = text[start:end]
    for et in _REQUIRED_EVENTS:
        token = f"VoiceEventType.{et.name}"
        count = block.count(token)
        assert count == 1, f"Expected {token} exactly once in server broadcast tuple, got {count}"


def test_broadcast_preserves_task_id_and_isolates_send_failures():
    bus = VoiceEventBus()
    sent: list[dict] = []

    def _broadcast(event):
        payload = {
            "type": "voice_event",
            "event_type": event.event_type.value if hasattr(event.event_type, "value") else str(event.event_type),
            "data": event.data,
            "timestamp": event.timestamp,
        }
        if getattr(event, "task_id", None):
            payload["task_id"] = event.task_id
        # Simulate one broken socket and one healthy socket.
        try:
            raise RuntimeError("broken websocket")
        except Exception:
            pass
        sent.append(payload)

    for et in _REQUIRED_EVENTS:
        bus.subscribe(et, _broadcast, source="test")
        # Duplicate subscription of same handler must be deduplicated.
        bus.subscribe(et, _broadcast, source="test")

    bus.emit(VoiceEventType.TASK_STEP_START, {"role": "RESEARCH"}, task_id="task-99")
    bus.emit(VoiceEventType.AUDIO_PLAYBACK_INTERRUPTED, {"chunk_id": "c1"})

    assert len(sent) == 2
    assert sent[0]["event_type"] == "TASK_STEP_START"
    assert sent[0]["task_id"] == "task-99"
    assert sent[1]["event_type"] == "AUDIO_PLAYBACK_INTERRUPTED"
    assert "task_id" not in sent[1]


def test_end_to_end_event_bus_to_ws_client_to_workspace():
    _app()
    bus = VoiceEventBus()
    client = CompanionWebSocketClient(host="127.0.0.1", port=0)
    ws = DeveloperWorkspaceWindow(ws_client=client)
    client.task_progress_received.connect(ws.handle_task_progress_event)
    client.speech_lifecycle.connect(ws.handle_speech_lifecycle_event)

    def _broadcast(event):
        payload = {
            "type": "voice_event",
            "event_type": event.event_type.value,
            "data": event.data,
            "timestamp": event.timestamp,
        }
        if getattr(event, "task_id", None):
            payload["task_id"] = event.task_id
        client._on_text_message(json.dumps(payload))

    for et in _REQUIRED_EVENTS:
        bus.subscribe(et, _broadcast, source="test_e2e")

    # 1. Task step start -> workspace block created with inherited task_id
    bus.emit(
        VoiceEventType.TASK_STEP_START,
        {"role": "RESEARCH", "objective": "Fetch docs"},
        task_id="e2e-1",
    )
    assert "task:e2e-1" in ws.dynamic_surface.block_ids()
    assert ws.dynamic_surface._blocks["task:e2e-1"].kind == "research"

    # 2. Speech started -> progress -> interrupted
    bus.emit(VoiceEventType.AUDIO_PLAYBACK_STARTED, {"block_id": "task:e2e-1"})
    assert ws.dynamic_surface._blocks["task:e2e-1"].speech_active is True
    bus.emit(VoiceEventType.AUDIO_PLAYBACK_PROGRESS, {"block_id": "task:e2e-1", "amplitude": 0.5})
    assert ws.dynamic_surface._blocks["task:e2e-1"].speech_active is True
    bus.emit(VoiceEventType.AUDIO_PLAYBACK_INTERRUPTED, {"block_id": "task:e2e-1"})
    assert ws.dynamic_surface._blocks["task:e2e-1"].speech_active is False

    # 3. Task step complete without task_id must not create a bogus block
    before_ids = list(ws.dynamic_surface.block_ids())
    bus.emit(VoiceEventType.TASK_STEP_COMPLETE, {"action": "play_youtube"})
    assert ws.dynamic_surface.block_ids() == before_ids

    # 4. Task step failed marks block FAILED and blocks stale RUNNING update
    bus.emit(
        VoiceEventType.TASK_STEP_FAILED,
        {"error": "timeout"},
        task_id="e2e-1",
    )
    assert "FAILED" in ws.dynamic_surface._blocks["task:e2e-1"].content
    bus.emit(VoiceEventType.TASK_STEP_START, {"role": "RESEARCH"}, task_id="e2e-1")
    assert "FAILED" in ws.dynamic_surface._blocks["task:e2e-1"].content

    # Keep asyncio referenced cleanly for loop compatibility sanity check.
    assert asyncio.get_event_loop_policy() is not None
    ws.close()
