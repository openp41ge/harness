import httpx
import pytest
from fastapi.testclient import TestClient

from harness.launcher import AGENT_TEMPLATE, TOOL_TEMPLATE
from harness.panel.app import Throttle, create_app, make_certificate


def manager(request: httpx.Request) -> httpx.Response:
    assert request.headers["authorization"] == "Bearer token"
    return httpx.Response(200, json={"runs": []})


@pytest.fixture
def panel(tmp_path):
    app = create_app(tmp_path, "http://manager", "token", httpx.AsyncClient(transport=httpx.MockTransport(manager)))
    return TestClient(app, base_url="https://panel"), tmp_path


def test_the_first_password_needs_the_setup_code(panel):
    client, folder = panel
    assert client.get("/auth/state").json() == {"setup_needed": True, "signed_in": False}
    assert client.post("/auth/setup", json={"code": "wrong", "password": "a long password"}).status_code == 403
    code = (folder / "setup-code").read_text().strip()
    assert client.post("/auth/setup", json={"code": code, "password": "short"}).status_code == 400
    assert client.post("/auth/setup", json={"code": code, "password": "a long password"}).status_code == 200
    assert not (folder / "setup-code").exists()
    assert "a long password" not in (folder / "password.argon2").read_text()
    # Nobody can set it again.
    assert client.post("/auth/setup", json={"code": code, "password": "another password"}).status_code == 409


def test_the_api_needs_a_session_and_the_panels_own_header(panel):
    client, folder = panel
    assert client.get("/api/runs").status_code == 401
    code = (folder / "setup-code").read_text().strip()
    client.post("/auth/setup", json={"code": code, "password": "a long password"})
    assert client.get("/api/runs").json() == {"runs": []}
    assert client.post("/api/sets/demo/agents/a/runs", json={"message": "hi"}).status_code == 403
    client.post("/auth/logout")
    assert client.get("/api/runs").status_code == 401
    assert client.post("/auth/login", json={"password": "wrong password"}).status_code == 403
    assert client.post("/auth/login", json={"password": "a long password"}).status_code == 200


def test_wrong_passwords_are_slowed_down():
    throttle = Throttle()
    for _ in range(5):
        assert throttle.wait("a") == 0
        throttle.fail("a")
    assert throttle.wait("a") > 0
    assert throttle.wait("b") == 0


def test_the_certificate_names_the_panels_addresses(tmp_path):
    from cryptography import x509

    cert, key = make_certificate(tmp_path, ["192.0.2.10", "harness-host"])
    names = x509.load_pem_x509_certificate(cert.read_bytes()).extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert [str(ip) for ip in names.get_values_for_type(x509.IPAddress)] == ["192.0.2.10"]
    assert names.get_values_for_type(x509.DNSName) == ["harness-host"]
    assert oct(key.stat().st_mode & 0o777) == "0o600"


def test_the_certificate_is_renewed_for_new_names_with_the_same_key(tmp_path):
    from cryptography import x509

    cert, key = make_certificate(tmp_path, ["192.0.2.10", "harness-host"])
    first, kept_key = cert.read_bytes(), key.read_bytes()
    make_certificate(tmp_path, ["harness-host", "192.0.2.10"])  # the same names: kept as it is
    assert cert.read_bytes() == first
    make_certificate(tmp_path, ["harness.node.lan", "192.0.2.10"])
    renewed = x509.load_pem_x509_certificate(cert.read_bytes())
    assert renewed.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.DNSName) == ["harness.node.lan"]
    assert key.read_bytes() == kept_key  # so a pin of its key stays the same
    assert renewed.public_key() == x509.load_pem_x509_certificate(first).public_key()


def test_containers_are_sealed():
    assert AGENT_TEMPLATE["network_mode"] == "none"
    for template in (AGENT_TEMPLATE, TOOL_TEMPLATE):
        assert template["read_only"] and template["cap_drop"] == ["ALL"] and template["user"] == "65534:65534"
        assert "no-new-privileges:true" in template["security_opt"]
        assert "privileged" not in template and "volumes" not in template and template.get("network_mode") != "host"
