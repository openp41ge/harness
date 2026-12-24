"""Talking to tool servers over MCP (streamable HTTP). Only the manager does this: agents have no
network, so every tool call reaches a tool server through the manager, after review.
"""

from __future__ import annotations

from typing import Any

MAX_RESULT = 20_000


class ToolError(RuntimeError):
    pass


class MCPTools:
    async def list_tools(self, host: str, port: int) -> list[dict[str, Any]]:
        async with self._session(host, port) as session:
            result = await session.list_tools()
        return [{"name": tool.name, "description": tool.description or "", "schema": tool.input_schema or {"type": "object"}} for tool in result.tools]

    async def call(self, host: str, port: int, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """The result's text, cut to a size the model can take, and whether it's an error."""
        async with self._session(host, port) as session:
            result = await session.call_tool(name, arguments)
        content = getattr(result, "content", None) or []
        text = "\n".join(getattr(part, "text", "") or f"[{getattr(part, 'type', 'content')}]" for part in content)
        if len(text) > MAX_RESULT:
            text = text[:MAX_RESULT] + f"\n[cut: {len(text) - MAX_RESULT} more characters]"
        return text, bool(getattr(result, "is_error", False))

    def _session(self, host: str, port: int):
        from contextlib import asynccontextmanager

        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        @asynccontextmanager
        async def session():
            async with streamable_http_client(f"http://{host}:{port}/mcp") as (read, write):
                async with ClientSession(read, write) as client:
                    await client.initialize()
                    yield client

        return session()
