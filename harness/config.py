"""Reading the harness's configuration: policies, credential sets, their tool servers and their
agents.

The config folder, on the harness's host a local git repo of its own, written only by a
submission from the deployment's own repo (harness/submit.py):

    sets/<set>/set.yaml
    sets/<set>/tools/<server>.yaml
    sets/<set>/agents/<agent>.yaml

Policies ship with the code, in `policies/`.

No agent names a model (the user's choice, 2026-12-24): the deployment runs one, the manager's
setting, and every agent uses it, so swapping it for a test is one setting.

A credential set is the boundary for everything (the user's model, 2026-12-23): an agent belongs
to exactly one set and can only name that set's tool servers, by plain name, so it has no way to
reach another set's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

NAME = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
# A policy's id is namespaced, <namespace>/<name>, so policies from different places never collide
# (the user's rule, 2026-12-26): the harness's own are openp41ge/..., a deployment's its own.
POLICY_ID = re.compile(r"^[a-z][a-z0-9-]{0,39}/[a-z][a-z0-9-]{0,39}$")


def check_policy_id(value: Any, what: str) -> str:
    if not isinstance(value, str) or not POLICY_ID.match(value):
        raise ConfigError(f"{what} is namespaced, as <namespace>/<name> (such as openp41ge/credentials), each lower case letters, digits and dashes (got {value!r}).")
    return value

# What a tool does, so each policy only reviews the kinds it applies to. reply is the agent's own
# answer, and result what a tool returned to it, before it reads it: everything into an agent and
# out of it is reviewed (the user's rule, 2026-12-26). Neither is a tool's own kind.
KINDS = ("read", "write", "network", "exec", "reply", "result")
# A record tool takes a run's record from the manager, never a call from the model, so no policy
# reviews it: the harness keeps no records itself (the user's rule, 2026-12-24).
RECORD = "record"
# A tool told once when a run stops or fails, so the business can let its people know (optional,
# the user's choice, 2026-12-26): like a record tool, never offered to the model.
REPORT = "report"
SEVERITIES = ("high", "medium", "low")


class ConfigError(ValueError):
    pass


def _name(value: Any, what: str) -> str:
    if not isinstance(value, str) or not NAME.match(value):
        raise ConfigError(f"{what} must be lower case letters, digits and dashes, starting with a letter (got {value!r}).")
    return value


def _strings(value: Any, what: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"{what} must be a list of names.")
    return tuple(value)


@dataclass(frozen=True)
class Policy:
    id: str
    version: int
    severity: str
    applies_to: tuple[str, ...]
    base: bool
    text: str


@dataclass(frozen=True)
class ToolServer:
    set: str
    name: str
    image: str
    command: tuple[str, ...]
    tools: dict[str, str]  # tool name -> kind
    credentials: tuple[str, ...]
    env: dict[str, str]
    # The hosts it may reach, each "host:port" ("*.domain" for any under one), through the harness's
    # egress relay alone (harness/egress.py): the user's choice, 2026-12-26, in place of a network
    # with the open internet (2026-12-24). Empty, it has no way out, as no agent has.
    egress: tuple[str, ...] = ()
    # The set's credential its image is pulled from its registry with (the user's choice,
    # 2026-12-25: each project's CI publishes its image, which the harness pulls by digest). Without
    # one, the image is one on the host already (built there, or the harness's own).
    pull_secret: str = ""
    # How the manager knows it's ready: an HTTP GET on its port answered 2xx, waited for before an
    # agent that needs it starts its work (the user's choice, 2026-12-25: every tool server gives one).
    healthcheck: "HealthCheck | None" = None


@dataclass(frozen=True)
class HealthCheck:
    path: str
    timeout_seconds: int = 60


# An image pulled from a registry is named by its digest, so what runs is exactly what was applied:
# a tag moved on in the registry changes nothing here.
DIGEST = re.compile(r"^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$")


@dataclass(frozen=True)
class Schedule:
    # When it runs. It has no message: the agent's job is in its instructions, its single prompt
    # (the user's choice, 2026-12-26).
    cron: str
    # How long after it came due a run missed while the manager was down is still made up, once, when
    # it's back (the user's choice, 2026-12-26: only if recent); 0, none.
    catch_up_window: int = 0  # seconds


WINDOW = re.compile(r"^([1-9][0-9]*)([mhd])$")
MAX_WINDOW = 7 * 86400


def parse_window(value: Any, what: str) -> int:
    """A catch-up window, such as 90m, 2h or 1d, in seconds: up to 7 days."""
    match = WINDOW.match(value) if isinstance(value, str) else None
    if not match:
        raise ConfigError(f"{what} is a length of time, such as 90m, 2h or 1d.")
    seconds = int(match.group(1)) * {"m": 60, "h": 3600, "d": 86400}[match.group(2)]
    if seconds > MAX_WINDOW:
        raise ConfigError(f"{what} is at most 7 days.")
    return seconds


@dataclass(frozen=True)
class Keep:
    """What a run's record keeps of an agent's work. Everything, unless its config says not:
    an agent that reads sensitive data (a business's log review, say) keeps none of it, so
    nothing it read reaches a disk (the user's choice, 2026-12-24). What isn't kept is recorded
    by its length only, and held in the manager's memory for the run."""

    reasoning: bool = True
    content: bool = True  # the model's own text, between and after tool calls
    reply: bool = True
    arguments: bool = True  # what the model passed to a tool (also in approvals)
    tool_results: bool | tuple[str, ...] = True  # all, none, or only these "server.tool"s
    connections: bool = True  # where a tool server with egress connected, and how much moved (2026-12-26)

    def result(self, tool: str) -> bool:
        return self.tool_results if isinstance(self.tool_results, bool) else tool in self.tool_results

    def as_dict(self) -> dict[str, Any]:
        results = self.tool_results if isinstance(self.tool_results, bool) else list(self.tool_results)
        return {"reasoning": self.reasoning, "content": self.content, "reply": self.reply, "arguments": self.arguments, "tool_results": results,
                "connections": self.connections}


@dataclass(frozen=True)
class Agent:
    set: str
    id: str
    name: str
    instructions: str
    tools: tuple[str, ...]
    policies: tuple[str, ...]  # the extras; base policies always apply
    schedule: Schedule | None
    max_steps: int
    keep: Keep = Keep()
    # Tools whose older results leave the model's context once a newer one comes, so a long
    # read in batches stays within it ("server.tool").
    latest_only: tuple[str, ...] = ()
    # The tool (of kind record, "server.tool") the manager hands each event of its runs to.
    record_to: str = ""
    # Whether a run is refused while another of this agent's is live (the user's choice,
    # 2026-12-25: on unless its config says not, so nothing runs twice by accident).
    one_at_a_time: bool = True
    # The tool (of kind report, "server.tool") told when a run stops or fails; none if empty.
    report_to: str = ""


@dataclass(frozen=True)
class CredentialSet:
    name: str
    description: str
    timezone: str
    details: dict[str, Any]
    credentials: tuple[str, ...]
    tool_servers: dict[str, ToolServer] = field(default_factory=dict)
    agents: dict[str, Agent] = field(default_factory=dict)
    # The set's own policies, <set>/<name>, applied with the set (the user's choice, 2026-12-27):
    # only its own agents may name them, and only by naming them (never base).
    policies: dict[str, Policy] = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    policies: dict[str, Policy]
    sets: dict[str, CredentialSet]

    def agent(self, set_name: str, agent_id: str) -> Agent:
        try:
            return self.sets[set_name].agents[agent_id]
        except KeyError:
            raise ConfigError(f"There's no agent {agent_id!r} in {set_name!r}.") from None

    def policies_for(self, agent: Agent) -> list[Policy]:
        """The base policies, which every agent has, then the agent's extras: the harness's, or its
        own set's."""
        base = [policy for policy in self.policies.values() if policy.base]
        known = {**self.policies, **self.sets[agent.set].policies}
        extra = [known[policy_id] for policy_id in agent.policies if not known[policy_id].base]
        return base + extra


# MARK: Policies


def front_matter(text: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---\n"):
        raise ConfigError("A policy starts with front matter between --- lines.")
    end = text.find("\n---\n", 4)
    if end < 0:
        raise ConfigError("A policy's front matter isn't closed with ---.")
    meta = yaml.safe_load(text[4:end]) or {}
    if not isinstance(meta, dict):
        raise ConfigError("A policy's front matter must be a mapping.")
    return meta, text[end + 5 :].strip()


def parse_policy(text: str) -> Policy:
    meta, body = front_matter(text)
    policy_id = check_policy_id(meta.get("id"), "A policy's id")
    version = meta.get("version")
    if not isinstance(version, int) or version < 1:
        raise ConfigError(f"Policy {policy_id}: version must be a whole number from 1.")
    severity = meta.get("severity")
    if severity not in SEVERITIES:
        raise ConfigError(f"Policy {policy_id}: severity must be one of {', '.join(SEVERITIES)}.")
    applies_to = _strings(meta.get("applies_to"), f"Policy {policy_id}: applies_to")
    if not applies_to or any(kind not in KINDS for kind in applies_to):
        raise ConfigError(f"Policy {policy_id}: applies_to must list kinds from {', '.join(KINDS)}.")
    if not body:
        raise ConfigError(f"Policy {policy_id} has no text.")
    return Policy(policy_id, version, severity, applies_to, bool(meta.get("base", False)), body)


# The harness's own namespace: no set may be named it, so no set's policies can pass as the harness's.
HARNESS_NAMESPACE = "openp41ge"


def parse_set_policy(set_name: str, name: str, data: Any) -> Policy:
    """A set's own policy (policies/<name>.yaml in its folder, from a Policy manifest), whose id is
    <set>/<name>: the set's name is its namespace (the user's choice, 2026-12-27)."""
    _name(name, f"{set_name}: a policy's name")
    policy_id = f"{set_name}/{name}"
    if not isinstance(data, dict):
        raise ConfigError(f"Policy {policy_id} must be a mapping.")
    if "base" in data:
        raise ConfigError(f"Policy {policy_id}: a set's policy applies only to the agents that name it, so it has no base.")
    unknown = sorted(set(data) - {"version", "severity", "applies_to", "text"})
    if unknown:
        raise ConfigError(f"Policy {policy_id} has no setting {', '.join(unknown)}.")
    text = data.get("text")
    if not isinstance(text, str):
        raise ConfigError(f"Policy {policy_id}: text must be the policy, in Markdown.")
    meta = {"id": policy_id, **{k: data[k] for k in ("version", "severity", "applies_to") if k in data}}
    return parse_policy("---\n" + yaml.safe_dump(meta, width=float("inf")) + "---\n" + text.strip() + "\n")


def load_policies(folder: Path) -> dict[str, Policy]:
    """The policies in a folder, each at <namespace>/<name>.md after its id."""
    policies: dict[str, Policy] = {}
    for path in sorted(folder.glob("*.md")):
        raise ConfigError(f"{path.name} isn't in a namespace's folder: policies are kept as <namespace>/<name>.md.")
    for path in sorted(folder.glob("*/*.md")):
        policy = parse_policy(path.read_text())
        if f"{path.parent.name}/{path.stem}" != policy.id:
            raise ConfigError(f"{path.parent.name}/{path.name} holds policy {policy.id}: keep it at {policy.id}.md.")
        policies[policy.id] = policy
    return policies


# MARK: Sets, tool servers and agents


def parse_tool_server(set_: CredentialSet, name: str, data: Any) -> ToolServer:
    _name(name, "A tool server's name")
    if not isinstance(data, dict):
        raise ConfigError(f"Tool server {name} must be a mapping.")
    image = data.get("image")
    if not isinstance(image, str) or not re.match(r"^[\w./:@-]+$", image):
        raise ConfigError(f"Tool server {name}: image must be an image name.")
    tools = data.get("tools")
    if not isinstance(tools, dict) or not tools:
        raise ConfigError(f"Tool server {name}: tools must map each tool's name to its kind.")
    for tool, kind in tools.items():
        if not isinstance(tool, str) or not TOOL_NAME.match(tool):
            raise ConfigError(f"Tool server {name}: {tool!r} isn't a tool name.")
        if kind not in (RECORD, REPORT) and (kind not in KINDS or kind in ("reply", "result")):
            raise ConfigError(f"Tool server {name}: tool {tool}'s kind must be read, write, network, exec, record or report.")
    credentials = _strings(data.get("credentials"), f"Tool server {name}: credentials")
    for credential in credentials:
        if credential not in set_.credentials:
            raise ConfigError(f"Tool server {name} names credential {credential!r}, which {set_.name} doesn't hold.")
    env = data.get("env") or {}
    if not isinstance(env, dict) or not all(isinstance(k, str) and re.match(r"^[A-Z][A-Z0-9_]*$", k) and isinstance(v, str) for k, v in env.items()):
        raise ConfigError(f"Tool server {name}: env must map variable names to text.")
    egress = parse_egress(name, data.get("egress"))
    pull_secret = data.get("pull_secret") or ""
    if pull_secret and (not isinstance(pull_secret, str) or pull_secret not in set_.credentials):
        raise ConfigError(f"Tool server {name}: pull_secret names {pull_secret!r}, which {set_.name} doesn't hold.")
    if (pull_secret or "@" in image) and not DIGEST.match(image):
        raise ConfigError(f"Tool server {name}: an image pulled from a registry is named by its digest, as name@sha256:<64 hex digits>.")
    return ToolServer(set_.name, name, image, _strings(data.get("command"), f"Tool server {name}: command"), dict(tools), credentials, dict(env), egress, pull_secret,
                      parse_healthcheck(name, data.get("healthcheck")))


# A host a tool server may reach: a name (or "*." and a domain, for any name under it), and a port,
# 443 if not given. Lower case, as hosts are compared.
EGRESS_HOST = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+(:[1-9][0-9]{0,4})?$")


def parse_egress(name: str, data: Any) -> tuple[str, ...]:
    """The hosts, each as host:port."""
    if data is None or data is False:
        return ()
    if data is True:
        raise ConfigError(f"Tool server {name}: egress lists the hosts it may reach (such as [logging.googleapis.com]), not true: "
                          "the harness's relay lets it reach those alone.")
    if not isinstance(data, list) or not data or not all(isinstance(h, str) for h in data):
        raise ConfigError(f"Tool server {name}: egress is a list of the hosts it may reach.")
    hosts = []
    for host in data:
        if not EGRESS_HOST.match(host) or (":" in host and not 0 < int(host.rsplit(":", 1)[1]) < 65536):
            raise ConfigError(f"Tool server {name}: {host!r} isn't a host it may reach: give a lower-case name, *.domain, and :port if not 443.")
        hosts.append(host if ":" in host else f"{host}:443")
    return tuple(dict.fromkeys(hosts))


def parse_healthcheck(name: str, data: Any) -> HealthCheck:
    if data is None:
        raise ConfigError(f"Tool server {name}: give it a healthcheck, {{path: /health}}: the path on its port that answers 2xx once it's ready, which the manager waits for before an agent starts its work.")
    if not isinstance(data, dict) or set(data) - {"path", "timeout_seconds"}:
        raise ConfigError(f"Tool server {name}: healthcheck holds path, and timeout_seconds if not 60.")
    path = data.get("path")
    if not isinstance(path, str) or not re.match(r"^/[A-Za-z0-9._~/-]*$", path):
        raise ConfigError(f"Tool server {name}: healthcheck.path must be a path, such as /health.")
    timeout = data.get("timeout_seconds", 60)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 600:
        raise ConfigError(f"Tool server {name}: healthcheck.timeout_seconds must be 1 to 600.")
    return HealthCheck(path, timeout)


def parse_agent(policies: dict[str, Policy], set_: CredentialSet, agent_id: str, data: Any) -> Agent:
    _name(agent_id, "An agent's id")
    if not isinstance(data, dict):
        raise ConfigError(f"Agent {agent_id} must be a mapping.")
    name = data.get("name") or agent_id
    instructions = data.get("instructions")
    if not isinstance(name, str) or len(name) > 80:
        raise ConfigError(f"Agent {agent_id}: name must be up to 80 characters.")
    if not isinstance(instructions, str) or not instructions.strip():
        raise ConfigError(f"Agent {agent_id}: give it instructions.")
    if "model" in data:
        raise ConfigError(f"Agent {agent_id}: leave out model: every agent uses the model the manager is set to run.")
    tools = _strings(data.get("tools"), f"Agent {agent_id}: tools")
    for tool_server in tools:
        # Only this set's tool servers, by plain name: there's no way to write another set's.
        if tool_server not in set_.tool_servers:
            raise ConfigError(f"Agent {agent_id}: {set_.name} has no tool server {tool_server!r}.")
    extra = _strings(data.get("policies"), f"Agent {agent_id}: policies")
    for named in extra:
        check_policy_id(named, f"Agent {agent_id}: a policy it names")
        if named not in policies:
            raise ConfigError(f"Agent {agent_id}: there's no policy {named!r}.")
    schedule = None
    if data.get("schedule") is not None:
        raw = data["schedule"]
        if isinstance(raw, dict) and "message" in raw:
            raise ConfigError(f"Agent {agent_id}: a schedule has no message any more: the agent's job goes in its instructions.")
        if not isinstance(raw, dict) or not isinstance(raw.get("cron"), str):
            raise ConfigError(f"Agent {agent_id}: schedule needs cron.")
        if set(raw) - {"cron", "catch_up_window"}:
            raise ConfigError(f"Agent {agent_id}: a schedule holds cron and catch_up_window.")
        from croniter import croniter

        # Five fields, as the compatibility package checks too (packages/harness-compat-test-utils).
        if len(raw["cron"].split()) != 5 or not croniter.is_valid(raw["cron"]):
            raise ConfigError(f"Agent {agent_id}: {raw['cron']!r} isn't a cron expression.")
        window = parse_window(raw["catch_up_window"], f"Agent {agent_id}: catch_up_window") if raw.get("catch_up_window") is not None else 0
        schedule = Schedule(raw["cron"], window)
    record_to = data.get("record_to")
    if not isinstance(record_to, str) or not record_to:
        raise ConfigError(f"Agent {agent_id}: give it record_to, the tool its runs' records are handed to (server.tool): the harness keeps none itself.")
    _tool_ref(set_, agent_id, tools, record_to, "record_to")
    server, _, tool = record_to.partition(".")
    if set_.tool_servers[server].tools[tool] != RECORD:
        raise ConfigError(f"Agent {agent_id}: record_to names {record_to}, which isn't a tool of kind record.")
    report_to = data.get("report_to") or ""
    if report_to:
        if not isinstance(report_to, str):
            raise ConfigError(f"Agent {agent_id}: report_to must be server.tool.")
        _tool_ref(set_, agent_id, tools, report_to, "report_to")
        server, _, tool = report_to.partition(".")
        if set_.tool_servers[server].tools[tool] != REPORT:
            raise ConfigError(f"Agent {agent_id}: report_to names {report_to}, which isn't a tool of kind report.")
    keep = parse_keep(set_, agent_id, tools, data.get("keep"))
    latest_only = _strings(data.get("latest_only"), f"Agent {agent_id}: latest_only")
    for tool in latest_only:
        _tool_ref(set_, agent_id, tools, tool, "latest_only")
    one_at_a_time = data.get("one_at_a_time", True)
    if not isinstance(one_at_a_time, bool):
        raise ConfigError(f"Agent {agent_id}: one_at_a_time must be true or false.")
    max_steps = data.get("max_steps", 12)
    if not isinstance(max_steps, int) or isinstance(max_steps, bool) or not 1 <= max_steps <= 200:
        raise ConfigError(f"Agent {agent_id}: max_steps must be 1 to 200.")
    if "idle_seconds" in data:
        # (A run ends once the agent answers: no one prompts it, so nothing's waited for.)
        raise ConfigError(f"Agent {agent_id}: leave out idle_seconds: a run ends once the agent answers, as no follow-up comes.")
    return Agent(set_.name, agent_id, name, instructions, tools, extra, schedule, max_steps, keep, latest_only, record_to, one_at_a_time, report_to)


def _tool_ref(set_: CredentialSet, agent_id: str, tool_servers: tuple[str, ...], ref: str, what: str) -> None:
    server, _, tool = ref.partition(".")
    if server not in tool_servers or tool not in set_.tool_servers[server].tools:
        raise ConfigError(f"Agent {agent_id}: {what} names {ref!r}, which isn't one of its tools (server.tool).")


def parse_keep(set_: CredentialSet, agent_id: str, tool_servers: tuple[str, ...], data: Any) -> Keep:
    if data is None:
        return Keep()
    if not isinstance(data, dict):
        raise ConfigError(f"Agent {agent_id}: keep must be a mapping.")
    fields = {"reasoning", "content", "reply", "arguments", "tool_results", "connections"}
    for key in data:
        if key not in fields:
            raise ConfigError(f"Agent {agent_id}: keep has no setting {key!r}.")
    for key in fields - {"tool_results"}:
        if key in data and not isinstance(data[key], bool):
            raise ConfigError(f"Agent {agent_id}: keep.{key} must be true or false.")
    results = data.get("tool_results", True)
    if not isinstance(results, bool):
        results = _strings(results, f"Agent {agent_id}: keep.tool_results")
        for ref in results:
            _tool_ref(set_, agent_id, tool_servers, ref, "keep.tool_results")
    return Keep(data.get("reasoning", True), data.get("content", True), data.get("reply", True), data.get("arguments", True), results,
                data.get("connections", True))


def _yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text())
    except yaml.YAMLError as error:
        raise ConfigError(f"{path.name} isn't valid YAML: {error}") from None


def _zone(name: str) -> bool:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(name)
        return "/" in name or name == "UTC"
    except (ZoneInfoNotFoundError, ValueError):
        return False


def load_set(folder: Path, policies: dict[str, Policy]) -> CredentialSet:
    name = _name(folder.name, "A credential set's folder")
    if name == HARNESS_NAMESPACE:
        raise ConfigError(f"A set can't be named {HARNESS_NAMESPACE}: its policies would be in the harness's own namespace.")
    data = _yaml(folder / "set.yaml") or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{name}/set.yaml must be a mapping.")
    details = data.get("details") or {}
    if not isinstance(details, dict):
        raise ConfigError(f"{name}: details must be a mapping.")
    credentials = _strings(data.get("credentials"), f"{name}: credentials")
    for credential in credentials:
        _name(credential, f"{name}: a credential's name")
    description, timezone = data.get("description") or "", data.get("timezone") or "Europe/London"
    if not isinstance(description, str):
        raise ConfigError(f"{name}: description must be text.")
    if not isinstance(timezone, str) or not _zone(timezone):
        raise ConfigError(f"{name}: timezone must be a time zone, such as Europe/London.")
    set_ = CredentialSet(name, description, timezone, details, credentials)
    for path in sorted((folder / "tools").glob("*.yaml")):
        set_.tool_servers[path.stem] = parse_tool_server(set_, path.stem, _yaml(path))
    for path in sorted((folder / "policies").glob("*.yaml")):
        policy = parse_set_policy(name, path.stem, _yaml(path))
        if policy.id in policies:
            raise ConfigError(f"Policy {policy.id} is the harness's already: a set's policies are its own, so remove one.")
        set_.policies[policy.id] = policy
    for path in sorted((folder / "agents").glob("*.yaml")):
        set_.agents[path.stem] = parse_agent({**policies, **set_.policies}, set_, path.stem, _yaml(path))
    return set_


def load(config_dir: Path, policies_dir: Path) -> Config:
    policies = load_policies(policies_dir)
    sets = {}
    for folder in sorted((config_dir / "sets").iterdir()) if (config_dir / "sets").is_dir() else []:
        if folder.is_dir():
            sets[folder.name] = load_set(folder, policies)
    return Config(policies, sets)
