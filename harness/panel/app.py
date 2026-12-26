"""The admin panel, on the local network only: signed in with a password for now (the user's
choice, 2026-12-23), over HTTPS with a certificate it makes for itself, so the password never
crosses the Wi-Fi in plain text.

The first password is set with a one-time setup code the panel writes to its log, so nobody else
on the network can claim it first. Only the password's Argon2 hash is kept. Wrong attempts are
slowed down, and sessions expire.

Everything else is passed to the manager, with a token only the panel holds.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import ipaddress
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

log = logging.getLogger("harness.panel")

# Built from ui/ inside the Docker image (Tailwind, DaisyUI and Lit): the page, one script, one stylesheet.
STATIC = Path(__file__).parent / "static"
SESSION_SECONDS = 12 * 3600
COOKIE = "harness_session"


class PasswordBody(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=100)


class Throttle:
    """After 5 wrong attempts from one address, each next one waits twice as long, up to 15 minutes."""

    def __init__(self) -> None:
        self.failures: dict[str, tuple[int, float]] = {}

    def wait(self, address: str) -> float:
        count, last = self.failures.get(address, (0, 0.0))
        if count < 5:
            return 0.0
        delay = min(2 ** (count - 5), 900)
        return max(0.0, last + delay - time.monotonic())

    def fail(self, address: str) -> None:
        count, _ = self.failures.get(address, (0, 0.0))
        self.failures[address] = (count + 1, time.monotonic())

    def clear(self, address: str) -> None:
        self.failures.pop(address, None)


def make_certificate(folder: Path, hosts: list[str]) -> tuple[Path, Path]:
    """The panel's certificate for its names (PANEL_HOSTS), made once and kept. Renewed when the
    names change, with the same key, so a pin of it (sha256//...) stays the same."""
    cert, key = folder / "cert.pem", folder / "key.pem"
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    names: list[x509.GeneralName] = []
    for host in hosts:
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            names.append(x509.DNSName(host))
    if cert.exists() and key.exists():
        kept = x509.load_pem_x509_certificate(cert.read_bytes()).extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        if set(kept) == set(names):
            return cert, key
        private = serialization.load_pem_private_key(key.read_bytes(), password=None)
    else:
        private = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "harness panel")])
    start = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=5)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(subject).public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start).not_valid_after(start + dt.timedelta(days=820))  # Apple's limit is 825
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(private, hashes.SHA256())
    )
    key.write_bytes(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    key.chmod(0o600)
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return cert, key


def create_app(folder: Path, manager_url: str, token: str, client: httpx.AsyncClient | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    hasher = PasswordHasher()
    password_file = folder / "password.argon2"
    code_file = folder / "setup-code"
    sessions: dict[str, float] = {}
    throttle = Throttle()
    http = client or httpx.AsyncClient(timeout=60)

    if not password_file.exists() and not code_file.exists():
        code_file.write_text(secrets.token_hex(4))
        code_file.chmod(0o600)
    if code_file.exists() and not password_file.exists():
        log.warning("No password is set. Setup code: %s", code_file.read_text().strip())

    def signed_in(request: Request) -> bool:
        session = request.cookies.get(COOKIE, "")
        expires = sessions.get(session)
        if expires is None or expires < time.time():
            sessions.pop(session, None)
            return False
        return True

    def start_session(response: Response) -> None:
        session = secrets.token_urlsafe(32)
        sessions[session] = time.time() + SESSION_SECONDS
        response.set_cookie(COOKIE, session, max_age=SESSION_SECONDS, secure=True, httponly=True, samesite="strict", path="/")

    def address(request: Request) -> str:
        return caller(request.client.host, request.client.port) if request.client else "unknown"

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/static/{name}")
    def static(name: str) -> FileResponse:
        if name not in ("app.js", "app.css"):
            raise HTTPException(404)
        return FileResponse(STATIC / name)

    @app.get("/auth/state")
    def auth_state(request: Request) -> dict[str, bool]:
        return {"setup_needed": not password_file.exists(), "signed_in": signed_in(request)}

    @app.post("/auth/setup")
    def setup(body: PasswordBody, request: Request) -> Response:
        if password_file.exists():
            raise HTTPException(409, "A password is already set.")
        wait = throttle.wait(address(request))
        if wait:
            raise HTTPException(429, f"Too many attempts. Try again in {int(wait) + 1} seconds.")
        expected = code_file.read_text().strip() if code_file.exists() else ""
        if not expected or not hmac.compare_digest((body.code or "").strip(), expected):
            throttle.fail(address(request))
            raise HTTPException(403, "That isn't the setup code.")
        if len(body.password) < 12:
            raise HTTPException(400, "Use at least 12 characters.")
        password_file.write_text(hasher.hash(body.password))
        password_file.chmod(0o600)
        code_file.unlink(missing_ok=True)
        response = JSONResponse({"signed_in": True})
        start_session(response)
        return response

    @app.post("/auth/login")
    def login(body: PasswordBody, request: Request) -> Response:
        wait = throttle.wait(address(request))
        if wait:
            raise HTTPException(429, f"Too many attempts. Try again in {int(wait) + 1} seconds.")
        if not password_file.exists():
            raise HTTPException(409, "Set a password first.")
        try:
            hasher.verify(password_file.read_text().strip(), body.password)
        except VerifyMismatchError:
            throttle.fail(address(request))
            raise HTTPException(403, "That isn't the password.") from None
        throttle.clear(address(request))
        response = JSONResponse({"signed_in": True})
        start_session(response)
        return response

    @app.post("/auth/logout")
    def logout(request: Request) -> Response:
        sessions.pop(request.cookies.get(COOKIE, ""), None)
        response = JSONResponse({"signed_in": False})
        response.delete_cookie(COOKIE, path="/")
        return response

    @app.api_route("/api/{path:path}", methods=["GET", "POST"])
    async def proxy(path: str, request: Request) -> Response:
        if not signed_in(request):
            raise HTTPException(401, "Sign in first.")
        # Changes must come from the panel's own script, never a form on another site.
        if request.method != "GET" and request.headers.get("x-harness") != "1":
            raise HTTPException(403, "Refused.")
        body = await request.body()
        try:
            upstream = await http.request(
                request.method, f"{manager_url}/api/{path}", content=body or None,
                headers={"authorization": f"Bearer {token}", "content-type": "application/json"},
            )
        except httpx.HTTPError:
            raise HTTPException(502, "The manager isn't answering.") from None
        return Response(upstream.content, status_code=upstream.status_code, media_type="application/json")

    # The config API (harness/api.py), passed on to the manager as it's called: with the caller's
    # own token, not the panel's, which the manager checks. Wrong tokens are slowed down here, by
    # address, as wrong passwords are. No cookie counts, so no other site's page can call it.
    api_throttle = Throttle()

    @app.api_route("/apis/{path:path}", methods=["GET", "PUT", "POST", "DELETE"])
    async def config_api(path: str, request: Request) -> Response:
        wait = api_throttle.wait(address(request))
        if wait:
            raise HTTPException(429, f"Too many wrong tokens. Try again in {int(wait) + 1} seconds.")
        headers = {"authorization": request.headers.get("authorization", ""), "content-type": request.headers.get("content-type", "application/octet-stream")}
        try:
            upstream = await http.request(request.method, f"{manager_url}/apis/{path}", params=request.query_params, content=await request.body() or None, headers=headers)
        except httpx.HTTPError:
            raise HTTPException(502, "The manager isn't answering.") from None
        if upstream.status_code == 401:
            api_throttle.fail(address(request))
        return Response(upstream.content, status_code=upstream.status_code, media_type=upstream.headers.get("content-type", "application/json"))

    return app


# Behind the edge relay (harness/relay.py), the panel has no way out: every connection reaches it
# from the relay, which first says who connected (a PROXY protocol line). The panel's front reads
# that and passes the rest to its own server on 127.0.0.1, remembering which of its connections is
# whose, so wrong passwords are still slowed down by the caller's own address.
CALLERS: dict[int, str] = {}


def caller(host: str, port: int) -> str:
    return CALLERS.get(port, host) if host == "127.0.0.1" else host


async def front(listen_port: int, inner_port: int) -> asyncio.AbstractServer:
    from harness.relay import join, parse_proxy_line

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=10)
        except (asyncio.TimeoutError, ValueError, ConnectionError):
            writer.close()
            return
        who = parse_proxy_line(line)
        if who is None:
            writer.close()
            return
        try:
            inner = await asyncio.open_connection("127.0.0.1", inner_port)
        except OSError:
            writer.close()
            return
        port = inner[1].get_extra_info("sockname")[1]
        CALLERS[port] = who
        try:
            await join((reader, writer), inner)
        finally:
            CALLERS.pop(port, None)

    return await asyncio.start_server(handle, "0.0.0.0", listen_port)


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    folder = Path(os.environ.get("PANEL_DIR", "/panel"))
    token = os.environ.get("HARNESS_MANAGER_TOKEN", "")
    if not token:
        raise SystemExit("HARNESS_MANAGER_TOKEN isn't set.")
    hosts = [host.strip() for host in os.environ.get("PANEL_HOSTS", "localhost").split(",") if host.strip()]
    cert, key = make_certificate(folder, hosts)
    app = create_app(folder, os.environ.get("HARNESS_MANAGER_URL", "http://harness-manager:8100"), token)
    if not os.environ.get("PANEL_BEHIND_RELAY"):
        uvicorn.run(app, host="0.0.0.0", port=8443, ssl_certfile=str(cert), ssl_keyfile=str(key), log_level="info", access_log=False)
        return
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8444, ssl_certfile=str(cert), ssl_keyfile=str(key), log_level="info", access_log=False))

    async def both() -> None:
        outer = await front(8443, 8444)
        async with outer:
            await server.serve()

    asyncio.run(both())


if __name__ == "__main__":
    main()
