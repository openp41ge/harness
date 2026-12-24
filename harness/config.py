"""Reading the harness's configuration: providers, policies, credential sets, their tool servers
and their agents.

The config folder, on the harness's host a local git repo of its own:

    providers.yaml
    sets/<set>/set.yaml
    sets/<set>/tools/<server>.yaml
    sets/<set>/agents/<agent>.yaml

Policies ship with the code, in `policies/`.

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

# What a tool does, so each policy only reviews the kinds it applies to.
KINDS = ("read", "write", "network", "exec", "reply")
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
class Provider:
    name: str
    api: str
    base_url: str
    api_key_env: str | None = None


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
    # Whether it may reach the internet, on a network of its own (the user's choice, 2026-12-24:
    # a tool server whose calls are fixed in its code, with no dependencies to go wrong, needs no
    # proxy to gate them). Every other tool server, and every agent, has no way out.
    egress: bool = False


@dataclass(frozen=True)
class Schedule:
    cron: str
    message: str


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

    def result(self, tool: str) -> bool:
        return self.tool_results if isinstance(self.tool_results, bool) else tool in self.tool_results

    def as_dict(self) -> dict[str, Any]:
        results = self.tool_results if isinstance(self.tool_results, bool) else list(self.tool_results)
        return {"reasoning": self.reasoning, "content": self.content, "reply": self.reply, "arguments": self.arguments, "tool_results": results}


@dataclass(frozen=True)
class Agent:
    set: str
    id: str
    name: str
    instructions: str
    model: str
    tools: tuple[str, ...]
    policies: tuple[str, ...]  # the extras; base policies always apply
    schedule: Schedule | None
    max_steps: int
    idle_seconds: int
    keep: Keep = Keep()
    # Tools whose older results leave the model's context once a newer one comes, so a long
    # read in batches stays within it ("server.tool").
    latest_only: tuple[str, ...] = ()


@dataclass(frozen=True)
class CredentialSet:
    name: str
    description: str
    timezone: str
    details: dict[str, Any]
    credentials: tuple[str, ...]
    tool_servers: dict[str, ToolServer] = field(default_factory=dict)
    agents: dict[str, Agent] = field(default_factory=dict)


@dataclass(frozen=True)
class Config:
    providers: dict[str, Provider]
    policies: dict[str, Policy]
    sets: dict[str, CredentialSet]

    def agent(self, set_name: str, agent_id: str) -> Agent:
        try:
            return self.sets[set_name].agents[agent_id]
        except KeyError:
            raise ConfigError(f"There's no agent {agent_id!r} in {set_name!r}.") from None

    def policies_for(self, agent: Agent) -> list[Policy]:
        """The base policies, which every agent has, then the agent's extras."""
        base = [policy for policy in self.policies.values() if policy.base]
        extra = [self.policies[policy_id] for policy_id in agent.policies if not self.policies[policy_id].base]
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
    policy_id = _name(meta.get("id"), "A policy's id")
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


def load_policies(folder: Path) -> dict[str, Policy]:
    policies: dict[str, Policy] = {}
    for path in sorted(folder.glob("*.md")):
        policy = parse_policy(path.read_text())
        if policy.id in policies:
            raise ConfigError(f"Two policies have the id {policy.id}.")
        if path.stem != policy.id:
            raise ConfigError(f"{path.name} holds policy {policy.id}: name the file after its id.")
        policies[policy.id] = policy
    return policies


# MARK: Providers


