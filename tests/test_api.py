"""The config API: manifests applied whole, a token per set, secrets write-only, images by digest."""

import json
import subprocess
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from harness import api, config, manifests
from harness.config import ConfigError
from harness.panel.app import create_app as create_panel

ROOT = Path(__file__).resolve().parent.parent
POLICIES = ROOT / "policies"
V1 = api.PREFIX
DIGEST = "registry.example.com/shop/logs@sha256:" + "a" * 64

SHOP = f"""
apiVersion: harness.openp41ge.dev/v1
kind: Set
metadata: {{name: shop}}
spec:
  description: An example shop.
  credentials: [registry, logs-reader]
---
apiVersion: harness.openp41ge.dev/v1
kind: ToolServer
metadata: {{name: logs, set: shop}}
spec:
  image: {DIGEST}
  pull_secret: registry
  tools: {{read_entries: read, record: record}}
  credentials: [logs-reader]
  healthcheck: {{path: /health}}
---
apiVersion: harness.openp41ge.dev/v1
kind: Agent
metadata: {{name: nightly, set: shop}}
spec:
  instructions: Check last night's logs.
  tools: [logs]
  record_to: logs.record
  triggers:
    - schedule: {{cron: "0 4 * * *"}}
"""


class Harness:
    def __init__(self, tmp_path: Path):
        self.config_dir = tmp_path / "config"
        self.config_dir.mkdir()
        self.pulled: list[tuple[str, dict | None]] = []
        self.gone: list[str] = []
        self.tokens = api.Tokens(tmp_path / "api")
        self.tokens.ensure_admin()
        self.secrets = api.Secrets(tmp_path / "secrets")
        self.configs = api.Configs(self.config_dir, POLICIES, self.secrets, lambda image, login: self.pulled.append((image, login)))
        app = FastAPI()
        app.include_router(api.router(self.tokens, self.secrets, self.configs, removing=self.gone.append))
        self.client = TestClient(app)
        self.admin = {"authorization": f"Bearer {(tmp_path / 'api' / 'admin-token').read_text().strip()}"}

    def set_token(self, set_name: str) -> dict[str, str]:
        answer = self.client.post(f"{V1}/sets/{set_name}/tokens", headers=self.admin)
        assert answer.status_code == 201, answer.text
        return {"authorization": f"Bearer {answer.json()['token']}"}


@pytest.fixture
def harness(tmp_path):
    h = Harness(tmp_path)
    assert h.client.post(f"{V1}/sets", json={"name": "shop"}, headers=h.admin).status_code == 201
    return h


def log(folder: Path) -> list[str]:
    return subprocess.run(["git", "-C", str(folder), "log", "--format=%s"], capture_output=True, text=True).stdout.splitlines()


def test_a_sets_manifests_are_applied_whole_and_committed_with_who_applied_them(harness):
    token = harness.set_token("shop")
    harness.client.put(f"{V1}/sets/shop/secrets/registry", content=json.dumps({"username": "ci", "password": "pw"}), headers=token)
    answer = harness.client.put(f"{V1}/sets/shop", content=SHOP, headers=token)
    assert answer.status_code == 200, answer.text
    assert answer.json()["applied"] and answer.json()["changes"] == {"added": ["Agent nightly", "ToolServer logs"], "changed": ["Set"], "removed": []}
    loaded = config.load(harness.config_dir, POLICIES)
    agent = loaded.agent("shop", "nightly")
    assert agent.schedule and agent.schedule.cron == "0 4 * * *"
    assert loaded.sets["shop"].tool_servers["logs"].pull_secret == "registry"
    # Pulled by digest, with the set's own login.
    assert harness.pulled == [(DIGEST, {"username": "ci", "password": "pw"})]
    token_id = token["authorization"].split("_")[1]
    assert log(harness.config_dir)[0] == f"Applied set shop (token {token_id}): 2 added, 1 changed, 0 removed"
    # Applying it again changes nothing.
    again = harness.client.put(f"{V1}/sets/shop", content=SHOP, headers=token)
    assert again.status_code == 200 and not again.json()["applied"]
    # And it reads back as manifests, triggers and all.
    back = list(yaml.safe_load_all(harness.client.get(f"{V1}/sets/shop", headers=token).text))
    assert [m["kind"] for m in back] == ["Set", "ToolServer", "Agent"]
    assert back[2]["spec"]["triggers"] == [{"schedule": {"cron": "0 4 * * *"}}]


