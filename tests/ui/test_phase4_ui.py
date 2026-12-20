"""Phase 4 native PySide6 UI, voice normalizer, and computer-use strategy tests."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from spidy.computer_use import InteractionBackend, select_strategy
from spidy.core.events import EventBus
from spidy.ui import DynamicIslandWindow, SpidyCharacterWidget, UIBridge, WorkspaceWindow
from spidy.voice import normalize_for_speech


def _app():
    return QApplication.instance() or QApplication([])


def test_voice_and_computer_use_contracts():
    assert normalize_for_speech("See **docs** and [link](https://example.com) ```print(1)```") == (
        "See docs and link (code omitted)"
    )
    assert (
        select_strategy(is_browser=True, uia_available=True, has_visual_target=True)
        == InteractionBackend.BROWSER_DOM
    )
    assert (
        select_strategy(is_browser=False, uia_available=True, has_visual_target=True)
        == InteractionBackend.WINDOWS_UIA
    )
    assert (
        select_strategy(is_browser=False, uia_available=False, has_visual_target=True)
        == InteractionBackend.VISION_OCR
    )
    assert (
        select_strategy(is_browser=False, uia_available=False, has_visual_target=False)
        == InteractionBackend.RAW_INPUT
    )


def test_native_pyside6_ui_and_event_bridge():
    _app()
    bus = EventBus()
    bridge = UIBridge(bus)
    island = DynamicIslandWindow()
    workspace = WorkspaceWindow()
    char = SpidyCharacterWidget()

    bridge.mood_changed.connect(
        lambda m, r: (island.set_mood(m), workspace.set_mood(m, r), char.set_mood(m))
    )
    bridge.task_progress.connect(workspace.push_task_progress)

    assert island.width() == 148 and island.height() == 50
    bus.publish("companion.mood", {"mood": "thinking", "reason": "planning"})
    assert island.character.mood() == "thinking"
    assert char.mood() == "thinking"
    assert "Thinking" in workspace.mood_lbl.text()

    bus.publish(
        "task.progress",
        {"task_id": "t1", "status": "completed", "progress": 1.0, "objective": "Test"},
    )
    assert workspace.activity_list.count() == 1

    workspace.set_google_summary({"oauth_client": {"configured": False}})
    assert "OAuth setup needed" in workspace.google_status_lbl.text()

    bridge.close()
    island.close()
    workspace.close()
    char.close()
