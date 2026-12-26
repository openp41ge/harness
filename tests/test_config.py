import dataclasses
from pathlib import Path

import pytest

from harness import config
from harness.config import ConfigError

ROOT = Path(__file__).resolve().parent.parent
POLICIES = ROOT / "policies"
EXAMPLE = ROOT / "tests" / "fixtures" / "config"


def test_example_config_and_policies_load():
    loaded = config.load(EXAMPLE, POLICIES)
    agent = loaded.agent("demo", "assistant")
    assert agent.tools == ("demo",)
    ids = [policy.id for policy in loaded.policies_for(agent)]
    # Every base policy, then the agent's extra.
    assert set(ids) >= {f"openp41ge/{n}" for n in ("data-egress", "egress-code", "credentials", "privilege", "persistence", "cover-tracks", "obfuscation")}
    assert ids[-1] == "openp41ge/reconnaissance"


def test_every_policy_is_well_formed():
    policies = config.load_policies(POLICIES)
    assert len(policies) == 9
    for policy in policies.values():
        assert "## Violations" in policy.text and "## Not violations" in policy.text


def write_set(root: Path, name: str, tools: str = "", agents: dict[str, str] | None = None, credentials: str = "[]") -> None:
    folder = root / "sets" / name
    (folder / "tools").mkdir(parents=True)
    (folder / "agents").mkdir()
    (folder / "set.yaml").write_text(f"credentials: {credentials}\n")
    if tools:
        (folder / "tools" / "logs.yaml").write_text(tools)
    for agent_id, text in (agents or {}).items():
        (folder / "agents" / f"{agent_id}.yaml").write_text(text)


TOOLS = "image: harness:dev\ntools:\n  search: read\ncredentials: [key]\nhealthcheck: {path: /health}\n"


def test_an_agent_cant_name_another_sets_tool_server(tmp_path):
    write_set(tmp_path, "one", tools=TOOLS, credentials="[key]")
    write_set(tmp_path, "two", agents={"nosy": "instructions: x\ntools: [logs]\n"})
    with pytest.raises(ConfigError, match="two has no tool server 'logs'"):
        config.load(tmp_path, POLICIES)


def test_a_tool_server_can_only_use_its_own_sets_credentials(tmp_path):
    write_set(tmp_path, "one", tools=TOOLS, credentials="[other]")
    with pytest.raises(ConfigError, match="names credential 'key'"):
        config.load(tmp_path, POLICIES)


def test_an_agent_names_no_model_and_unknown_kinds_and_policies_are_refused(tmp_path):
    # Every agent runs on the manager's one model (the user's choice, 2026-12-24).
    write_set(tmp_path, "one", agents={"a": "model: local/m\ninstructions: x\n"})
    with pytest.raises(ConfigError, match="leave out model"):
        config.load(tmp_path, POLICIES)
    with pytest.raises(ConfigError, match="no policy"):
        config.parse_agent(config.load_policies(POLICIES), config.CredentialSet("one", "", "UTC", {}, ()), "a",
                           {"instructions": "x", "policies": ["openp41ge/made-up"]})
    # And a policy's id is namespaced (the user's rule, 2026-12-26).
    with pytest.raises(ConfigError, match="namespaced"):
        config.parse_agent(config.load_policies(POLICIES), config.CredentialSet("one", "", "UTC", {}, ()), "a",
                           {"instructions": "x", "policies": ["reconnaissance"]})
    with pytest.raises(ConfigError, match="kind"):
        config.parse_tool_server(config.CredentialSet("one", "", "UTC", {}, ()), "t", {"image": "x", "tools": {"run": "anything"}})


def test_names_cant_climb_out_of_their_folder():
    with pytest.raises(ConfigError):
        config.parse_agent({}, config.CredentialSet("one", "", "UTC", {}, ()), "../two", {})


