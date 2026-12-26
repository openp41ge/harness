"""The egress relay: a tool server's only way out, to the hosts its config lists (the user's choice,
2026-12-26; plans/2026-12-23-policies.md, the second layer).

A tool server with `egress` is on a network of its own with this relay and nothing else, internal,
and is told to use it as its proxy (HTTPS_PROXY). It speaks HTTP CONNECT: a connection is allowed
only to a host:port the tool server's rule lists, never to a loopback, link-local or other special
address (the cloud's metadata address among them), and to port 443 only when the TLS handshake
names the same host, so a listed host can't front for another. It sees where each connection goes
and how much moves each way, never what's in it.

It holds no secrets and keeps nothing on disk. The manager connects to its control socket, sends
the rules (each tool server's address, and its hosts) and asks what each tool server has
connected to, which it keeps in memory for a few minutes. When the manager's connection closes it
forgets the rules, so without the manager it refuses everything.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import itertools
import json
import logging
import os
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("harness.egress")

PORT = 3128
HEADERS_LIMIT = 8192
KEEP_SECONDS = 600  # how long a closed connection is remembered, for the manager to ask about
KEEP_COUNT = 500  # and at most this many a tool server
CONNECT_SECONDS = 15


def allowed(host: str, port: int, patterns: tuple[str, ...] | list[str]) -> bool:
    """Whether host:port is one of the patterns (config.parse_egress's "host:port", "*.domain:port")."""
    host = host.lower().rstrip(".")
    for pattern in patterns:
        name, _, wanted = pattern.rpartition(":")
        if int(wanted) != port:
            continue
        if name.startswith("*."):
            if host.endswith(name[1:]) and host != name[2:]:
                return True
        elif host == name:
            return True
    return False


def usable(address: str) -> bool:
    """An address a tool server may be connected to: none of the host's own, the cloud's metadata
    service's, or other special ones. (A business's private network is allowed: its hosts are
    listed by name.)"""
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved)


def server_name(record: bytes) -> str | None:
    """The host a TLS ClientHello names (its SNI), or None."""
    try:
        if record[0] != 22 or record[5] != 1:  # a handshake record, holding a ClientHello
            return None
        at = 5 + 4 + 2 + 32  # its header, version and random
        at += 1 + record[at]  # session id
        at += 2 + int.from_bytes(record[at:at + 2], "big")  # cipher suites
        at += 1 + record[at]  # compression methods
        end = at + 2 + int.from_bytes(record[at:at + 2], "big")
        at += 2
        while at + 4 <= end:
            kind, size = int.from_bytes(record[at:at + 2], "big"), int.from_bytes(record[at + 2:at + 4], "big")
            at += 4
            if kind == 0 and record[at + 2] == 0:  # server_name, of the host_name type
                length = int.from_bytes(record[at + 3:at + 5], "big")
                return record[at + 5:at + 5 + length].decode("ascii").lower().rstrip(".")
            at += size
    except (IndexError, UnicodeDecodeError):
        return None
    return None


@dataclass
class Connection:
    id: int
    host: str
    port: int
    allowed: bool
    reason: str = ""
    opened: float = field(default_factory=time.time)
    closed: float | None = None
    up: int = 0  # bytes the tool server sent
    down: int = 0  # bytes it was sent

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "host": self.host, "port": self.port, "allowed": self.allowed, "reason": self.reason,
                "opened": self.opened, "open": self.closed is None, "up": self.up, "down": self.down}


