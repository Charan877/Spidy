"""
SPIDY Voice — Asynchronous Lifecycle-Managed v2 MCP Client Manager
==================================================================
Manages connections to external Model Context Protocol (MCP) servers via stdio transport.
Adheres to official MCP Python SDK v2.3.0 Client API patterns.
Features:
- Async connection lifecycle via AsyncExitStack
- Stdio transport spawning and process cleanup
- Tool discovery (list_tools)
- Tool invocation (call_tool) with explicit is_error handling
- Configurable connection and execution timeouts
- Cancellation propagation and safe resource cleanup
"""

import asyncio
from contextlib import AsyncExitStack
from typing import Any, Dict, List, Optional
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


class SpidyMCPClientManager:
    """Asynchronous lifecycle-managed v2 MCP client manager for stdio transport."""

    def __init__(
        self,
        server_name: str,
        command: str,
        args: List[str],
        env: Optional[Dict[str, str]] = None,
        connection_timeout_sec: float = 10.0,
        execution_timeout_sec: float = 30.0,
    ):
        self.server_name = server_name
        self.params = StdioServerParameters(command=command, args=args, env=env)
        self.connection_timeout_sec = connection_timeout_sec
        self.execution_timeout_sec = execution_timeout_sec

        self._exit_stack: Optional[AsyncExitStack] = None
        self._session: Optional[ClientSession] = None
        self._is_connected = False

    @property
    def is_connected(self) -> bool:
        return self._is_connected and self._session is not None

    async def connect(self) -> None:
        """Establish stdio transport and initialize MCP client session."""
        if self.is_connected:
            return

        self._exit_stack = AsyncExitStack()
        try:
            # Enter stdio transport context with timeout
            read_stream, write_stream = await asyncio.wait_for(
                self._exit_stack.enter_async_context(stdio_client(self.params)),
                timeout=self.connection_timeout_sec,
            )

            # Enter ClientSession context
            self._session = await asyncio.wait_for(
                self._exit_stack.enter_async_context(ClientSession(read_stream, write_stream)),
                timeout=self.connection_timeout_sec,
            )

            # Initialize protocol handshake
            await asyncio.wait_for(
                self._session.initialize(),
                timeout=self.connection_timeout_sec,
            )
            self._is_connected = True
        except Exception as exc:
            await self.close()
            raise RuntimeError(f"Failed to connect to MCP server '{self.server_name}': {exc}") from exc

    async def list_tools(self) -> List[Any]:
        """Discover tools exposed by the MCP server."""
        if not self.is_connected or not self._session:
            raise RuntimeError(f"MCP client '{self.server_name}' is not connected.")

        try:
            response = await asyncio.wait_for(
                self._session.list_tools(),
                timeout=self.execution_timeout_sec,
            )
            return response.tools
        except Exception as exc:
            raise RuntimeError(f"Error listing tools from MCP server '{self.server_name}': {exc}") from exc

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> Any:
        """Invoke a tool on the MCP server with explicit is_error handling and timeout."""
        if not self.is_connected or not self._session:
            raise RuntimeError(f"MCP client '{self.server_name}' is not connected.")

        try:
            result = await asyncio.wait_for(
                self._session.call_tool(name, arguments),
                timeout=self.execution_timeout_sec,
            )
            # Check explicit v2 is_error flag
            if getattr(result, "is_error", False):
                content_text = "Unknown error"
                if hasattr(result, "content") and result.content:
                    content_text = " ".join(str(c.text) for c in result.content if hasattr(c, "text"))
                raise RuntimeError(f"MCP tool execution failed ({name}): {content_text}")
            return result
        except asyncio.TimeoutError as te:
            raise TimeoutError(f"MCP tool call '{name}' timed out after {self.execution_timeout_sec}s.") from te
        except Exception as exc:
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(f"Error calling MCP tool '{name}': {exc}") from exc

    async def close(self) -> None:
        """Idempotently close session and release subprocess resources."""
        self._is_connected = False
        self._session = None
        if self._exit_stack:
            try:
                await self._exit_stack.aclose()
            except Exception:
                pass
            finally:
                self._exit_stack = None

    async def __aenter__(self) -> "SpidyMCPClientManager":
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()
