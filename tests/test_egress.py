"""The egress relay (harness/egress.py): a tool server reaches only the hosts its config lists."""

import asyncio
import ssl
import tempfile
from pathlib import Path

import pytest

from harness.egress import Link, Relay, allowed, server_name, usable


def client_hello(host: str) -> bytes:
    """A real ClientHello naming host, as a TLS client sends it first."""
    context = ssl.create_default_context()
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    tls = context.wrap_bio(incoming, outgoing, server_hostname=host)
    with pytest.raises(ssl.SSLWantReadError):
        tls.do_handshake()
    return outgoing.read()


def test_only_listed_hosts_and_ports_are_allowed():
    hosts = ("logging.googleapis.com:443", "*.example.com:8443")
    assert allowed("logging.googleapis.com", 443, hosts) and allowed("LOGGING.googleapis.com.", 443, hosts)
    assert not allowed("logging.googleapis.com", 80, hosts)
    assert not allowed("evil.com", 443, hosts) and not allowed("googleapis.com", 443, hosts)
    assert allowed("a.example.com", 8443, hosts) and allowed("a.b.example.com", 8443, hosts)
    assert not allowed("example.com", 8443, hosts) and not allowed("notexample.com", 8443, hosts)


def test_the_hosts_own_and_the_clouds_metadata_addresses_are_never_reached():
    for address in ("127.0.0.1", "169.254.169.254", "::1", "0.0.0.0", "::ffff:127.0.0.1", "fe80::1", "224.0.0.1"):
        assert not usable(address), address
    for address in ("8.8.8.8", "10.0.0.5", "192.168.1.20", "2001:4860:4860::8888"):
        assert usable(address), address


def test_the_host_a_tls_handshake_names_is_read():
    assert server_name(client_hello("logging.googleapis.com")) == "logging.googleapis.com"
    assert server_name(b"GET / HTTP/1.1\r\n\r\n") is None
    assert server_name(b"\x16\x03\x01\x00") is None


async def start(relay: Relay, rules: dict):
    relay.rules = rules
    server = await asyncio.start_server(relay.serve, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def echo_server():
    async def echo(reader, writer):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        writer.close()
    server = await asyncio.start_server(echo, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def connect(relay_port: int, target: str) -> tuple[bytes, asyncio.StreamReader, asyncio.StreamWriter]:
    reader, writer = await asyncio.open_connection("127.0.0.1", relay_port)
    writer.write(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    await writer.drain()
    return await reader.readuntil(b"\r\n\r\n"), reader, writer


async def test_a_listed_host_is_relayed_and_counted_and_others_refused():
    relay = Relay(allow_loopback=True)
    upstream, upstream_port = await echo_server()
    server, port = await start(relay, {"127.0.0.1": {"set": "shop", "tool": "logs", "hosts": (f"localhost:{upstream_port}",)}})
    async with upstream, server:
        answer, reader, writer = await connect(port, f"localhost:{upstream_port}")
        assert answer.startswith(b"HTTP/1.1 200")
        writer.write(b"hello")
        assert await reader.readexactly(5) == b"hello"
        writer.close()
        answer, *_ = await connect(port, "evil.example.net:443")
        assert answer.startswith(b"HTTP/1.1 403")
        answer, *_ = await connect(port, f"localhost:{upstream_port + 1}")
        assert answer.startswith(b"HTTP/1.1 403")
        await asyncio.sleep(0.1)
        seen = relay.snapshot("127.0.0.1")
        assert [(c["host"], c["allowed"]) for c in seen] == [("localhost", True), ("evil.example.net", False), ("localhost", False)]
        assert seen[0]["up"] == 5 and seen[0]["down"] == 5 and seen[1]["reason"] == "not in its list"


async def test_an_address_with_no_rule_and_loopback_addresses_are_refused():
    upstream, upstream_port = await echo_server()
    relay = Relay()  # loopback not allowed: as in the harness
    server, port = await start(relay, {"127.0.0.1": {"set": "shop", "tool": "logs", "hosts": (f"localhost:{upstream_port}",)}})
    async with upstream, server:
        answer, *_ = await connect(port, f"localhost:{upstream_port}")
        assert answer.startswith(b"HTTP/1.1 403")
        assert relay.snapshot("127.0.0.1")[0]["reason"] == "it names an address no tool server may reach"
        relay.rules = {}
        answer, *_ = await connect(port, f"localhost:{upstream_port}")
        assert answer.startswith(b"HTTP/1.1 403")


async def test_a_tls_port_must_name_the_host_it_connected_to():
    relay = Relay(allow_loopback=True)
    upstream, upstream_port = await echo_server()
    relay.tls_ports = {upstream_port}
    server, port = await start(relay, {"127.0.0.1": {"set": "shop", "tool": "logs", "hosts": (f"localhost:{upstream_port}",)}})
    async with upstream, server:
        # Fronting: a listed host connected to, another named inside.
        answer, reader, writer = await connect(port, f"localhost:{upstream_port}")
        assert answer.startswith(b"HTTP/1.1 200")
        writer.write(client_hello("paste.example.net"))
        assert await reader.read() == b""
        answer, reader, writer = await connect(port, f"localhost:{upstream_port}")
        hello = client_hello("localhost")
        writer.write(hello)
        assert await reader.readexactly(len(hello)) == hello
        writer.close()
        await asyncio.sleep(0.1)
        seen = relay.snapshot("127.0.0.1")
        assert not seen[0]["allowed"] and seen[0]["reason"] == "its TLS named another host"
        assert seen[1]["allowed"]


async def test_the_manager_sends_rules_and_asks_and_without_it_everything_is_refused():
    relay = Relay()
    path = str(Path(tempfile.mkdtemp(dir="/tmp")) / "socket")
    control = await asyncio.start_unix_server(relay.control, path)
    async with control:
        link = Link(path)
        link.set_rule("10.1.0.2", "shop", "logs", ("logging.googleapis.com:443",))
        link.set_rule("10.1.0.3", "shop", "logs", ("logging.googleapis.com:443",))  # moved: the old address goes
        assert await link.snapshot("10.1.0.3") == []
        assert relay.rules == {"10.1.0.3": {"set": "shop", "tool": "logs", "hosts": ("logging.googleapis.com:443",)}}
        link.writer.close()
        await asyncio.sleep(0.1)
        assert relay.rules == {}
        # It connects again, sending the rules first.
        assert await link.snapshot("10.1.0.3") == [] and "10.1.0.3" in relay.rules
        link.writer.close()
    assert await Link(path + "-gone").snapshot("10.1.0.3") is None