def test_a_dry_run_changes_nothing_and_a_removal_needs_prune(harness):
    harness.secrets.put("shop", "registry", json.dumps({"username": "u", "password": "p"}).encode())
    dry = harness.client.put(f"{V1}/sets/shop?dryRun=true", content=SHOP, headers=harness.admin)
    assert dry.status_code == 200 and not dry.json()["applied"] and dry.json()["changes"]["added"]
    assert not (harness.config_dir / "sets" / "shop" / "agents").exists() and harness.pulled == []
    assert harness.client.put(f"{V1}/sets/shop", content=SHOP, headers=harness.admin).json()["applied"]
    without_agent = SHOP.rsplit("---", 1)[0]
    refused = harness.client.put(f"{V1}/sets/shop", content=without_agent, headers=harness.admin)
    assert refused.status_code == 409 and refused.json()["changes"]["removed"] == ["Agent nightly"]
    assert (harness.config_dir / "sets" / "shop" / "agents" / "nightly.yaml").exists()
    pruned = harness.client.put(f"{V1}/sets/shop?prune=true", content=without_agent, headers=harness.admin)
    assert pruned.status_code == 200 and not (harness.config_dir / "sets" / "shop" / "agents" / "nightly.yaml").exists()


def test_nothing_changes_when_anything_is_wrong(harness):
    harness.secrets.put("shop", "registry", b'{"username": "u", "password": "p"}')
    for wrong, said in [
        (SHOP.replace("tools: [logs]", "tools: [other]"), "no tool server"),
        (SHOP.replace(DIGEST, "registry.example.com/shop/logs:latest"), "by its digest"),
        (SHOP.replace("set: shop}}", "set: other}}", 1).replace("{name: logs, set: shop}", "{name: logs, set: other}"), "metadata.set must be shop"),
        (SHOP.replace("instructions:", "instrutions:"), "no setting instrutions"),
        (SHOP.split("---", 1)[1], "Give the Set shop"),
        (SHOP.replace("apiVersion: harness.openp41ge.dev/v1", "apiVersion: v2", 1), "apiVersion"),
    ]:
        answer = harness.client.put(f"{V1}/sets/shop", content=wrong, headers=harness.admin)
        assert answer.status_code == 400 and said in answer.json()["detail"], (said, answer.text)
    assert not (harness.config_dir / "sets" / "shop" / "agents").exists()


def test_an_image_that_cant_be_pulled_fails_the_apply(harness):
    def fail(image, login):
        raise RuntimeError("not found")
    harness.configs.pull = fail
    harness.secrets.put("shop", "registry", b'{"username": "u", "password": "p"}')
    answer = harness.client.put(f"{V1}/sets/shop", content=SHOP, headers=harness.admin)
    assert answer.status_code == 400 and "couldn't be pulled" in answer.json()["detail"]
    assert not (harness.config_dir / "sets" / "shop" / "tools").exists()
    # And without its pull secret, it isn't tried.
    harness.secrets.delete("shop", "registry")
    assert "send its pull secret" in harness.client.put(f"{V1}/sets/shop", content=SHOP, headers=harness.admin).json()["detail"]


