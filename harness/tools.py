"""Talking to tool servers over MCP (streamable HTTP). Only the manager does this: agents have no
network, so every tool call reaches a tool server through the manager, after review.
"""

from __future__ import annotations

import asyncio
from contextlib import AbstractAsyncContextManager
from typing import Any, Awaitable, Callable

MAX_RESULT = 20_000
# A record's hand-off: tries, the waits between them, and how long one may take.
RECORD_TRIES = 3
RECORD_WAITS = (0.5, 2.0)
RECORD_TIMEOUT = 30.0


class ToolError(RuntimeError):
    pass


# Opens a connection to a tool server, as a context giving a way to call one of its tools.
Connect = Callable[[], AbstractAsyncContextManager[Callable[[str, dict[str, Any]], Awaitable[tuple[str, bool]]]]]


class Recorder:
    """A run's way to its record tool: one connection for the whole run (opened again only if it
    fails), and each event tried a few times before the run's told it can't be handed over. A
    retry sends the event with the same seq, so the business can tell a repeat from a new one.

    The connection lives in a task of its own, so one that fails ends nothing but itself."""

    def __init__(self, connect: Connect, tool: str, tries: int = RECORD_TRIES, waits: tuple[float, ...] = RECORD_WAITS, timeout: float = RECORD_TIMEOUT):
        self.connect, self.tool, self.tries, self.waits, self.timeout = connect, tool, tries, waits, timeout
        self.queue: asyncio.Queue = asyncio.Queue()
        self.task: asyncio.Task | None = None
        self.connections = 0  # how many it's opened, for the tests

    async def send(self, arguments: dict[str, Any]) -> tuple[str, bool]:
        """The record tool's answer: its text, and whether it's an error, once it's taken the event
        or after the last try. A connection that fails every try raises."""
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self._work())
        future = asyncio.get_running_loop().create_future()
        await self.queue.put((arguments, future))
        return await future

    async def close(self) -> None:
        if self.task and not self.task.done():
            await self.queue.put(None)
            try:
                await asyncio.wait_for(self.task, timeout=5)
            except (asyncio.TimeoutError, Exception):
                self.task.cancel()

    async def _work(self) -> None:
        pending = None  # (arguments, future, tries made)
        while True:
            # A connection's opened only for an event to send, and kept for the next.
            if pending is None:
                item = await self.queue.get()
                if item is None:
                    return
                pending = (*item, 0)
            try:
                async with self.connect() as call:
                    self.connections += 1
                    while True:
                        if pending is None:
                            item = await self.queue.get()
                            if item is None:
                                return
                            pending = (*item, 0)
                        arguments, future, made = pending
                        async with asyncio.timeout(self.timeout):
                            text, is_error = await call(self.tool, arguments)
                        if is_error and made + 1 < self.tries:
                            # Refused: perhaps its store is down for a moment. Tried again, as it is.
                            pending = (arguments, future, made + 1)
                            await asyncio.sleep(self.waits[min(made, len(self.waits) - 1)])
                            continue
                        if not future.done():
                            future.set_result((text, is_error))
                        pending = None
            except Exception as error:  # the connection failed (an ExceptionGroup, from its task group)
                if pending is None:
                    continue
                arguments, future, made = pending
                if made + 1 >= self.tries:
                    if not future.done():
                        future.set_exception(ToolError(f"{error.__class__.__name__}: {error}"[:300]))
                    pending = None
                else:
                    pending = (arguments, future, made + 1)
                    await asyncio.sleep(self.waits[min(made, len(self.waits) - 1)])


class MCPTools:
    def recorder(self, host: str, port: int, tool: str) -> Recorder:
        """A run's way to its record tool, on one connection (Recorder)."""
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def connect():
            async with self._session(host, port) as session:
                yield lambda name, arguments: self._call(session, name, arguments)

        return Recorder(connect, tool)

    async def healthy(self, host: str, port: int, path: str, timeout_seconds: int) -> bool:
        """Whether its healthcheck answers 2xx within the time, asked once a second."""
        import asyncio
        import time

        import httpx

        until = time.monotonic() + timeout_seconds
        async with httpx.AsyncClient(timeout=5) as http:
            while True:
                try:
                    if (await http.get(f"http://{host}:{port}{path}")).is_success:
                        return True
                except httpx.HTTPError:
                    pass
                if time.monotonic() >= until:
                    return False
                await asyncio.sleep(1)

    async def list_tools(self, host: str, port: int) -> list[dict[str, Any]]:
        async with self._session(host, port) as session:
            result = await session.list_tools()
        return [{"name": tool.name, "description": tool.description or "", "schema": tool.input_schema or {"type": "object"}} for tool in result.tools]

    async def call(self, host: str, port: int, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """The result's text, cut to a size the model can take, and whether it's an error."""
        async with self._session(host, port) as session:
            return await self._call(session, name, arguments)

    async def _call(self, session: Any, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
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
