"""Manifests: a set, its tool servers and its agents as Kubernetes-style YAML, applied through the
config API (harness/api.py; the user's choice, 2026-12-25: `apiVersion`, `kind`, `metadata` and
`spec`, several to a file between `---` lines).

    apiVersion: harness.openp41ge.dev/v1
    kind: Set | Policy | ToolServer | Agent
    metadata: { name: <name>, set: <set> }     # a Set's name is the set, and it has no set
    spec: { ... }

Each maps one to one onto the config's files (harness/config.py), which stay what the manager
reads and what's committed on the host: a Set onto `set.yaml`, a Policy onto
`policies/<name>.yaml` (the set's own, `<set>/<name>`; the user's choice, 2026-12-27), a ToolServer
onto `tools/<name>.yaml`, an Agent onto `agents/<name>.yaml`. An Agent's `triggers` become its
`schedule` (only a schedule exists yet, and one an agent). Nothing here checks what a spec says:
config.py does, the same for an apply as for any config.
"""

from __future__ import annotations

from typing import Any

import yaml

from .config import NAME, ConfigError

API_VERSION = "harness.openp41ge.dev/v1"
FILES = {"Set": "set.yaml", "Policy": "policies/{name}.yaml", "ToolServer": "tools/{name}.yaml", "Agent": "agents/{name}.yaml"}
# What each kind's spec may hold, so a misspelt setting is refused rather than ignored.
SPEC_KEYS = {
    "Set": {"description", "timezone", "details", "credentials"},
    "Policy": {"version", "severity", "applies_to", "text"},
    "ToolServer": {"image", "pull_secret", "command", "tools", "credentials", "env", "egress", "healthcheck"},
    "Agent": {"name", "instructions", "tools", "policies", "record_to", "report_to", "one_at_a_time", "keep", "latest_only",
              "max_steps", "triggers", "schedule"},
}


def parse(text: str | bytes, set_name: str) -> list[dict[str, Any]]:
    """The manifests in a file, each checked as a manifest of `set_name`, in order."""
    try:
        documents = [d for d in yaml.safe_load_all(text) if d is not None]
    except yaml.YAMLError as error:
        raise ConfigError(f"The manifests aren't valid YAML: {error}") from None
    if not documents:
        raise ConfigError("There are no manifests in it.")
    seen: set[tuple[str, str]] = set()
    for number, manifest in enumerate(documents, 1):
        where = f"Manifest {number}"
        if not isinstance(manifest, dict):
            raise ConfigError(f"{where} must be a mapping.")
        if manifest.get("apiVersion") != API_VERSION:
            raise ConfigError(f"{where}: apiVersion must be {API_VERSION}.")
        kind = manifest.get("kind")
        if kind not in FILES:
            raise ConfigError(f"{where}: kind must be Set, Policy, ToolServer or Agent.")
        if set(manifest) - {"apiVersion", "kind", "metadata", "spec"}:
            raise ConfigError(f"{where}: only apiVersion, kind, metadata and spec belong at its top.")
        metadata = manifest.get("metadata")
        if not isinstance(metadata, dict) or set(metadata) - {"name", "set"}:
            raise ConfigError(f"{where}: metadata holds name, and set for all but a Set.")
        name = metadata.get("name")
        if not isinstance(name, str) or not NAME.match(name):
            raise ConfigError(f"{where}: metadata.name must be lower case letters, digits and dashes, starting with a letter.")
        where = f"{kind} {name}"
        if kind == "Set":
            if name != set_name or "set" in metadata:
                raise ConfigError(f"{where}: this is set {set_name}'s apply, so its Set is named {set_name}, with no metadata.set.")
        elif metadata.get("set") != set_name:
            raise ConfigError(f"{where}: metadata.set must be {set_name}: a set's apply holds only its own.")
        spec = manifest.get("spec") if manifest.get("spec") is not None else {}
        if not isinstance(spec, dict):
            raise ConfigError(f"{where}: spec must be a mapping.")
        unknown = sorted(set(spec) - SPEC_KEYS[kind])
        if unknown:
            raise ConfigError(f"{where}: spec has no setting {', '.join(unknown)}.")
        if (kind, name) in seen:
            raise ConfigError(f"{where} is there twice.")
        seen.add((kind, name))
        manifest["spec"] = spec
    if ("Set", set_name) not in seen:
        raise ConfigError(f"Give the Set {set_name} too: an apply holds all of the set.")
    return documents


def _triggers_to_schedule(name: str, spec: dict[str, Any]) -> dict[str, Any]:
    spec = dict(spec)
    triggers = spec.pop("triggers", None)
    if triggers is None:
        return spec
    if "schedule" in spec:
        raise ConfigError(f"Agent {name}: give triggers or schedule, not both.")
    if not isinstance(triggers, list) or not all(isinstance(t, dict) and list(t) == ["schedule"] for t in triggers):
        raise ConfigError(f"Agent {name}: triggers is a list of schedule: {{cron}} (only schedules exist yet).")
    if len(triggers) > 1:
        raise ConfigError(f"Agent {name}: one schedule an agent, for now.")
    if triggers:
        spec["schedule"] = triggers[0]["schedule"]
    return spec


# YAML's lines are never folded, so a long value stays one line wherever it's shown (the user's
# choice, 2026-12-27: nothing in the panel breaks a line that isn't broken).
UNFOLDED = float("inf")


def to_files(manifests: list[dict[str, Any]]) -> dict[str, bytes]:
    """The set's config files, by path inside its folder, as config.py reads them."""
    files: dict[str, bytes] = {}
    for manifest in manifests:
        kind, name, spec = manifest["kind"], manifest["metadata"]["name"], manifest["spec"]
        if kind == "Agent":
            spec = _triggers_to_schedule(name, spec)
        files[FILES[kind].format(name=name)] = yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, width=UNFOLDED).encode()
    return files


def from_files(set_name: str, files: dict[str, bytes]) -> list[dict[str, Any]]:
    """A set's config files as manifests again: the Set, its policies, its tool servers, then its agents."""
    def load(path: str) -> dict[str, Any]:
        data = yaml.safe_load(files[path]) if path in files else None
        return data if isinstance(data, dict) else {}

    def manifest(kind: str, name: str, spec: dict[str, Any]) -> dict[str, Any]:
        metadata = {"name": name} if kind == "Set" else {"name": name, "set": set_name}
        return {"apiVersion": API_VERSION, "kind": kind, "metadata": metadata, "spec": spec}

    result = [manifest("Set", set_name, load("set.yaml"))]
    for folder, kind in (("policies", "Policy"), ("tools", "ToolServer"), ("agents", "Agent")):
        for path in sorted(p for p in files if p.startswith(f"{folder}/") and p.endswith(".yaml")):
            spec = load(path)
            if kind == "Agent" and "schedule" in spec:
                spec = {k: v for k, v in spec.items() if k != "schedule"} | {"triggers": [{"schedule": spec["schedule"]}]}
            result.append(manifest(kind, path[len(folder) + 1 : -len(".yaml")], spec))
    return result


def dump(manifests: list[dict[str, Any]]) -> str:
    return yaml.safe_dump_all(manifests, sort_keys=False, allow_unicode=True, width=UNFOLDED)