def test_a_sets_token_reaches_its_own_set_only(harness):
    assert harness.client.post(f"{V1}/sets", json={"name": "other"}, headers=harness.admin).status_code == 201
    token = harness.set_token("shop")
    assert harness.client.get(f"{V1}/sets", headers=token).json() == {"sets": ["shop"]}
    assert harness.client.get(f"{V1}/sets/other", headers=token).status_code == 403
    assert harness.client.put(f"{V1}/sets/other/secrets/key", content=b"x", headers=token).status_code == 403
    # Only the admin makes sets and tokens.
    assert harness.client.post(f"{V1}/sets", json={"name": "mine"}, headers=token).status_code == 403
    assert harness.client.post(f"{V1}/sets/shop/tokens", headers=token).status_code == 403
    assert harness.client.delete(f"{V1}/sets/shop", headers=token).status_code == 403
    assert harness.client.get(f"{V1}/sets", headers={"authorization": "Bearer hst_00000000_" + "x" * 43}).status_code == 401
    assert harness.client.get(f"{V1}/sets").status_code == 401


def test_tokens_are_kept_as_hashes_and_can_be_revoked(harness, tmp_path):
    token = harness.set_token("shop")
    secret = token["authorization"].removeprefix("Bearer ")
    assert secret not in (tmp_path / "api" / "tokens.json").read_text()
    assert oct((tmp_path / "api" / "tokens.json").stat().st_mode & 0o777) == "0o600"
    assert oct((tmp_path / "api" / "admin-token").stat().st_mode & 0o777) == "0o600"
    token_id = secret.split("_")[1]
    assert harness.client.get(f"{V1}/sets/shop/tokens", headers=harness.admin).json()["tokens"][0]["id"] == token_id
    assert harness.client.delete(f"{V1}/sets/shop/tokens/{token_id}", headers=harness.admin).status_code == 200
    assert harness.client.get(f"{V1}/sets", headers=token).status_code == 401


def test_a_sets_token_expires(harness, tmp_path, monkeypatch):
    # Chosen as it's made, up to a year, as GitLab's (the user's choice, 2026-12-27); 30 days unless said.
    import time as clock

    answer = harness.client.post(f"{V1}/sets/shop/tokens", json={"label": "its push", "days": 90}, headers=harness.admin).json()
    assert 90 * api.DAY - 5 <= answer["expires"] - clock.time() <= 90 * api.DAY
    plain = harness.client.post(f"{V1}/sets/shop/tokens", headers=harness.admin).json()
    assert 30 * api.DAY - 5 <= plain["expires"] - clock.time() <= 30 * api.DAY
    short = harness.client.post(f"{V1}/sets/shop/tokens", json={"hours": 1}, headers=harness.admin).json()
    assert short["expires"] - clock.time() <= 3600
    for wrong in ({"days": 366}, {"days": 0}, {"hours": 25}, {"days": 1, "hours": 1}):
        assert harness.client.post(f"{V1}/sets/shop/tokens", json=wrong, headers=harness.admin).status_code == 422, wrong
    token = {"authorization": f"Bearer {short['token']}"}
    assert harness.client.get(f"{V1}/sets/shop/secrets", headers=token).status_code == 200
    # An hour on, it's refused as a wrong one is, and listed as expired for a week, then forgotten.
    now = clock.time()
    monkeypatch.setattr(api.time, "time", lambda: now + 3601)
    assert harness.client.get(f"{V1}/sets/shop/secrets", headers=token).status_code == 401
    listed = {t["id"]: t for t in harness.tokens.list("shop")}
    assert listed[short["id"]]["expired"] is True and listed[answer["id"]]["expired"] is False
    monkeypatch.setattr(api.time, "time", lambda: now + 3601 + api.EXPIRED_SHOWN)
    assert short["id"] not in {t["id"] for t in harness.tokens.list("shop")}


def test_a_token_kept_from_before_tokens_expired_lasts_a_year_from_when_it_was_made(harness, tmp_path):
    token = harness.set_token("shop")
    path = tmp_path / "api" / "tokens.json"
    kept = json.loads(path.read_text())
    for entry in kept.values():
        del entry["expires"]
        entry["made"] -= 366 * api.DAY
    path.write_text(json.dumps(kept))
    assert harness.client.get(f"{V1}/sets/shop/secrets", headers=token).status_code == 401
    for entry in kept.values():
        entry["made"] += 2 * api.DAY
    path.write_text(json.dumps(kept))
    assert harness.client.get(f"{V1}/sets/shop/secrets", headers=token).status_code == 200


