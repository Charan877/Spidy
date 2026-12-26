"""
SPIDY Voice — Obscura MCP Browser Automation Client
===================================================
Integration client for Obscura browser automation backend via Model Context Protocol (MCP) stdio transport.

Provides:
- Asynchronous stdio subprocess management for Obscura MCP (`obscura.exe mcp --allow-private-network`).
- JSON-RPC 2.0 message framing and request/response correlation.
- Automatic MCP protocol initialization and capability negotiation (version 2024-11-05).
- Clean shutdown and timeout resilience.
- Native tool execution (`browser_navigate`, `browser_snapshot`, `browser_markdown`, etc.).
- Transparent status reporting and diagnostics.
- Resilient fallback patterns for SPIDY browser agents.
"""

import asyncio
import json
import logging
import os
import shutil
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("spidy.obscura")


class ObscuraError(Exception):
    """Base exception for Obscura client errors."""
    pass


class ObscuraConnectionError(ObscuraError):
    """Raised when connection to Obscura MCP subprocess fails or terminates unexpectedly."""
    pass


class ObscuraToolError(ObscuraError):
    """Raised when an Obscura tool execution returns an error."""
    pass


class ObscuraTimeoutError(ObscuraError):
    """Raised when an Obscura request times out."""
    pass


class ObscuraMCPClient:
    """Client for managing and communicating with the Obscura MCP server via stdio."""

    DEFAULT_BINARY_PATHS = [
        r"D:\Obscura\obscura.exe",
        r"C:\Obscura\obscura.exe",
    ]

    def __init__(
        self,
        binary_path: Optional[str] = None,
        enabled: bool = True,
        command_args: Optional[List[str]] = None,
    ):
        self.enabled = enabled
        self._custom_binary_path = binary_path
        self._command_args = command_args or ["mcp", "--allow-private-network"]
        self._process: Optional[asyncio.subprocess.Process] = None
        self._request_id = 0
        self._pending_requests: Dict[int, asyncio.Future] = {}
        self._reader_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._server_info: Dict[str, Any] = {}
        self._capabilities: Dict[str, Any] = {}
        self._cached_tools: List[Dict[str, Any]] = []
        self._is_initialized = False

    def resolve_binary_path(self) -> Optional[str]:
        """Resolve the path to obscura.exe on the host system."""
        # 1. Explicit path passed or from environment
        env_path = os.environ.get("OBSCURA_EXE_PATH")
        candidates = []
        if self._custom_binary_path:
            candidates.append(self._custom_binary_path)
        if env_path:
            candidates.append(env_path)
        candidates.extend(self.DEFAULT_BINARY_PATHS)

        # 2. PATH resolution
        which_path = shutil.which("obscura") or shutil.which("obscura.exe")
        if which_path:
            candidates.append(which_path)

        for path in candidates:
            if path and os.path.isfile(path) and os.access(path, os.X_OK):
                return os.path.abspath(path)

        return None

    def is_available(self) -> bool:
        """Check if Obscura executable is present on the filesystem."""
        return self.resolve_binary_path() is not None

    def is_connected(self) -> bool:
        """Check if Obscura MCP subprocess is active and initialized."""
        return (
            self._process is not None
            and self._process.returncode is None
            and self._is_initialized
        )

    async def connect(self, timeout: float = 15.0) -> bool:
        """Launch the Obscura MCP subprocess and complete protocol initialization."""
        if not self.enabled:
            logger.info("[obscura] Client is disabled by configuration.")
            return False

        async with self._lock:
            if self.is_connected():
                return True

            binary_path = self.resolve_binary_path()
            if not binary_path:
                logger.warning("[obscura] obscura.exe not found on system paths.")
                return False

            try:
                cmd = [binary_path] + self._command_args
                logger.info(f"[obscura] Spawning MCP server: {' '.join(cmd)}")
                self._process = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )

                # Start background stdio reader loop
                self._reader_task = asyncio.create_task(self._read_stdout_loop())

                # Send initialize request (MCP Protocol 2024-11-05)
                init_params = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {
                        "name": "spidy-voice",
                        "version": "1.0.0",
                    },
                }

                init_response = await self._send_request(
                    "initialize", init_params, timeout=timeout
                )
                if not init_response or "protocolVersion" not in init_response:
                    raise ObscuraConnectionError(
                        f"Unexpected initialize response from Obscura: {init_response}"
                    )

                self._server_info = init_response.get("serverInfo", {})
                self._capabilities = init_response.get("capabilities", {})

                # Send initialized notification
                await self._send_notification("notifications/initialized")
                self._is_initialized = True

                # Discover and cache available tools
                try:
                    tools_resp = await self._send_request("tools/list", {}, timeout=5.0)
                    self._cached_tools = tools_resp.get("tools", [])
                except Exception as exc:
                    logger.warning(f"[obscura] Failed to pre-fetch tools list: {exc}")
                    self._cached_tools = []

                logger.info(
                    f"[obscura] Connected successfully to {self._server_info.get('name', 'obscura')} "
                    f"v{self._server_info.get('version', 'unknown')} with {len(self._cached_tools)} tools."
                )
                return True

            except Exception as exc:
                logger.error(f"[obscura] Failed to connect to Obscura MCP server: {exc}")
                await self._cleanup()
                return False

    async def _read_stdout_loop(self):
        """Continually read JSON-RPC lines from the Obscura subprocess stdout."""
        assert self._process is not None and self._process.stdout is not None
        while self._process.returncode is None:
            try:
                line = await self._process.stdout.readline()
                if not line:
                    break
                line_str = line.decode("utf-8").strip()
                if not line_str:
                    continue

                try:
                    data = json.loads(line_str)
                except json.JSONDecodeError:
                    logger.debug(f"[obscura:stdout:raw] {line_str}")
                    continue

                # Handle response to request
                req_id = data.get("id")
                if req_id is not None and req_id in self._pending_requests:
                    future = self._pending_requests.pop(req_id)
                    if not future.done():
                        if "error" in data:
                            future.set_exception(
                                ObscuraToolError(
                                    f"MCP Error: {data['error'].get('message', 'Unknown error')} "
                                    f"(code {data['error'].get('code')})"
                                )
                            )
                        else:
                            future.set_result(data.get("result", {}))
                elif "method" in data:
                    # Incoming server notification or request
                    logger.debug(f"[obscura:notification] {data.get('method')}")

            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error(f"[obscura:reader] Unexpected error in reader loop: {exc}")
                break

        # Cancel any pending requests on exit
        for req_id, future in list(self._pending_requests.items()):
            if not future.done():
                future.set_exception(
                    ObscuraConnectionError("Obscura MCP process terminated while awaiting response.")
                )
        self._pending_requests.clear()
        self._is_initialized = False

    async def _send_request(
        self, method: str, params: Optional[Dict[str, Any]] = None, timeout: float = 30.0
    ) -> Any:
        """Send a JSON-RPC request and wait for the response."""
        if self._process is None or self._process.stdin is None or self._process.returncode is not None:
            raise ObscuraConnectionError("Obscura MCP server is not running.")

        self._request_id += 1
        req_id = self._request_id

        payload = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
            "params": params or {},
        }

        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._pending_requests[req_id] = future

        msg = json.dumps(payload) + "\n"
        self._process.stdin.write(msg.encode("utf-8"))
        await self._process.stdin.drain()

        try:
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            self._pending_requests.pop(req_id, None)
            raise ObscuraTimeoutError(
                f"Obscura MCP request '{method}' timed out after {timeout} seconds."
            )

    async def _send_notification(self, method: str, params: Optional[Dict[str, Any]] = None):
        """Send a JSON-RPC notification (no response expected)."""
        if self._process is None or self._process.stdin is None or self._process.returncode is not None:
            return

        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
        }
        msg = json.dumps(payload) + "\n"
        self._process.stdin.write(msg.encode("utf-8"))
        await self._process.stdin.drain()

    async def list_tools(self, refresh: bool = False) -> List[Dict[str, Any]]:
        """List all available tools provided by the Obscura MCP server."""
        if not self.is_connected():
            connected = await self.connect()
            if not connected:
                return []

        if self._cached_tools and not refresh:
            return self._cached_tools

        try:
            resp = await self._send_request("tools/list", {})
            self._cached_tools = resp.get("tools", [])
            return self._cached_tools
        except Exception as exc:
            logger.error(f"[obscura] Failed to list tools: {exc}")
            return self._cached_tools

    async def call_tool(
        self, tool_name: str, arguments: Optional[Dict[str, Any]] = None, timeout: float = 30.0
    ) -> Dict[str, Any]:
        """Execute a tool on the Obscura MCP server."""
        if not self.is_connected():
            connected = await self.connect()
            if not connected:
                raise ObscuraConnectionError("Obscura MCP backend is unavailable or not running.")

        params = {
            "name": tool_name,
            "arguments": arguments or {},
        }

        raw_result = await self._send_request("tools/call", params, timeout=timeout)
        
        # Check for isError flag in result
        is_error = raw_result.get("isError", False)
        content_items = raw_result.get("content", [])
        
        extracted_text = ""
        for item in content_items:
            if item.get("type") == "text":
                extracted_text += item.get("text", "")

        if is_error:
            raise ObscuraToolError(f"Tool '{tool_name}' failed: {extracted_text}")

        return {
            "success": True,
            "tool": tool_name,
            "text": extracted_text,
            "raw": raw_result,
        }

    # High-level browser operations
    async def navigate(self, url: str, timeout: float = 25.0) -> Dict[str, Any]:
        """Navigate browser to the given URL using Obscura."""
        target = (url or "").strip()
        if not target.startswith("http://") and not target.startswith("https://") and not target.startswith("data:"):
            target = f"https://{target}"

        result = await self.call_tool("browser_navigate", {"url": target}, timeout=timeout)
        return {
            "success": True,
            "backend": "obscura",
            "url": target,
            "details": result.get("text", ""),
        }

    async def get_snapshot(self, timeout: float = 15.0) -> Dict[str, Any]:
        """Capture page DOM / text snapshot using Obscura."""
        result = await self.call_tool("browser_snapshot", {}, timeout=timeout)
        return {
            "success": True,
            "backend": "obscura",
            "snapshot": result.get("text", ""),
        }

    async def get_markdown(self, timeout: float = 15.0) -> Dict[str, Any]:
        """Extract clean markdown representation of current page."""
        result = await self.call_tool("browser_markdown", {}, timeout=timeout)
        return {
            "success": True,
            "backend": "obscura",
            "content": result.get("text", ""),
        }

    async def click(self, selector: str, timeout: float = 15.0) -> Dict[str, Any]:
        """Click an element matching selector using Obscura."""
        result = await self.call_tool("browser_click", {"selector": selector}, timeout=timeout)
        return {
            "success": True,
            "backend": "obscura",
            "selector": selector,
            "details": result.get("text", ""),
        }

    async def type_text(self, selector: str, text: str, timeout: float = 15.0) -> Dict[str, Any]:
        """Type text into an element matching selector using Obscura."""
        result = await self.call_tool("browser_type", {"selector": selector, "text": text}, timeout=timeout)
        return {
            "success": True,
            "backend": "obscura",
            "selector": selector,
            "details": result.get("text", ""),
        }

    async def close_browser(self, timeout: float = 10.0) -> Dict[str, Any]:
        """Close browser tabs/sessions via Obscura."""
        try:
            if self.is_connected():
                await self.call_tool("browser_close", {}, timeout=timeout)
            return {"success": True, "backend": "obscura", "message": "Obscura browser session closed."}
        except Exception as exc:
            return {"success": False, "backend": "obscura", "error": str(exc)}

    async def disconnect(self):
        """Gracefully disconnect from Obscura MCP server and terminate subprocess."""
        async with self._lock:
            await self._cleanup()

    async def _cleanup(self):
        """Internal cleanup of process, tasks, and state."""
        self._is_initialized = False

        if self._reader_task and not self._reader_task.done():
            self._reader_task.cancel()
            try:
                await self._reader_task
            except (asyncio.CancelledError, Exception):
                pass
        self._reader_task = None

        if self._process is not None:
            try:
                if self._process.stdin and not self._process.stdin.is_closing():
                    self._process.stdin.close()
            except Exception:
                pass

            try:
                self._process.terminate()
                await asyncio.wait_for(self._process.wait(), timeout=2.0)
            except Exception:
                try:
                    self._process.kill()
                except Exception:
                    pass
            self._process = None

        # Fail any remaining futures
        for future in self._pending_requests.values():
            if not future.done():
                future.set_exception(ObscuraConnectionError("Obscura client disconnected."))
        self._pending_requests.clear()

    def get_status(self) -> Dict[str, Any]:
        """Get diagnostic information regarding Obscura backend status."""
        binary_path = self.resolve_binary_path()
        return {
            "enabled": self.enabled,
            "available": binary_path is not None,
            "binary_path": binary_path,
            "connected": self.is_connected(),
            "server_info": self._server_info,
            "tool_count": len(self._cached_tools),
            "tools": [t.get("name") for t in self._cached_tools if "name" in t],
        }


# Global singleton instance
_obscura_client: Optional[ObscuraMCPClient] = None
ObscuraClient = ObscuraMCPClient


def get_obscura_client() -> ObscuraMCPClient:
    """Retrieve or create the global Obscura MCP client singleton."""
    global _obscura_client
    if _obscura_client is None:
        # Check config.json if available
        config_path = os.path.join(os.path.dirname(__file__), "config.json")
        enabled = True
        custom_path = None
        if os.path.exists(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    enabled = cfg.get("obscura_enabled", True)
                    custom_path = cfg.get("obscura_exe_path")
            except Exception:
                pass
        _obscura_client = ObscuraMCPClient(binary_path=custom_path, enabled=enabled)
    return _obscura_client
