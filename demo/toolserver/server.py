"""The demo's tool server: a business's tool server, as small as one can be. It needs no credentials,
and keeps its notes and records only in memory, so nothing it's given outlives it.

It's an MCP server over streamable HTTP on port 8000 (HARNESS_TOOL_PORT), answering only requests
addressed to its own container's name, as the manager sends them, with a healthcheck at /health
and a record tool that keeps a repeated run and seq once: what the harness asks of every tool
server (see packages/harness-compat-test-utils, which checks it). Copy it to start a business's own.
"""

from __future__ import annotations

import os
from collections import deque
from datetime import datetime
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

server = MCPServer("demo")
notes: list[tuple[str, str]] = []
records: deque = deque(maxlen=1000)


@server.custom_route("/health", methods=["GET"], include_in_schema=False)
async def health(request):
    """Its healthcheck: up as soon as it answers, as it holds nothing to wait for."""
    from starlette.responses import PlainTextResponse

    return PlainTextResponse("ok")


@server.tool()
def now(timezone: str = "Europe/London") -> str:
    """The current date and time in a time zone, such as Europe/London."""
    return datetime.now(ZoneInfo(timezone)).strftime("%A %d %B %Y, %H:%M:%S %Z")


@server.tool()
def save_note(title: str, text: str) -> str:
    """Saves a short note, kept until the tool server restarts."""
    notes.append((title[:200], text[:5000]))
    return f"Saved. {len(notes)} notes kept."


@server.tool()
def list_notes() -> str:
    """Lists the notes saved so far."""
    return "\n\n".join(f"# {title}\n{text}" for title, text in notes) or "No notes yet."


@server.tool()
def record(run: str, set: str, agent: str, seq: int, event: dict) -> str:
    """Takes one event of a run's record from the manager (the model is never offered it). This
    demo keeps the last 1,000 in memory; a business's would send them to its own store. An event sent
    again (the same run and seq, as the manager does when it isn't sure the first arrived) is kept
    once."""
    if any(r["run"] == run and r["seq"] == seq for r in records):
        return "Kept already."
    records.append({"run": run, "set": set, "agent": agent, "seq": seq, "event": event})
    return "Kept."


if __name__ == "__main__":
    # Only requests addressed to this container's own name, as the manager sends them.
    hostname = os.environ.get("HOSTNAME", "localhost")
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=[f"{hostname}:*"], allowed_origins=[])
    server.run(transport="streamable-http", host="0.0.0.0", port=int(os.environ.get("HARNESS_TOOL_PORT", "8000")),
               stateless_http=True, transport_security=security)
