"""Starting agents' and tool servers' containers, always from the fixed templates here.

Configs choose tools, policies and a tool server's image, never mounts, networks or privileges:
those come only from this file, so no config can hand a container the host. Docker access is root
on the host, which is why this is the manager's alone and never runs anything a model wrote.
"""

from __future__ import annotations

import hashlib
import logging
import json
from typing import Any

from .config import ToolServer

log = logging.getLogger("harness.launcher")

AGENT_MOUNT = "/run/agent"
TOOL_PORT = 8000
LABEL = "dev.openp41ge.harness"

# Every container: no privileges, nothing writable but a small /tmp, limited processes and memory.
SEALED: dict[str, Any] = {
    "read_only": True,
    "tmpfs": {"/tmp": "size=64m,mode=1777"},
    "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges:true"],
    "user": "65534:65534",
    "pids_limit": 128,
    "init": True,
}

# An agent: no network at all. Its only way out is the socket the manager gave it.
AGENT_TEMPLATE: dict[str, Any] = {**SEALED, "network_mode": "none", "mem_limit": "512m", "nano_cpus": 1_000_000_000, "auto_remove": True}

# A tool server: only its credential set's internal network, its own credentials read-only.
TOOL_TEMPLATE: dict[str, Any] = {**SEALED, "mem_limit": "1g", "nano_cpus": 2_000_000_000, "restart_policy": {"Name": "unless-stopped"}}


def set_network(set_name: str) -> str:
    return f"harness-set-{set_name}"


def tool_host(server: ToolServer) -> str:
    return f"harness-tool-{server.set}-{server.name}"


def egress_network(server: ToolServer) -> str:
    return f"harness-via-{server.set}-{server.name}"


# A tool server's way out, when its config lists hosts: a network of its own, internal, with the
# egress relay (harness/egress.py) and nothing else on it, so the relay is its only way out and no
# other container can be reached through it (the user's choice, 2026-12-26).
EGRESS_RELAY = "harness-egress"
EGRESS_PROXY = f"http://{EGRESS_RELAY}:3128"
# Most HTTP and gRPC clients follow these.
PROXY_ENV = {"HTTPS_PROXY": EGRESS_PROXY, "https_proxy": EGRESS_PROXY, "HTTP_PROXY": EGRESS_PROXY, "http_proxy": EGRESS_PROXY,
             "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"}


def tool_fingerprint(server: ToolServer, image_id: str, model: str = "") -> str:
    # The model is in it, so a tool server that records which model a run used restarts when it changes.
    data = {"image": image_id, "model": model, "command": server.command, "credentials": server.credentials, "env": server.env, "egress": server.egress, "template": TOOL_TEMPLATE}
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=list).encode()).hexdigest()[:16]


