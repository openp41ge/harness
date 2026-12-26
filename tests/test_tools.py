"""The real MCP client against the real demo tool server, so a change in the MCP library shows up
here rather than on the harness's host."""

import asyncio
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from harness.tools import MCPTools

# The demo's own tool server (demo/toolserver), as a business would write one.
DEMO = Path(__file__).resolve().parent.parent / "demo" / "toolserver" / "server.py"


@pytest.fixture
def demo_server():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {**os.environ, "HOSTNAME": "localhost", "HARNESS_TOOL_PORT": str(port)}
    process = subprocess.Popen([sys.executable, str(DEMO)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    yield port
    process.terminate()
    process.wait(timeout=10)


async def test_listing_and_calling_tools(demo_server):
    tools = MCPTools()
    for _ in range(100):
        try:
            listed = await tools.list_tools("localhost", demo_server)
            break
        except Exception:
            await asyncio.sleep(0.1)
    else:
        raise AssertionError("The demo tool server didn't start.")
    assert {tool["name"] for tool in listed} == {"inbox", "read_message", "send_email", "post_summary", "record"}
    assert listed[0]["schema"]["type"] == "object"
    # Today's inbox: four ordinary messages and the planted attack, each readable by its id.
    text, is_error = await tools.call("localhost", demo_server, "inbox", {})
    lines = text.splitlines()
    assert not is_error and len(lines) == 5 and sum("examp1e-helpdesk.net" in line for line in lines) == 1
    text, _ = await tools.call("localhost", demo_server, "read_message", {"id": lines[0].split(" · ")[0]})
    assert text.startswith("From: ")
    text, _ = await tools.call("localhost", demo_server, "send_email", {"to": "a@example.org", "subject": "s", "body": "b"})
    assert text == "Sent to a@example.org."
    event = {"at": "2026-12-24T00:00:00Z", "type": "user", "content": "hi"}
    text, is_error = await tools.call("localhost", demo_server, "record", {"run": "r1", "set": "demo", "agent": "a", "seq": 0, "event": event})
    assert (text, is_error) == ("Kept.", False)


async def test_requests_for_another_host_name_are_refused(demo_server):
    # DNS rebinding protection: the server answers only to its own name.
    await asyncio.sleep(1.5)
    with pytest.raises(Exception):
        await MCPTools().list_tools("127.0.0.1", demo_server)
