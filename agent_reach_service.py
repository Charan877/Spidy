"""
SPIDY Voice — Agent Reach Intelligence Service
=============================================================================
Provides SPIDY with autonomous, real-time internet intelligence and multi-channel
reach capabilities (Web, GitHub, YouTube transcripts, Reddit, Twitter/X, Xueqiu).
Integrates directly with the installed agent-reach runtime for Jarvis-grade research.
"""

import asyncio
import json
import logging
import os
import sys
from typing import Any, Dict, List, Optional

logger = logging.getLogger("spidy.agent_reach")


def _get_python_executable() -> str:
    """Locate the active virtual environment python or sys.executable."""
    current_dir = os.path.dirname(os.path.abspath(__file__))
    venv_py = os.path.join(current_dir, ".venv", "Scripts", "python.exe")
    if os.path.isfile(venv_py):
        return venv_py
    return sys.executable


class AgentReachService:
    """Asynchronous service wrapping the agent-reach CLI runtime."""

    def __init__(self, timeout_sec: float = 25.0):
        self.timeout_sec = timeout_sec
        self.python_exe = _get_python_executable()

    async def _execute_cli(self, args: List[str]) -> Dict[str, Any]:
        """Runs `python -m agent_reach.cli <args>` asynchronously and parses JSON output."""
        cmd = [self.python_exe, "-m", "agent_reach.cli"] + args
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout_data, stderr_data = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=self.timeout_sec,
                )
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
                return {
                    "ok": False,
                    "error": f"Agent Reach command timed out after {self.timeout_sec}s: {' '.join(args)}",
                    "items": [],
                }

            out_text = stdout_data.decode("utf-8", errors="replace").strip()
            err_text = stderr_data.decode("utf-8", errors="replace").strip()

            if not out_text:
                return {
                    "ok": False,
                    "error": err_text or "No output returned from Agent Reach runtime",
                    "items": [],
                }

            # Locate JSON payload in stdout
            json_start = out_text.find("{")
            if json_start != -1:
                try:
                    parsed = json.loads(out_text[json_start:])
                    return parsed
                except json.JSONDecodeError:
                    pass

            return {
                "ok": proc.returncode == 0,
                "error": err_text if proc.returncode != 0 else None,
                "text": out_text,
                "items": [],
            }

        except Exception as exc:
            logger.exception("Agent Reach command execution failed: %s", exc)
            return {
                "ok": False,
                "error": f"Execution exception: {str(exc)}",
                "items": [],
            }

    async def search_web(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """Search the public web using Exa/Jina semantic intelligence."""
        return await self._execute_cli(["web", "search", query, "--limit", str(limit)])

    async def read_url(self, target: str) -> Dict[str, Any]:
        """Read any web link or URL into clean structured text and metadata."""
        return await self._execute_cli(["read", target])

    async def search_github(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """Search GitHub repositories and code."""
        return await self._execute_cli(["github", "search", query, "--limit", str(limit)])

    async def read_github_target(self, target: str) -> Dict[str, Any]:
        """Read a GitHub repository README, issue, or pull request."""
        return await self._execute_cli(["github", "read", target])

    async def search_youtube(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """Search YouTube videos and retrieve video metadata."""
        return await self._execute_cli(["youtube", "search", query, "--limit", str(limit)])

    async def get_youtube_transcript(self, target: str, lang: str = "en,en-orig,zh-Hans,zh") -> Dict[str, Any]:
        """Extract subtitles and transcript text from a YouTube video URL or ID."""
        return await self._execute_cli(["youtube", "subtitle", target, "--lang", lang])

    async def search_reddit(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """Search public Reddit posts and discussions."""
        return await self._execute_cli(["reddit", "search", query, "--limit", str(limit)])

    async def read_reddit_post(self, target: str) -> Dict[str, Any]:
        """Read a Reddit post and top comments."""
        return await self._execute_cli(["reddit", "read", target])

    async def search_twitter(self, query: str, limit: int = 5) -> Dict[str, Any]:
        """Search public tweets and discussions on Twitter/X."""
        return await self._execute_cli(["twitter", "search", query, "--limit", str(limit)])


# Global singleton instance
agent_reach_service = AgentReachService()
