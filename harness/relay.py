"""A relay: passes TCP connections from where it listens to one fixed address, and nothing else. It
lets the manager and the panel sit on internal networks, with no way out to the internet (the plan's
"close the manager's and the panel's way out"; built 2026-12-26), while still reaching the one place
each needs: the agents' model server for the manager, and the local network for the panel.

    python -m harness.relay --listen 0.0.0.0:8000 --to http://192.0.2.20:8000/v1
    python -m harness.relay --listen 0.0.0.0:8443 --to harness-panel:8443 --proxy-protocol

It holds no secrets and reads nothing it passes (the panel's TLS ends in the panel). With
--proxy-protocol it first tells the far side who connected (a PROXY protocol v1 line), so the panel
can still slow down wrong passwords by the caller's own address.
"""

from __future__ import annotations

import argparse
import asyncio
import logging

log = logging.getLogger("harness.relay")
MOST = 256  # connections at once
CHUNK = 64 * 1024


def address(text: str) -> tuple[str, int]:
    """host:port, or a URL's host and port (its scheme's port if it names none)."""
    if "://" in text:
        from urllib.parse import urlsplit

        url = urlsplit(text)
        if not url.hostname:
            raise argparse.ArgumentTypeError(f"{text} names no host.")
        return url.hostname, url.port or {"http": 80, "https": 443}.get(url.scheme, 80)
    host, _, port = text.rpartition(":")
    if not host or not port.isdigit():
        raise argparse.ArgumentTypeError(f"{text} isn't host:port.")
    return host, int(port)


def proxy_line(peer: tuple, local: tuple) -> bytes:
    """A PROXY protocol v1 line saying who connected, and to where."""
    family = "TCP6" if ":" in peer[0] else "TCP4"
    return f"PROXY {family} {peer[0]} {local[0]} {peer[1]} {local[1]}\r\n".encode()


def parse_proxy_line(line: bytes) -> str | None:
    """The caller's address in a PROXY protocol v1 line, or None if it isn't one."""
    parts = line.decode("ascii", "replace").strip().split(" ")
    if len(parts) == 6 and parts[0] == "PROXY" and parts[1] in ("TCP4", "TCP6"):
        return parts[2]
    return None


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def join(a: tuple[asyncio.StreamReader, asyncio.StreamWriter], b: tuple[asyncio.StreamReader, asyncio.StreamWriter]) -> None:
    """Passes bytes both ways until either side closes."""
    await asyncio.gather(pipe(a[0], b[1]), pipe(b[0], a[1]))


async def serve(listen: tuple[str, int], to: tuple[str, int], proxy_protocol: bool = False) -> asyncio.AbstractServer:
    slots = asyncio.Semaphore(MOST)

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if slots.locked():
            writer.close()
            return
        async with slots:
            try:
                far = await asyncio.wait_for(asyncio.open_connection(*to), timeout=10)
            except (OSError, asyncio.TimeoutError) as error:
                log.warning("Couldn't reach %s:%s: %s", *to, error)
                writer.close()
                return
            if proxy_protocol:
                far[1].write(proxy_line(writer.get_extra_info("peername")[:2], writer.get_extra_info("sockname")[:2]))
            await join((reader, writer), far)

    return await asyncio.start_server(handle, *listen)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m harness.relay")
    parser.add_argument("--listen", type=address, required=True)
    parser.add_argument("--to", type=address, required=True)
    parser.add_argument("--proxy-protocol", action="store_true", help="tell the far side who connected first")
    args = parser.parse_args()

    async def run() -> None:
        server = await serve(args.listen, args.to, args.proxy_protocol)
        log.info("Relaying %s:%s to %s:%s.", *args.listen, *args.to)
        async with server:
            await server.serve_forever()

    asyncio.run(run())


if __name__ == "__main__":
    main()
