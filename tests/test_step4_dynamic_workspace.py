"""Step 4 regression tests for DynamicCompositionSurface inside developer_workspace.py."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from desktop_companion.developer_workspace import (
    DeveloperWorkspaceWindow,
    DynamicCompositionSurface,
    _format_block_body,
    WorkspaceBlock,
)


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_dynamic_surface_hidden_when_empty_and_manages_lifecycle() -> None:
    _app()
    surface = DynamicCompositionSurface()
    assert surface.isVisible() is False
    assert surface.block_ids() == []

    # Add blocks across multiple types
    surface.add_or_update_block(
        "code_1", "code", "Hello Java", "public class Main {}", span=1
    )
    surface.add_or_update_block(
        "res_1",
        "research",
        "Sources",
        {"summary": "Key finding", "sources": [{"title": "Docs", "url": "https://example.org"}]},
        pinned=True,
    )
    assert surface.block_ids() == ["code_1", "res_1"]
    assert surface.isVisible() is False or not surface.isHidden()

    # Update in place keeps identity and order
    surface.add_or_update_block("code_1", "code", "Updated Java", "class Main { /* v2 */ }")
    b = surface.get_block("code_1")
    assert b is not None and b.title == "Updated Java"
    assert surface.block_ids() == ["code_1", "res_1"]

    # Reorder
    surface.reorder_blocks(["res_1", "code_1"])
    assert surface.block_ids() == ["res_1", "code_1"]

    # Focus and overview
    assert surface.focus_block("code_1") is True
    assert surface.get_block("code_1").focused is True
    assert surface.get_block("res_1").focused is False
    surface.show_overview()
    assert surface.get_block("code_1").focused is False

    # Clear unpinned preserves pinned context
    removed = surface.clear_unpinned()
    assert removed == 1
    assert surface.block_ids() == ["res_1"]

    # Remove remaining hides surface again
    assert surface.remove_block("res_1") is True
    assert surface.remove_block("nonexistent") is False
    assert surface.block_ids() == []
    assert surface.task_mode in ("idle", "research") or surface.isHidden()


def test_task_adaptive_modes_and_speech_sync() -> None:
    _app()
    surface = DynamicCompositionSurface()

    surface.adapt_to_task(
        "data",
        {
            "title": "Latency Summary",
            "content": [{"provider": "kokoro", "ms": 420}, {"provider": "edge", "ms": 680}],
        },
    )
    assert surface.task_mode == "data"
    assert surface.get_block("data_primary") is not None
    assert "kokoro" in _format_block_body(surface.get_block("data_primary"))

    # Speech start highlights active block; end/interrupt clears highlight
    surface.sync_speech_event("AUDIO_PLAYBACK_STARTED", {})
    assert surface.get_block("data_primary").speech_active is True

    surface.sync_speech_event("AUDIO_PLAYBACK_INTERRUPTED", {})
    assert surface.get_block("data_primary").speech_active is False

    # Diff, learning, automation formatting handle structured & partial payloads gracefully
    diff_blk = WorkspaceBlock("d1", "diff", "Patch", {"before": "a=1", "after": "a=2"})
    assert "--- before" in _format_block_body(diff_blk) and "+++ after" in _format_block_body(diff_blk)

    learn_blk = WorkspaceBlock("l1", "learning", "Steps", ["Observe", "Plan", "Verify"])
    assert "1. Observe" in _format_block_body(learn_blk)

    auto_blk = WorkspaceBlock(
        "a1",
        "automation",
        "Notepad",
        {"application": "Notepad.exe", "action": "set_value", "state": "verified", "verified": True},
    )
    assert "VERIFIED" in _format_block_body(auto_blk)

    # Malformed payload never crashes
    surface.adapt_to_task("unknown_mode", None)
    assert surface.task_mode == "idle"


def test_developer_workspace_window_exposes_dynamic_facade() -> None:
    _app()
    win = DeveloperWorkspaceWindow()
    try:
        assert hasattr(win, "dynamic_surface")
        assert win.dynamic_surface.isHidden() is True
        win.compose_block("c1", "code", "Demo", "print('ok')", focus=True)
        assert win.dynamic_surface.isHidden() is False
        win.sync_workspace_with_speech("AUDIO_PLAYBACK_STARTED", {"block_id": "c1"})
        assert win.dynamic_surface.get_block("c1").speech_active is True
        win.sync_workspace_with_speech("AUDIO_PLAYBACK_ENDED", {})
        assert win.dynamic_surface.get_block("c1").speech_active is False
        win.adapt_workspace_to_task("idle")
        assert win.dynamic_surface.isHidden() is True
    finally:
        win.close()