class Relay:
    def __init__(self, allow_loopback: bool = False):
        self.rules: dict[str, dict[str, Any]] = {}  # a tool server's address -> {set, tool, hosts}
        self.connections: dict[str, deque[Connection]] = {}
        self.ids = itertools.count(1)
        self.allow_loopback = allow_loopback  # for tests only
        self.tls_ports = {443}  # where the TLS handshake must name the host (tests use another)
        self.control_writer: asyncio.StreamWriter | None = None

    # MARK: What's been connected to

    def _remember(self, source: str, connection: Connection) -> None:
        kept = self.connections.setdefault(source, deque())
        kept.append(connection)
        cutoff = time.time() - KEEP_SECONDS
        while kept and (len(kept) > KEEP_COUNT or (kept[0].closed is not None and kept[0].closed < cutoff)):
            kept.popleft()

    def snapshot(self, source: str) -> list[dict[str, Any]]:
        return [c.as_dict() for c in self.connections.get(source, ())]

    # MARK: The tool servers' side

    async def serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        source = writer.get_extra_info("peername")[0]
        try:
            await self._serve(source, reader, writer)
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            pass
        finally:
            writer.close()

    async def _serve(self, source: str, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=CONNECT_SECONDS)
        if len(head) > HEADERS_LIMIT:
            return await self._answer(writer, 431, "Request headers too large")
        method, target, *_ = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
        if method != "CONNECT":
            return await self._answer(writer, 405, "Only CONNECT: use https")
        host, _, port_text = target.rpartition(":")
        host = host.strip("[]").lower().rstrip(".")
        if not host or not port_text.isdigit():
            return await self._answer(writer, 400, "CONNECT host:port")
        port = int(port_text)
        rule = self.rules.get(source)
        if rule is None:
            return await self._answer(writer, 403, "Not a tool server with a way out")
        connection = Connection(next(self.ids), host, port, False)
        self._remember(source, connection)
        if not allowed(host, port, rule["hosts"]):
            connection.reason, connection.closed = "not in its list", time.time()
            return await self._answer(writer, 403, f"{host}:{port} isn't in this tool server's list")
        try:
            infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=1)  # SOCK_STREAM
        except OSError:
            connection.reason, connection.closed = "no such host", time.time()
            return await self._answer(writer, 502, "No such host")
        addresses = [info[4][0] for info in infos if self.allow_loopback or usable(info[4][0])]
        if not addresses:
            connection.reason, connection.closed = "it names an address no tool server may reach", time.time()
            return await self._answer(writer, 403, "That host's address isn't one a tool server may reach")
        # The addresses checked are the ones connected to, so the name can't change in between.
        for address in dict.fromkeys(addresses):
            try:
                upstream_reader, upstream_writer = await asyncio.wait_for(asyncio.open_connection(address, port), timeout=CONNECT_SECONDS)
                break
            except (OSError, asyncio.TimeoutError):
                continue
        else:
            connection.reason, connection.closed = "couldn't connect", time.time()
            return await self._answer(writer, 502, "Couldn't connect")
        try:
            writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            await writer.drain()
            first = b""
            if port in self.tls_ports:
                header = await asyncio.wait_for(reader.readexactly(5), timeout=CONNECT_SECONDS)
                first = header + await reader.readexactly(int.from_bytes(header[3:5], "big"))
                named = server_name(first)
                if named != host:
                    connection.reason, connection.closed = "its TLS named another host" if named else "it wasn't TLS naming the host", time.time()
                    return
            connection.allowed = True
            if first:
                upstream_writer.write(first)
                connection.up += len(first)
            await asyncio.gather(self._pipe(reader, upstream_writer, connection, "up"), self._pipe(upstream_reader, writer, connection, "down"))
        finally:
            if connection.closed is None:
                connection.closed = time.time()
            upstream_writer.close()

    @staticmethod
    async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, connection: Connection, way: str) -> None:
        try:
            while data := await reader.read(65536):
                writer.write(data)
                setattr(connection, way, getattr(connection, way) + len(data))
                await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            try:
                writer.write_eof()
            except (OSError, RuntimeError):
                pass

    @staticmethod
    async def _answer(writer: asyncio.StreamWriter, status: int, reason: str) -> None:
        writer.write(f"HTTP/1.1 {status} {reason}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
        await writer.drain()

    # MARK: The manager's side

    async def control(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One manager at a time: a new connection takes over, and the rules go when it closes."""
        if self.control_writer is not None:
            self.control_writer.close()
        self.control_writer = writer
        try:
            while line := await reader.readline():
                request = json.loads(line)
                if request.get("op") == "rules":
                    self.rules = {address: {"set": r["set"], "tool": r["tool"], "hosts": tuple(r["hosts"])} for address, r in request["rules"].items()}
                    answer: dict[str, Any] = {"op": "rules", "count": len(self.rules)}
                elif request.get("op") == "snapshot":
                    answer = {"op": "snapshot", "connections": self.snapshot(request["source"])}
                else:
                    answer = {"op": "error", "error": "Unknown request."}
                writer.write((json.dumps({**answer, "req": request.get("req")}) + "\n").encode())
                await writer.drain()
        except (ConnectionError, ValueError, KeyError):
            pass
        finally:
            if self.control_writer is writer:
                self.control_writer = None
                self.rules = {}
                log.info("The manager went: refusing everything until it's back.")
            writer.close()


class Link:
    """The manager's end of the control socket. Without the relay, nothing can have been reached:
    a snapshot is then empty, as the relay refuses everything without the manager's rules."""

    def __init__(self, path: str):
        self.path = path
        self.rules: dict[str, dict[str, Any]] = {}
        self.lock = asyncio.Lock()
        self.reader: asyncio.StreamReader | None = None
        self.writer: asyncio.StreamWriter | None = None
        self.ids = itertools.count(1)

    def set_rule(self, address: str, set_name: str, tool: str, hosts: tuple[str, ...]) -> None:
        self.rules = {a: r for a, r in self.rules.items() if (r["set"], r["tool"]) != (set_name, tool)}
        self.rules[address] = {"set": set_name, "tool": tool, "hosts": list(hosts)}

    def drop_rule(self, set_name: str, tool: str) -> bool:
        """The tool server stopped: its address may be another's next. Says whether it had a rule."""
        kept = {a: r for a, r in self.rules.items() if (r["set"], r["tool"]) != (set_name, tool)}
        dropped = len(kept) != len(self.rules)
        self.rules = kept
        return dropped

    async def _ask(self, request: dict[str, Any]) -> dict[str, Any]:
        assert self.reader and self.writer
        request = {**request, "req": next(self.ids)}
        self.writer.write((json.dumps(request) + "\n").encode())
        await self.writer.drain()
        while True:
            answer = json.loads(await asyncio.wait_for(self.reader.readline(), timeout=10) or b"null")
            if answer is None:
                raise ConnectionError("The relay closed the connection.")
            if answer.get("req") == request["req"]:
                return answer

    async def _call(self, request: dict[str, Any]) -> dict[str, Any] | None:
        async with self.lock:
            for _ in range(2):
                try:
                    if self.writer is None or self.writer.is_closing():
                        self.reader, self.writer = await asyncio.open_unix_connection(self.path)
                        await self._ask({"op": "rules", "rules": self.rules})
                    return await self._ask(request)
                except (OSError, ConnectionError, ValueError, asyncio.TimeoutError):
                    if self.writer is not None:
                        self.writer.close()
                    self.reader = self.writer = None
            return None

    async def push(self) -> bool:
        return await self._call({"op": "rules", "rules": self.rules}) is not None

    async def snapshot(self, address: str) -> list[dict[str, Any]] | None:
        """What the tool server at address has connected to lately, or None if the relay can't be
        reached (when it refuses everything)."""
        answer = await self._call({"op": "snapshot", "source": address})
        return None if answer is None else answer["connections"]


def main() -> None:
    parser = argparse.ArgumentParser(description="The harness's egress relay.")
    parser.add_argument("--listen", default=f"0.0.0.0:{PORT}")
    parser.add_argument("--control", required=True, help="the control socket's path, for the manager")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    host, _, port = arguments.listen.rpartition(":")
    relay = Relay()

    async def run() -> None:
        if os.path.exists(arguments.control):
            os.unlink(arguments.control)
        control = await asyncio.start_unix_server(relay.control, arguments.control)
        os.chmod(arguments.control, 0o600)
        proxy = await asyncio.start_server(relay.serve, host, int(port))
        log.info("Relaying tool servers' connections on %s, to the hosts the manager allows.", arguments.listen)
        async with control, proxy:
            await asyncio.gather(control.serve_forever(), proxy.serve_forever())

    asyncio.run(run())


if __name__ == "__main__":
    main()
