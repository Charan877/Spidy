"""Step 6.1 regression tests for live LLM validation fixes."""

from __future__ import annotations

import asyncio
from pathlib import Path

from tool_registry import _handle_create_file


def test_create_file_handler_accepts_file_path_alias(tmp_path: Path):
    target = tmp_path / "add_numbers.py"
    result = asyncio.run(
        _handle_create_file(
            {
                "file_path": str(target),
                "content": "def add(a, b):\n    return a + b\n",
            }
        )
    )
    assert result["success"] is True
    assert result["verified"] is True
    assert target.exists()
    assert "def add(a, b):" in target.read_text(encoding="utf-8")