def test_secrets_are_write_only(harness, tmp_path):
    token = harness.set_token("shop")
    assert harness.client.put(f"{V1}/sets/shop/secrets/logs-reader", content=b"the key", headers=token).status_code == 200
    listed = harness.client.get(f"{V1}/sets/shop/secrets", headers=token).json()["secrets"]
    assert [s["name"] for s in listed] == ["logs-reader"] and listed[0]["set"] and "the key" not in json.dumps(listed)
    assert (tmp_path / "secrets" / "shop" / "logs-reader").read_bytes() == b"the key"
    assert oct((tmp_path / "secrets" / "shop").stat().st_mode & 0o777) == "0o700"
    assert harness.client.put(f"{V1}/sets/shop/secrets/logs-reader", content=b"x" * (65 * 1024), headers=token).status_code == 400
    assert harness.client.put(f"{V1}/sets/shop/secrets/..", content=b"x", headers=token).status_code in (400, 404)
    assert harness.client.delete(f"{V1}/sets/shop/secrets/logs-reader", headers=token).status_code == 200
    assert not (tmp_path / "secrets" / "shop" / "logs-reader").exists()
    # Never committed.
    assert "logs-reader" not in subprocess.run(["git", "-C", str(harness.config_dir), "ls-files"], capture_output=True, text=True).stdout


def test_removing_a_set_takes_its_secrets_and_tokens(harness, tmp_path):
    token = harness.set_token("shop")
    harness.secrets.put("shop", "logs-reader", b"k")
    assert harness.client.delete(f"{V1}/sets/shop", headers=harness.admin).status_code == 200
    assert harness.gone == ["shop"]
    assert not (harness.config_dir / "sets" / "shop").exists() and not (tmp_path / "secrets" / "shop").exists()
    assert harness.client.get(f"{V1}/sets", headers=token).status_code == 401
    assert log(harness.config_dir)[0] == "Removed set shop (admin)"


def test_todays_files_map_onto_manifests_and_back():
    example = ROOT / "tests" / "fixtures" / "config" / "sets" / "demo"
    files = {p.relative_to(example).as_posix(): p.read_bytes() for p in example.rglob("*.yaml")}
    back = manifests.from_files("demo", files)
    again = manifests.to_files(manifests.parse(manifests.dump(back), "demo"))
    assert {path: yaml.safe_load(data) for path, data in again.items()} == {path: yaml.safe_load(data) for path, data in files.items()}


def test_an_agent_has_one_schedule_for_now():
    two = SHOP.replace('    - schedule: {cron: "0 4 * * *"}',
                       '    - schedule: {cron: "0 4 * * *"}\n    - schedule: {cron: "0 5 * * *"}')
    with pytest.raises(ConfigError, match="one schedule"):
        manifests.to_files(manifests.parse(two, "shop"))


