"""Step 5 live agent-to-workspace integration tests."""

from __future__ import annotations

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from desktop_companion.developer_workspace import DeveloperWorkspaceWindow
from desktop_companion.ws_client import CompanionWebSocketClient


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _make_workspace() -> DeveloperWorkspaceWindow:
    _app()
    return DeveloperWorkspaceWindow()


def test_task_lifecycle_updates_single_block():
    ws = _make_workspace()
    assert ws.handle_task_progress_event(
        {
            "task_id": "t1",
            "task_title": "Search weather",
            "task_status": "RUNNING",
            "progress": 0.25,
            "role": "RESEARCH",
            "current_step": {"name": "Query API", "role": "RESEARCH"},
            "steps": [{"step_id": "s1", "name": "Query API", "status": "RUNNING", "role": "RESEARCH"}],
        }
    )
    assert ws.dynamic_surface.block_ids() == ["task:t1"]
    blk = ws.dynamic_surface._blocks["task:t1"]
    assert blk.kind == "research"
    assert "RUNNING (25%)" in blk.content
    assert "Agent: RESEARCH" in blk.content

    assert ws.handle_task_progress_event(
        {
            "task_id": "t1",
            "task_title": "Search weather",
            "task_status": "SUCCEEDED",
            "progress": 1.0,
            "verified": True,
            "steps": [{"step_id": "s1", "name": "Query API", "status": "SUCCEEDED", "role": "RESEARCH"}],
        }
    )
    assert ws.dynamic_surface.block_ids() == ["task:t1"]
    assert "VERIFIED" in ws.dynamic_surface._blocks["task:t1"].content


def test_honest_verification_distinctions():
    ws = _make_workspace()
    for tid, payload, expected in [
        ("v1", {"task_id": "v1", "task_status": "RUNNING", "verification_state": "REQUESTED"}, "REQUESTED"),
        ("v2", {"task_id": "v2", "task_status": "RUNNING", "verification_state": "ATTEMPTED"}, "ATTEMPTED"),
        ("v3", {"task_id": "v3", "task_status": "RUNNING", "verification_state": "EXECUTED"}, "EXECUTED"),
        ("v4", {"task_id": "v4", "task_status": "SUCCEEDED", "verified": False}, "COMPLETED (UNVERIFIED)"),
        ("v5", {"task_id": "v5", "task_status": "SUCCEEDED", "verified": True}, "VERIFIED"),
        ("v6", {"task_id": "v6", "task_status": "FAILED", "error": "boom"}, "FAILED"),
        ("v7", {"task_id": "v7", "task_status": "CANCELLED"}, "CANCELLED"),
    ]:
        assert ws.handle_task_progress_event(payload)
        assert expected in ws.dynamic_surface._blocks[f"task:{tid}"].content


def test_no_invented_agent_and_kind_inference():
    ws = _make_workspace()
    ws.handle_task_progress_event({"task_id": "plain", "task_title": "Simple check"})
    plain_blk = ws.dynamic_surface._blocks["task:plain"]
    assert "Agent:" not in plain_blk.content
    assert plain_blk.kind == "note"

    ws.handle_task_progress_event({"task_id": "cu", "role": "COMPUTER_OPERATOR", "task_title": "Click OK"})
    assert ws.dynamic_surface._blocks["task:cu"].kind == "automation"

    ws.handle_task_progress_event({"task_id": "mkt", "role": "MARKET", "task_title": "Check NIFTY"})
    assert ws.dynamic_surface._blocks["task:mkt"].kind == "data"


def test_duplicate_and_out_of_order_events():
    ws = _make_workspace()
    ev = {"task_id": "tdup", "task_status": "RUNNING", "progress": 0.5, "task_title": "Build"}
    assert ws.handle_task_progress_event(ev) is True
    assert ws.handle_task_progress_event(ev) is False
    assert len(ws.dynamic_surface.block_ids()) == 1

    assert ws.handle_task_progress_event(
        {"task_id": "tdup", "task_status": "CANCELLED", "progress": 0.5}
    ) is True
    # Stale RUNNING update after terminal CANCELLED must be ignored.
    assert ws.handle_task_progress_event(
        {"task_id": "tdup", "task_status": "RUNNING", "progress": 0.9}
    ) is False
    assert "CANCELLED" in ws.dynamic_surface._blocks["task:tdup"].content