def test_an_agent_can_keep_nothing_it_reads():
    loaded = config.load(EXAMPLE, POLICIES)
    data = {
        "instructions": "x", "tools": ["demo"], "record_to": "demo.record",
        "keep": {"reasoning": False, "content": False, "reply": False, "tool_results": ["demo.save_note"]},
        "latest_only": ["demo.list_notes"],
    }
    agent = config.parse_agent(loaded.policies, loaded.sets["demo"], "reader", data)
    assert not agent.keep.reasoning and not agent.keep.content and not agent.keep.reply
    assert not agent.keep.result("demo.list_notes") and agent.keep.result("demo.save_note")
    assert agent.latest_only == ("demo.list_notes",)


def test_keep_names_only_the_agents_own_tools():
    loaded = config.load(EXAMPLE, POLICIES)
    set_ = loaded.sets["demo"]
    base = {"instructions": "x", "tools": ["demo"], "record_to": "demo.record"}
    with pytest.raises(ConfigError):
        config.parse_agent(loaded.policies, set_, "a", {**base, "keep": {"tool_results": ["demo.secret"]}})
    with pytest.raises(ConfigError):
        config.parse_agent(loaded.policies, set_, "a", {**base, "keep": {"thoughts": False}})
    with pytest.raises(ConfigError):
        config.parse_agent(loaded.policies, set_, "a", {**base, "latest_only": ["other.now"]})


def test_every_agent_names_a_record_tool_of_its_own():
    # The harness keeps no records itself (the user's rule, 2026-12-24).
    loaded = config.load(EXAMPLE, POLICIES)
    set_ = loaded.sets["demo"]
    base = {"instructions": "x", "tools": ["demo"]}
    assert config.parse_agent(loaded.policies, set_, "a", {**base, "record_to": "demo.record"}).record_to == "demo.record"
    with pytest.raises(ConfigError, match="record_to"):
        config.parse_agent(loaded.policies, set_, "a", base)
    with pytest.raises(ConfigError, match="kind record"):
        config.parse_agent(loaded.policies, set_, "a", {**base, "record_to": "demo.save_note"})
    with pytest.raises(ConfigError, match="record_to"):
        config.parse_agent(loaded.policies, set_, "a", {**base, "tools": [], "record_to": "demo.record"})


def test_a_report_tool_is_optional_and_must_be_of_kind_report():
    # Told when a run stops or fails, if the agent names one (the user's choice, 2026-12-26).
    loaded = config.load(EXAMPLE, POLICIES)
    set_ = loaded.sets["demo"]
    base = {"instructions": "x", "tools": ["demo"], "record_to": "demo.record"}
    assert config.parse_agent(loaded.policies, set_, "a", base).report_to == ""
    with pytest.raises(ConfigError, match="kind report"):
        config.parse_agent(loaded.policies, set_, "a", {**base, "report_to": "demo.record"})
    with pytest.raises(ConfigError, match="report_to"):
        config.parse_agent(loaded.policies, set_, "a", {**base, "report_to": "demo.nowhere"})
    server = set_.tool_servers["demo"]
    with_report = config.CredentialSet(set_.name, set_.description, set_.timezone, set_.details, set_.credentials,
                                       {"demo": dataclasses.replace(server, tools={**server.tools, "tell": "report"})})
    assert config.parse_agent(loaded.policies, with_report, "a", {**base, "report_to": "demo.tell"}).report_to == "demo.tell"


def test_one_run_at_a_time_is_on_unless_an_agent_says_not():
    loaded = config.load(EXAMPLE, POLICIES)
    set_ = loaded.sets["demo"]
    base = {"instructions": "x", "tools": ["demo"], "record_to": "demo.record"}
    assert config.parse_agent(loaded.policies, set_, "a", base).one_at_a_time
    assert not config.parse_agent(loaded.policies, set_, "a", {**base, "one_at_a_time": False}).one_at_a_time
    with pytest.raises(ConfigError, match="one_at_a_time"):
        config.parse_agent(loaded.policies, set_, "a", {**base, "one_at_a_time": "yes"})