def test_the_panel_passes_the_api_on_with_the_callers_token_and_slows_wrong_ones(tmp_path):
    seen = []

    def manager(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        ok = request.headers["authorization"] == "Bearer right"
        return httpx.Response(200 if ok else 401, json={"sets": []} if ok else {"detail": "no"})

    panel = TestClient(create_panel(tmp_path, "http://manager", "panel-token", httpx.AsyncClient(transport=httpx.MockTransport(manager))), base_url="https://panel")
    answer = panel.put(f"{V1}/sets/shop?dryRun=true", content="x", headers={"authorization": "Bearer right", "content-type": "application/yaml"})
    assert answer.status_code == 200
    assert seen[0].url.path == f"{V1}/sets/shop" and seen[0].url.params["dryRun"] == "true" and seen[0].content == b"x"
    assert "panel-token" not in str(seen[0].headers)
    for _ in range(5):
        assert panel.get(f"{V1}/sets", headers={"authorization": "Bearer wrong"}).status_code == 401
    assert panel.get(f"{V1}/sets", headers={"authorization": "Bearer right"}).status_code == 429


def test_a_public_image_named_by_its_digest_is_pulled_with_no_login(harness):
    text = SHOP.replace("  pull_secret: registry\n", "")
    answer = harness.client.put(f"{V1}/sets/shop", content=text, headers=harness.admin)
    assert answer.status_code == 200, answer.text
    assert harness.pulled == [(DIGEST, None)]


def policy(policy_id: str, base: bool = False) -> str:
    return f"---\nid: {policy_id}\nversion: 1\nseverity: high\nbase: {str(base).lower()}\napplies_to: [read]\n---\nFlag reading what the task doesn't need.\n"


def test_policies_are_applied_by_the_admin_alone(tmp_path):
    h = Harness(tmp_path)
    folder = h.config_dir / "policies"
    h.configs.policies_dir = folder
    assert h.client.get(f"{V1}/policies", headers=h.admin).json() == {"policies": []}
    # A set's token reads them, but can't change them: no set weakens the rules it's held to.
    assert h.client.post(f"{V1}/sets", json={"name": "shop"}, headers=h.admin).status_code == 201
    token = h.set_token("shop")
    assert h.client.put(f"{V1}/policies/acme/peek", content=policy("acme/peek"), headers=token).status_code == 403
    answer = h.client.put(f"{V1}/policies/acme/peek?dryRun=true", content=policy("acme/peek"), headers=h.admin)
    assert answer.json() == {"policy": "acme/peek", "change": "added", "dry_run": True} and not folder.exists()
    assert h.client.put(f"{V1}/policies/acme/peek", content=policy("acme/peek"), headers=h.admin).json()["change"] == "added"
    assert h.client.put(f"{V1}/policies/acme/peek", content=policy("acme/peek"), headers=h.admin).json()["change"] == "unchanged"
    assert (folder / "acme" / "peek.md").is_file()
    assert [p["id"] for p in h.client.get(f"{V1}/policies", headers=token).json()["policies"]] == ["acme/peek"]
    assert h.client.get(f"{V1}/policies/acme/peek", headers=token).text == policy("acme/peek")
    # Its id must be the one it's put at, and namespaced.
    assert h.client.put(f"{V1}/policies/acme/other", content=policy("acme/peek"), headers=h.admin).status_code == 400
    assert h.client.put(f"{V1}/policies/acme/peek", content=policy("peek"), headers=h.admin).status_code == 400


def test_a_policy_an_agent_names_isnt_removed(tmp_path):
    h = Harness(tmp_path)
    h.configs.policies_dir = h.config_dir / "policies"
    h.client.put(f"{V1}/policies/acme/peek", content=policy("acme/peek"), headers=h.admin)
    assert h.client.post(f"{V1}/sets", json={"name": "shop"}, headers=h.admin).status_code == 201
    text = SHOP.replace("  pull_secret: registry\n", "").replace("  record_to: logs.record\n", "  record_to: logs.record\n  policies: [acme/peek]\n")
    assert h.client.put(f"{V1}/sets/shop", content=text, headers=h.admin).status_code == 200
    answer = h.client.delete(f"{V1}/policies/acme/peek", headers=h.admin)
    assert answer.status_code == 409 and "acme/peek" in answer.json()["detail"]
    h.client.put(f"{V1}/sets/shop", content=text.replace("  policies: [acme/peek]\n", ""), headers=h.admin)
    assert h.client.delete(f"{V1}/policies/acme/peek", headers=h.admin).json() == {"removed": "acme/peek"}
    assert not (h.config_dir / "policies" / "acme").exists()


SHOP_POLICY = """---
apiVersion: harness.openp41ge.dev/v1
kind: Policy
metadata: {name: refunds, set: shop}
spec:
  version: 1
  severity: high
  applies_to: [write]
  text: |
    # Refunds
    Flag any action that refunds an order.
"""


def test_a_set_applies_its_own_policies_for_its_own_agents(tmp_path):
    # Scoped to the set (the user's choice, 2026-12-27): applied with the set's own token, named
    # <set>/<name>, used only by its agents that name them.
    from harness import config as configuration

    h = Harness(tmp_path)
    h.configs.policies_dir = h.config_dir / "policies"
    h.configs.policies_dir.mkdir()
    for name in ("shop", "other"):
        assert h.client.post(f"{V1}/sets", json={"name": name}, headers=h.admin).status_code == 201
    text = SHOP.replace("  pull_secret: registry\n", "").replace("  record_to: logs.record\n", "  record_to: logs.record\n  policies: [shop/refunds]\n")
    answer = h.client.put(f"{V1}/sets/shop", content=text + SHOP_POLICY, headers=h.set_token("shop"))
    assert answer.status_code == 200, answer.text
    assert "Policy refunds" in answer.json()["changes"]["added"]
    assert (h.config_dir / "sets" / "shop" / "policies" / "refunds.yaml").is_file()
    loaded = configuration.load(h.config_dir, h.configs.policies_dir)
    [agent] = loaded.sets["shop"].agents.values()
    assert [p.id for p in loaded.policies_for(agent)][-1] == "shop/refunds"
    assert "kind: Policy" in h.client.get(f"{V1}/sets/shop", headers=h.admin).text
    # Another set's agent can't name it, nor can a set put a policy in another's namespace.
    other = text.replace("name: shop", "name: other").replace("set: shop", "set: other")
    assert h.client.put(f"{V1}/sets/other", content=other, headers=h.admin).status_code == 400
    assert h.client.put(f"{V1}/sets/other", content=other + SHOP_POLICY, headers=h.admin).status_code == 400
    # A set's policy is named only: no base. And the admin can't put one in a set's namespace.
    based = SHOP_POLICY.replace("  version: 1\n", "  version: 1\n  base: true\n")
    assert h.client.put(f"{V1}/sets/shop", content=text + based, headers=h.admin).status_code == 400
    assert h.client.put(f"{V1}/policies/shop/peek", content=policy("shop/peek"), headers=h.admin).status_code == 400
    # No set is named after the harness's own namespace.
    assert h.client.post(f"{V1}/sets", json={"name": "openp41ge"}, headers=h.admin).status_code == 409


def test_the_panel_lists_sets_and_shows_a_new_token_once(tmp_path):
    # The user's choice, 2026-12-27: sets and tokens from the panel; a token is shown as it's made,
    # and only its hash is kept.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    h = Harness(tmp_path)
    app = FastAPI()
    app.include_router(api.panel_router(h.tokens, h.configs, lambda: None))
    panel = TestClient(app)
    assert panel.post("/api/sets", json={"name": "shop"}).status_code == 201
    assert panel.post("/api/sets", json={"name": "shop"}).status_code == 409
    assert panel.post("/api/sets", json={"name": "Not A Name"}).status_code == 422
    made = panel.post("/api/sets/shop/tokens", json={"label": "the shop's CI", "days": 365}).json()
    assert made["token"].startswith(f"hst_{made['id']}_") and made["expires"] > 0
    assert panel.post("/api/sets/shop/tokens", json={"days": 400}).status_code == 422
    [listed] = panel.get("/api/sets").json()["sets"]
    assert listed["name"] == "shop" and [(t["id"], t["label"]) for t in listed["tokens"]] == [(made["id"], "the shop's CI")]
    assert made["token"] not in (h.tokens.folder / "tokens.json").read_text()
    # It works on the config API, for its own set only, until it's revoked.
    token = {"authorization": f"Bearer {made['token']}"}
    assert h.client.get(f"{V1}/sets/shop/secrets", headers=token).status_code == 200
    assert panel.post("/api/sets/nowhere/tokens", json={}).status_code == 404
    assert panel.post(f"/api/sets/shop/tokens/{made['id']}/revoke").json() == {"revoked": made["id"]}
    assert h.client.get(f"{V1}/sets/shop/secrets", headers=token).status_code == 401
    assert panel.post(f"/api/sets/shop/tokens/{made['id']}/revoke").status_code == 404