def parse_providers(data: Any) -> dict[str, Provider]:
    providers: dict[str, Provider] = {}
    entries = (data or {}).get("providers") if isinstance(data, dict) else None
    if not isinstance(entries, dict) or not entries:
        raise ConfigError("providers.yaml must list at least one provider under providers:.")
    for name, entry in entries.items():
        _name(name, "A provider's name")
        if not isinstance(entry, dict):
            raise ConfigError(f"Provider {name} must be a mapping.")
        api, base_url = entry.get("api"), entry.get("baseUrl")
        if api != "openai-completions":
            # Like OpenClaw's `api`; Anthropic's Messages API is the next adapter to add.
            raise ConfigError(f"Provider {name}: only api: openai-completions is built so far.")
        if not isinstance(base_url, str) or not re.match(r"^https?://", base_url):
            raise ConfigError(f"Provider {name}: baseUrl must be an http(s) address.")
        key_env = entry.get("apiKeyEnv")
        if key_env is not None and not (isinstance(key_env, str) and re.match(r"^[A-Z][A-Z0-9_]*$", key_env)):
            raise ConfigError(f"Provider {name}: apiKeyEnv must name an environment variable.")
        providers[name] = Provider(name, api, base_url.rstrip("/"), key_env)
    return providers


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
        if kind not in KINDS or kind == "reply":
            raise ConfigError(f"Tool server {name}: tool {tool}'s kind must be read, write, network or exec.")
    credentials = _strings(data.get("credentials"), f"Tool server {name}: credentials")
    for credential in credentials:
        if credential not in set_.credentials:
            raise ConfigError(f"Tool server {name} names credential {credential!r}, which {set_.name} doesn't hold.")
    env = data.get("env") or {}
    if not isinstance(env, dict) or not all(isinstance(k, str) and re.match(r"^[A-Z][A-Z0-9_]*$", k) and isinstance(v, str) for k, v in env.items()):
        raise ConfigError(f"Tool server {name}: env must map variable names to text.")
    egress = data.get("egress", False)
    if not isinstance(egress, bool):
        raise ConfigError(f"Tool server {name}: egress must be true or false.")
    return ToolServer(set_.name, name, image, _strings(data.get("command"), f"Tool server {name}: command"), dict(tools), credentials, dict(env), egress)


def parse_agent(config_providers: dict[str, Provider], policies: dict[str, Policy], set_: CredentialSet, agent_id: str, data: Any) -> Agent:
    _name(agent_id, "An agent's id")
    if not isinstance(data, dict):
        raise ConfigError(f"Agent {agent_id} must be a mapping.")
    name = data.get("name") or agent_id
    instructions = data.get("instructions")
    if not isinstance(name, str) or len(name) > 80:
        raise ConfigError(f"Agent {agent_id}: name must be up to 80 characters.")
    if not isinstance(instructions, str) or not instructions.strip():
        raise ConfigError(f"Agent {agent_id}: give it instructions.")
    model = data.get("model")
    if not isinstance(model, str) or "/" not in model:
        raise ConfigError(f"Agent {agent_id}: model must be provider/model.")
    if model.split("/", 1)[0] not in config_providers:
        raise ConfigError(f"Agent {agent_id}: there's no provider {model.split('/', 1)[0]!r}.")
    tools = _strings(data.get("tools"), f"Agent {agent_id}: tools")
    for tool_server in tools:
        # Only this set's tool servers, by plain name: there's no way to write another set's.
        if tool_server not in set_.tool_servers:
            raise ConfigError(f"Agent {agent_id}: {set_.name} has no tool server {tool_server!r}.")
    extra = _strings(data.get("policies"), f"Agent {agent_id}: policies")
    for policy_id in extra:
        if policy_id not in policies:
            raise ConfigError(f"Agent {agent_id}: there's no policy {policy_id!r}.")
    schedule = None
    if data.get("schedule") is not None:
        raw = data["schedule"]
        if not isinstance(raw, dict) or not isinstance(raw.get("cron"), str) or not isinstance(raw.get("message"), str):
            raise ConfigError(f"Agent {agent_id}: schedule needs cron and message.")
        from croniter import croniter

        if not croniter.is_valid(raw["cron"]):
            raise ConfigError(f"Agent {agent_id}: {raw['cron']!r} isn't a cron expression.")
        if not raw["message"].strip():
            raise ConfigError(f"Agent {agent_id}: a schedule needs the message it starts with.")
        schedule = Schedule(raw["cron"], raw["message"])
    keep = parse_keep(set_, agent_id, tools, data.get("keep"))
    latest_only = _strings(data.get("latest_only"), f"Agent {agent_id}: latest_only")
    for tool in latest_only:
        _tool_ref(set_, agent_id, tools, tool, "latest_only")
    max_steps = data.get("max_steps", 12)
    idle_seconds = data.get("idle_seconds", 300)
    if not isinstance(max_steps, int) or not 1 <= max_steps <= 200:
        raise ConfigError(f"Agent {agent_id}: max_steps must be 1 to 200.")
    if not isinstance(idle_seconds, int) or not 0 <= idle_seconds <= 3600:
        raise ConfigError(f"Agent {agent_id}: idle_seconds must be 0 to 3600.")
    return Agent(set_.name, agent_id, name, instructions, model, tools, extra, schedule, max_steps, idle_seconds, keep, latest_only)