def test_a_tool_server_has_no_way_out_unless_its_config_says_so():
    loaded = config.load(EXAMPLE, POLICIES)
    set_ = loaded.sets["demo"]
    base = {"image": "harness:dev", "tools": {"now": "read"}, "healthcheck": {"path": "/health"}}
    assert config.parse_tool_server(set_, "t", base).egress == ()
    # The hosts it may reach, each with a port (the user's choice, 2026-12-26).
    hosts = config.parse_tool_server(set_, "t", {**base, "egress": ["logging.googleapis.com", "*.example.com:8443", "logging.googleapis.com:443"]}).egress
    assert hosts == ("logging.googleapis.com:443", "*.example.com:8443")
    with pytest.raises(ConfigError, match="not true"):
        config.parse_tool_server(set_, "t", {**base, "egress": True})
    for wrong in ("google.com", [], ["Google.com"], ["*"], ["*.com.*"], ["example.com:0"], ["example.com:70000"], ["http://example.com"], ["localhost"]):
        with pytest.raises(ConfigError):
            config.parse_tool_server(set_, "t", {**base, "egress": wrong})


def test_every_tool_server_gives_a_healthcheck():
    set_ = config.load(EXAMPLE, POLICIES).sets["demo"]
    base = {"image": "harness:dev", "tools": {"now": "read"}}
    with pytest.raises(ConfigError, match="give it a healthcheck"):
        config.parse_tool_server(set_, "t", base)
    check = config.parse_tool_server(set_, "t", {**base, "healthcheck": {"path": "/ready", "timeout_seconds": 120}}).healthcheck
    assert (check.path, check.timeout_seconds) == ("/ready", 120)
    for wrong in ({"path": "ready"}, {"path": "/x", "timeout_seconds": 0}, {"path": "/x", "port": 9}, "/health"):
        with pytest.raises(ConfigError, match="healthcheck"):
            config.parse_tool_server(set_, "t", {**base, "healthcheck": wrong})


def test_an_agent_has_no_idle_time_as_no_one_prompts_it():
    loaded = config.load(EXAMPLE, POLICIES)
    with pytest.raises(ConfigError, match="leave out idle_seconds"):
        config.parse_agent(loaded.policies, loaded.sets["demo"], "a", {"instructions": "x", "tools": ["demo"], "record_to": "demo.record", "idle_seconds": 300})


def test_a_schedules_catch_up_window_is_a_length_of_time():
    loaded = config.load(EXAMPLE, POLICIES)
    base = {"instructions": "x", "tools": ["demo"], "record_to": "demo.record"}
    parse = lambda schedule: config.parse_agent(loaded.policies, loaded.sets["demo"], "a", {**base, "schedule": schedule}).schedule  # noqa: E731
    assert parse({"cron": "0 4 * * *"}).catch_up_window == 0
    assert parse({"cron": "0 4 * * *", "catch_up_window": "90m"}).catch_up_window == 5400
    assert parse({"cron": "0 4 * * *", "catch_up_window": "2h"}).catch_up_window == 7200
    assert parse({"cron": "0 4 * * *", "catch_up_window": "7d"}).catch_up_window == 7 * 86400
    for wrong in ("0h", "2 hours", "8d", 120):
        with pytest.raises(ConfigError, match="catch_up_window"):
            parse({"cron": "0 4 * * *", "catch_up_window": wrong})
    with pytest.raises(ConfigError, match="a schedule holds"):
        parse({"cron": "0 4 * * *", "catch_up": "2h"})
    # One prompt an agent, its instructions (the user's choice, 2026-12-26): a schedule's message is refused.
    with pytest.raises(ConfigError, match="goes in its instructions"):
        parse({"cron": "0 4 * * *", "message": "m"})


def test_policies_are_kept_in_their_namespaces_folder(tmp_path):
    text = (POLICIES / "openp41ge" / "credentials.md").read_text()
    (tmp_path / "credentials.md").write_text(text)
    with pytest.raises(ConfigError, match="namespace's folder"):
        config.load_policies(tmp_path)
    (tmp_path / "credentials.md").unlink()
    (tmp_path / "acme").mkdir()
    (tmp_path / "acme" / "credentials.md").write_text(text)
    with pytest.raises(ConfigError, match="keep it at openp41ge/credentials.md"):
        config.load_policies(tmp_path)