def test_missing_fields_and_unknown_events_are_safe():
    ws = _make_workspace()
    assert ws.handle_task_progress_event(None) is False
    assert ws.handle_task_progress_event({}) is True
    assert ws.handle_voice_bus_event("COMPLETELY_UNKNOWN_EVENT", {"x": 1}) is False
    assert ws.handle_speech_lifecycle_event("unknown_kind", {}) is False


def test_speech_lifecycle_and_disconnect_safety():
    ws = _make_workspace()
    ws.compose_block("b1", "note", "Summary", "Hello world")

    assert ws.handle_speech_lifecycle_event("started", {"block_id": "b1"}) is True
    assert ws.dynamic_surface._blocks["b1"].speech_active is True

    assert ws.handle_speech_lifecycle_event("progress", {"block_id": "b1", "amplitude": 0.4}) is True
    assert ws.dynamic_surface._blocks["b1"].speech_active is True

    # Disconnect must clear stale speaking highlight.
    ws.handle_connection_changed(False, "socket closed")
    assert ws.dynamic_surface._blocks["b1"].speech_active is False

    # Reconnect must not invent or replay stale speaking state.
    ws.handle_connection_changed(True, "reconnected")
    assert ws.dynamic_surface._blocks["b1"].speech_active is False

    # Explicit start -> ended cycle.
    ws.handle_speech_lifecycle_event("started", {"block_id": "b1"})
    assert ws.dynamic_surface._blocks["b1"].speech_active is True
    ws.handle_speech_lifecycle_event("ended", {"block_id": "b1"})
    assert ws.dynamic_surface._blocks["b1"].speech_active is False


def test_background_thread_delivery_is_qt_safe():
    app = _app()
    ws = _make_workspace()
    done = threading.Event()

    def _worker():
        ws.handle_task_progress_event({"task_id": "bg1", "task_status": "RUNNING", "progress": 0.4})
        ws.handle_speech_lifecycle_event("started", {"block_id": "task:bg1"})
        done.set()

    t = threading.Thread(target=_worker)
    t.start()
    assert done.wait(timeout=2.0)
    t.join(timeout=2.0)

    deadline = time.time() + 1.0
    while "task:bg1" not in ws.dynamic_surface.block_ids() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()

    assert "task:bg1" in ws.dynamic_surface.block_ids()
    assert ws.dynamic_surface._blocks["task:bg1"].speech_active is True


def test_real_ws_client_signals_reach_workspace():
    _app()
    client = CompanionWebSocketClient("ws://127.0.0.1:0/ws")
    ws = DeveloperWorkspaceWindow(ws_client=client)
    client.task_progress_received.connect(ws.handle_task_progress_event)
    client.speech_lifecycle.connect(ws.handle_speech_lifecycle_event)

    client._on_text_message(
        '{"type":"task_progress","task_id":"ws1","task_title":"Verify file","task_status":"VERIFYING","progress":0.8}'
    )
    client._on_text_message(
        '{"type":"voice_event","event_type":"AUDIO_PLAYBACK_STARTED","data":{"block_id":"task:ws1"}}'
    )
    assert "task:ws1" in ws.dynamic_surface.block_ids()
    assert "VERIFYING" in ws.dynamic_surface._blocks["task:ws1"].content
    assert ws.dynamic_surface._blocks["task:ws1"].speech_active is True

    client._on_text_message(
        '{"type":"voice_event","event_type":"AUDIO_PLAYBACK_INTERRUPTED","data":{"block_id":"task:ws1"}}'
    )
    assert ws.dynamic_surface._blocks["task:ws1"].speech_active is False
    ws.close()