def _tool_ref(set_: CredentialSet, agent_id: str, tool_servers: tuple[str, ...], ref: str, what: str) -> None:
    server, _, tool = ref.partition(".")
    if server not in tool_servers or tool not in set_.tool_servers[server].tools:
        raise ConfigError(f"Agent {agent_id}: {what} names {ref!r}, which isn't one of its tools (server.tool).")


def parse_keep(set_: CredentialSet, agent_id: str, tool_servers: tuple[str, ...], data: Any) -> Keep:
    if data is None:
        return Keep()
    if not isinstance(data, dict):
        raise ConfigError(f"Agent {agent_id}: keep must be a mapping.")
    fields = {"reasoning", "content", "reply", "arguments", "tool_results"}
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
    return Keep(data.get("reasoning", True), data.get("content", True), data.get("reply", True), data.get("arguments", True), results)


def _yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text())
    except yaml.YAMLError as error:
        raise ConfigError(f"{path.name} isn't valid YAML: {error}") from None


def load_set(folder: Path, providers: dict[str, Provider], policies: dict[str, Policy]) -> CredentialSet:
    name = _name(folder.name, "A credential set's folder")
    data = _yaml(folder / "set.yaml") or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{name}/set.yaml must be a mapping.")
    details = data.get("details") or {}
    if not isinstance(details, dict):
        raise ConfigError(f"{name}: details must be a mapping.")
    credentials = _strings(data.get("credentials"), f"{name}: credentials")
    for credential in credentials:
        _name(credential, f"{name}: a credential's name")
    set_ = CredentialSet(name, str(data.get("description", "")), str(data.get("timezone", "Europe/London")), details, credentials)
    for path in sorted((folder / "tools").glob("*.yaml")):
        set_.tool_servers[path.stem] = parse_tool_server(set_, path.stem, _yaml(path))
    for path in sorted((folder / "agents").glob("*.yaml")):
        set_.agents[path.stem] = parse_agent(providers, policies, set_, path.stem, _yaml(path))
    return set_


def load(config_dir: Path, policies_dir: Path) -> Config:
    policies = load_policies(policies_dir)
    providers = parse_providers(_yaml(config_dir / "providers.yaml"))
    sets = {}
    for folder in sorted((config_dir / "sets").iterdir()) if (config_dir / "sets").is_dir() else []:
        if folder.is_dir():
            sets[folder.name] = load_set(folder, providers, policies)
    return Config(providers, policies, sets)


def agent_yaml(agent: Agent) -> str:
    """An agent as its config file, as the panel saves it."""
    data: dict[str, Any] = {
        "name": agent.name,
        "model": agent.model,
        "instructions": agent.instructions,
        "tools": list(agent.tools),
        "policies": list(agent.policies),
        "max_steps": agent.max_steps,
        "idle_seconds": agent.idle_seconds,
    }
    if agent.keep != Keep():
        data["keep"] = agent.keep.as_dict()
    if agent.latest_only:
        data["latest_only"] = list(agent.latest_only)
    if agent.schedule:
        data["schedule"] = {"cron": agent.schedule.cron, "message": agent.schedule.message}
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)
