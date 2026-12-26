"""The relays the manager and the panel reach out through (harness/relay.py), and the panel's front."""

import asyncio

import pytest

from harness import relay
from harness.panel import app as panel


def test_a_relay_goes_to_a_url_or_an_address():
    assert relay.address("http://192.0.2.20:8000/v1") == ("192.0.2.20", 8000)
    assert relay.address("https://models.example/v1") == ("models.example", 443)
    assert relay.address("harness-panel:8443") == ("harness-panel", 8443)


def test_proxy_lines_say_who_connected():
    line = relay.proxy_line(("192.168.1.50", 51000), ("172.30.250.30", 8443))
    assert line == b"PROXY TCP4 192.168.1.50 172.30.250.30 51000 8443\r\n"
    assert relay.parse_proxy_line(line) == "192.168.1.50"
    assert relay.parse_proxy_line(b"GET / HTTP/1.1\r\n") is None


async def echo_server():
    async def handle(reader, writer):
        while data := await reader.read(1024):
            writer.write(data)
            await writer.drain()
        writer.close()

    return await asyncio.start_server(handle, "127.0.0.1", 0)


async def test_a_relay_passes_bytes_both_ways():
    far = await echo_server()
    to = far.sockets[0].getsockname()[:2]
    near = await relay.serve(("127.0.0.1", 0), to)
    reader, writer = await asyncio.open_connection(*near.sockets[0].getsockname()[:2])
    writer.write(b"hello")
    await writer.drain()
    assert await reader.readexactly(5) == b"hello"
    writer.close()
    near.close()
    far.close()


async def test_the_panels_front_knows_each_caller_by_its_relays_line():
    seen = []

    async def inner(reader, writer):
        data = await reader.read(5)  # (as uvicorn does: who's calling is asked once a request comes)
        seen.append(panel.caller(*writer.get_extra_info("peername")[:2]))
        writer.write(data)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(inner, "127.0.0.1", 0)
    inner_port = server.sockets[0].getsockname()[1]
    front = await panel.front(0, inner_port)
    reader, writer = await asyncio.open_connection("127.0.0.1", front.sockets[0].getsockname()[1])
    writer.write(b"PROXY TCP4 192.168.1.50 172.30.250.20 51000 8443\r\nhello")
    await writer.drain()
    assert await reader.readexactly(5) == b"hello"
    assert seen == ["192.168.1.50"]
    writer.close()
    front.close()
    server.close()


async def test_the_panels_front_drops_a_connection_without_a_line():
    front = await panel.front(0, 1)
    reader, writer = await asyncio.open_connection("127.0.0.1", front.sockets[0].getsockname()[1])
    writer.write(b"GET / HTTP/1.1\r\n")
    await writer.drain()
    assert await asyncio.wait_for(reader.read(), 5) == b""
    front.close()


def test_the_manager_reaches_its_model_through_the_relay():
    from harness.manager import Settings

    env = {"HARNESS_MODEL_URL": "http://192.0.2.20:8000/v1", "HARNESS_MODEL": "m", "HARNESS_REVIEWER_URL": "http://r:8000/v1",
           "HARNESS_REVIEWER_MODEL": "r", "HARNESS_MANAGER_TOKEN": "t", "HARNESS_MODEL_RELAY": "harness-model-relay:8000"}
    assert Settings(env).model_url == "http://harness-model-relay:8000/v1"