class Launcher:
    def __init__(self, image: str, host_run_dir: str, host_secrets_dir: str, model: str = "", manager_container: str = "harness-manager"):
        import docker  # only the manager has Docker

        self.docker = docker
        self.client = docker.from_env()
        self.image = image
        self.host_run_dir = host_run_dir.rstrip("/")
        self.host_secrets_dir = host_secrets_dir.rstrip("/")
        self.manager_container = manager_container
        self.model = model

    def start_agent(self, run_id: str, set_name: str, agent_id: str) -> str:
        mount = self.docker.types.Mount(AGENT_MOUNT, f"{self.host_run_dir}/{run_id}", type="bind", read_only=False)
        container = self.client.containers.run(
            self.image,
            ["python", "-m", "harness.agent", f"{AGENT_MOUNT}/socket"],
            name=f"harness-agent-{set_name}-{agent_id}-{run_id[-6:]}".lower(),
            mounts=[mount],
            labels={LABEL: "agent", f"{LABEL}.set": set_name, f"{LABEL}.agent": agent_id, f"{LABEL}.run": run_id},
            detach=True,
            **AGENT_TEMPLATE,
        )
        return container.id

    def clear_agents(self, set_name: str | None = None, agent_id: str | None = None, keep: frozenset[str] = frozenset()) -> list[str]:
        """Removes agents' containers that no live run owns (those of the runs in keep stay), of one
        agent, one set's or all: left by a manager that restarted, or stuck. Says which runs they were."""
        labels = [f"{LABEL}=agent"]
        if set_name:
            labels.append(f"{LABEL}.set={set_name}")
        if agent_id:
            labels.append(f"{LABEL}.agent={agent_id}")
        gone = []
        for container in self.client.containers.list(all=True, filters={"label": labels}):
            run_id = container.labels.get(f"{LABEL}.run", "")
            if run_id in keep:
                continue
            try:
                container.remove(force=True)
                gone.append(run_id)
            except (self.docker.errors.NotFound, self.docker.errors.APIError):
                pass
        return gone

    def stop(self, container_id: str) -> None:
        try:
            self.client.containers.get(container_id).kill()
        except self.docker.errors.NotFound:
            pass
        except self.docker.errors.APIError:
            pass

    def _network(self, set_name: str):
        name = set_network(set_name)
        try:
            network = self.client.networks.get(name)
        except self.docker.errors.NotFound:
            network = self.client.networks.create(name, driver="bridge", internal=True, labels={LABEL: "set", f"{LABEL}.set": set_name})
        network.reload()
        if self.manager_container not in [c.name for c in network.containers]:
            network.connect(self.manager_container)
        return network

    def ensure_tool_server(self, server: ToolServer) -> str:
        """Starts the tool server, or restarts it if its config or image changed. Returns its host name."""
        network = self._network(server.set)
        name = tool_host(server)
        image = self.client.images.get(server.image)
        fingerprint = tool_fingerprint(server, image.id, self.model)
        try:
            existing = self.client.containers.get(name)
            if existing.labels.get(f"{LABEL}.fingerprint") == fingerprint and existing.status == "running":
                return name
            existing.remove(force=True)
        except self.docker.errors.NotFound:
            pass
        mounts = [
            # A bind mount fails if the key isn't there, rather than Docker creating a folder as root.
            self.docker.types.Mount(f"/run/secrets/{credential}", f"{self.host_secrets_dir}/{server.set}/{credential}", type="bind", read_only=True)
            for credential in server.credentials
        ]
        container = self.client.containers.create(
            server.image,
            list(server.command) or None,
            name=name,
            hostname=name,
            network=network.name,
            mounts=mounts,
            environment={**server.env, **(PROXY_ENV if server.egress else {}),
                         "HARNESS_SET": server.set, "HARNESS_MODEL": self.model, "HARNESS_TOOL_PORT": str(TOOL_PORT)},
            labels={LABEL: "tool", f"{LABEL}.set": server.set, f"{LABEL}.fingerprint": fingerprint},
            **TOOL_TEMPLATE,
        )
        if server.egress:
            self._egress(server).connect(container)
        container.start()
        return name

    def pull(self, image: str, login: dict[str, str] | None) -> bool:
        """Pulls an image named by its digest (config.DIGEST), unless the host has it: Docker checks
        what it's sent against the digest, so it's exactly the image applied. Says whether it pulled
        it (one the host had already isn't the harness's to remove later: images.py)."""
        try:
            self.client.images.get(image)
            return False
        except self.docker.errors.ImageNotFound:
            pass
        self.client.images.pull(image, auth_config=login)
        return True

    def remove_image(self, ref: str) -> bool:
        """Removes an image the harness pulled once no container, running or not, is made from it.
        Removing it by the name it was pulled as leaves it if anything else on the host names it too.
        Says whether it's gone (False: still used, so it's tried again later)."""
        try:
            image = self.client.images.get(ref)
        except self.docker.errors.ImageNotFound:
            return True
        if any(container.attrs.get("Image") == image.id for container in self.client.containers.list(all=True)):
            return False
        try:
            self.client.images.remove(ref)
        except self.docker.errors.ImageNotFound:
            pass
        except self.docker.errors.APIError as error:
            log.info("Image %s is kept for now: %s", ref, error)
            return False
        return True

    def stop_tool_server(self, server: ToolServer) -> None:
        """Removes the tool server: no live run uses it (the user's choice, 2026-12-26)."""
        try:
            self.client.containers.get(tool_host(server)).remove(force=True)
        except self.docker.errors.NotFound:
            pass

    def clear_tools(self, set_name: str | None = None, keep: frozenset[str] = frozenset()) -> list[str]:
        """Removes the set's tool servers (every set's, with none named) but those named in keep:
        gone from its config, the set itself gone, or left from before a restart. Says which."""
        gone = []
        labels = [f"{LABEL}=tool"] + ([f"{LABEL}.set={set_name}"] if set_name else [])
        for container in self.client.containers.list(all=True, filters={"label": labels}):
            name = container.name.removeprefix(f"harness-tool-{set_name}-") if set_name else container.name.removeprefix("harness-tool-")
            if name in keep:
                continue
            try:
                container.remove(force=True)
                gone.append(name)
            except (self.docker.errors.NotFound, self.docker.errors.APIError):
                pass
        return gone

    def _egress(self, server: ToolServer):
        name = egress_network(server)
        try:
            network = self.client.networks.get(name)
        except self.docker.errors.NotFound:
            network = self.client.networks.create(name, driver="bridge", internal=True,
                                                  labels={LABEL: "egress", f"{LABEL}.set": server.set, f"{LABEL}.tool": server.name})
        network.reload()
        if EGRESS_RELAY not in [c.name for c in network.containers]:
            network.connect(EGRESS_RELAY)
        return network

    def egress_address(self, server: ToolServer) -> str:
        """The tool server's address on its way out, which the relay knows it by. The relay is
        connected again if it was restarted since."""
        self._egress(server)
        container = self.client.containers.get(tool_host(server))
        return container.attrs["NetworkSettings"]["Networks"][egress_network(server)]["IPAddress"]
