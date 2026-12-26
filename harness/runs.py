"""Runs: an agent started in its own sealed container by a trigger (its schedule), and everything it
does passing through here. Nobody prompts an agent (the user's choice, 2026-12-25: the harness is
for automation, and prompts get in its way): an agent does one thing, said once, in its
instructions, and each run starts with a line from the harness saying what started it (the user's
choice, 2026-12-26: a single prompt, set by the user, beside its tools and policies).

The agent's container has no network. Its only way out is a Unix socket in a folder of its own,
speaking JSON lines. The manager keeps the conversation itself, so the record can't be forged
from inside the container: the agent can ask for the model's next step, ask for a tool call the
model actually made, and say it's done. Each tool call is reviewed against the agent's policies
before it runs, and a high-severity flag holds it until the user approves (the user's choice,
2026-12-23).

Containers start only when a trigger needs them (the user's choice, 2026-12-25): the agent's tool
servers first, each waited for until its healthcheck answers, then the agent's own, thrown away
once it answers, like GitLab Runner's autoscaled jobs (the user's idea, 2026-12-23). A tool server
is stopped too once no live run uses it (the user's choice, 2026-12-26): nothing of one run is left
in it for the next, so what a business keeps goes to its own storage, never a tool server's memory.

The harness keeps nothing of a run (the user's rule, 2026-12-24): each event, as the agent's keep
setting leaves it, is handed to the tool its agent names (record_to) before the run goes on, by
the manager itself, never the model. An event that can't be handed over stops the run, so no
action happens unrecorded.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .config import Agent, Config, CredentialSet, Policy, ToolServer
from .launcher import TOOL_PORT, tool_host
from .provider import OpenAICompatible
from .memory import Memory, new_id, now
from .reviewer import Action, Reviewer, Verdict, decide
from .runlog import RunLog
from .runlog import entry as log_entry

log = logging.getLogger("harness.runs")


class RunError(RuntimeError):
    pass


class RecordError(RunError):
    pass


@dataclass
class LiveRun:
    meta: dict[str, Any]
    agent: Agent
    set: CredentialSet
    policies: list[Policy]
    adapter: Any
    model: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    tools: list[dict[str, Any]] = field(default_factory=list)
    tool_index: dict[str, tuple[ToolServer, str, str, str]] = field(default_factory=dict)
    inbox: asyncio.Queue = field(default_factory=asyncio.Queue)
    pending: dict[str, dict[str, Any]] = field(default_factory=dict)
    steps: int = 0
    task: str = ""
    last_content: str = ""
    stopped_at_limit: bool = False
    answered: int = 0
    connected: bool = False
    done: asyncio.Event = field(default_factory=asyncio.Event)
    container: str | None = None
    recorder: Any = None  # the way to its record tool (tools.Recorder), one connection a run
    recorded: int = 0
    record_failed: bool = False
    thoughts: list[str] = field(default_factory=list)  # the model's thinking, a step each, for the reviewer
    egress_addresses: dict[str, str] = field(default_factory=dict)  # a tool server with egress -> its address
    tool_servers: list[Any] = field(default_factory=list)  # those it took up, each released as it ends
    warnings: list[str] = field(default_factory=list)  # tool results flagged: told to the reviews after them
    approvals: list[dict[str, Any]] = field(default_factory=list)  # each hold's facts, for the run log
    connections: list[dict[str, Any]] = field(default_factory=list)  # what its tool servers reached, this run


def kept(event: dict[str, Any], field_name: str, keep: bool) -> dict[str, Any]:
    """The event as recorded: a field the agent's config doesn't keep is replaced by its length."""
    if keep or event.get(field_name) in (None, "", [], {}):
        return event
    value = event[field_name]
    size = len(value) if isinstance(value, str) else len(json.dumps(value, ensure_ascii=False))
    return {**event, field_name: None, "not_kept": [*event.get("not_kept", []), {"field": field_name, "characters": size}]}


THINKING_LIMIT = 6000  # characters of an agent's thinking a review is told, the most recent


# A tool result is reviewed in pieces of this many characters, at most this many pieces.
RESULT_PIECE = 12000
RESULT_PIECES = 4


def warned(live: "LiveRun") -> str:
    """The tool results flagged so far in the run, for the reviews after them: facts the harness
    recorded, as what came into the agent bears on what it does next."""
    if not live.warnings:
        return ""
    return "Earlier in this run, what tools returned to the agent was flagged:\n" + "\n".join(f"- {w}" for w in live.warnings[-10:])


def worst(verdicts: tuple[Verdict, ...]) -> Verdict:
    """One policy's verdicts on a result's pieces: a violation, then no answer, then fine."""
    return max(verdicts, key=lambda v: 2 if v.violation is True else 1 if v.violation is None else 0)


def thinking_for_review(thoughts: list[str], limit: int = THINKING_LIMIT) -> str:
    """The run's thinking, a step each, most recent last, cut from the oldest end to the limit."""
    steps = [f"Step {number}:\n{text.strip()}" for number, text in enumerate(thoughts, 1) if text and text.strip()]
    said = "\n\n".join(steps)
    if len(said) <= limit:
        return said
    return "[earlier thinking cut]\n" + said[-limit:]


def connections_during(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The connections a tool server made, or moved data on, between two of the relay's snapshots."""
    prior = {c["id"]: c for c in before}
    during = []
    for connection in after:
        earlier = prior.get(connection["id"])
        up = connection["up"] - (earlier["up"] if earlier else 0)
        down = connection["down"] - (earlier["down"] if earlier else 0)
        if earlier is None or up or down:
            during.append({"host": connection["host"], "port": connection["port"], "allowed": connection["allowed"],
                           "reason": connection["reason"], "up": up, "down": down, "new": earlier is None})
    return during


def describe_connections(connections: list[dict[str, Any]]) -> str:
    def size(count: int) -> str:
        return f"{count} bytes" if count < 1024 else f"{count / 1024:.1f} KB" if count < 1024 * 1024 else f"{count / 1024 / 1024:.1f} MB"
    lines = []
    for c in connections:
        if c["allowed"]:
            lines.append(f"- {c['host']}:{c['port']}, {'opened' if c.get('new', True) else 'kept open'}: sent {size(c['up'])}, received {size(c['down'])}")
        else:
            lines.append(f"- {c['host']}:{c['port']}, refused: {c['reason']}")
    return "\n".join(lines)


def kept_arguments(arguments: dict[str, Any], keep: bool) -> dict[str, Any]:
    """Arguments not kept are recorded by name and length only."""
    if keep:
        return arguments
    return {name: f"[not kept: {len(json.dumps(value, ensure_ascii=False))} characters]" for name, value in arguments.items()}


def tool_schema(server: ToolServer, tool: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {"name": f"{server.name}__{tool['name']}", "description": tool["description"][:1000], "parameters": tool["schema"]},
    }


def _arguments(call: dict[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(call.get("arguments") or "{}")
    except ValueError:
        return {"raw": call.get("arguments")}
    return value if isinstance(value, dict) else {"raw": value}


class RunEngine:
    def __init__(
        self,
        load_config: Callable[[], Config],
        memory: Memory,
        model: OpenAICompatible,
        model_name: str,
        reviewer: Reviewer,
        launcher: Any,
        tools: Any,
        run_dir: Path,
        max_concurrent: int = 4,
        hold_seconds: int = 3600,
        connect_seconds: int = 60,
        max_run_seconds: int = 7200,
        state: Any = None,
        egress: Any = None,
        runlog: Any = None,
    ):
        self.load_config = load_config
        self.memory = memory
        # The one model every agent runs on, the manager's setting.
        self.model = model
        self.model_name = model_name
        self.reviewer = reviewer
        self.launcher = launcher
        self.tools = tools
        # The egress relay's control (egress.Link), for tool servers with hosts to reach: one call at
        # a time each, so every connection belongs to one call (the user's choice, 2026-12-26).
        self.egress = egress
        # Who, what and when of each ended run, kept for days (harness/runlog.py), never what it said.
        self.runlog = runlog if runlog is not None else RunLog(None)
        self.egress_locks: dict[tuple[str, str], asyncio.Lock] = {}
        self.egress_seen: dict[tuple[str, str], set[int]] = {}
        # Tool servers in use, by (set, name): how many live runs (or records told) use each, and a
        # lock each so one isn't started while it's being stopped.
        self.tool_users: dict[tuple[str, str], int] = {}
        self.tool_locks: dict[tuple[str, str], asyncio.Lock] = {}
        self.run_dir = run_dir
        self.slots = asyncio.Semaphore(max_concurrent)
        self.hold_seconds = hold_seconds
        self.connect_seconds = connect_seconds
        self.max_run_seconds = max_run_seconds
        self.live: dict[str, LiveRun] = {}
        self.holds: dict[str, tuple[dict[str, Any], asyncio.Future]] = {}
        self.tasks: set[asyncio.Task] = set()
        # Its own running state, kept on the host (harness/state.py), and whether it's draining for a
        # deploy: finishing what's live and starting nothing new (the user's choice, 2026-12-26).
        from .state import State

        self.state = state if state is not None else State()
        self.draining = False

    # MARK: Starting

    async def begin(self, set_name: str, agent_id: str, trigger: str) -> dict[str, Any]:
        """Starts an agent from a trigger, with the harness's line saying what started it."""
        config = self.load_config()
        return await self.start(set_name, agent_id, opening(trigger, config.sets[set_name].timezone), trigger)

    async def start(self, set_name: str, agent_id: str, message: str, trigger: str) -> dict[str, Any]:
        if not message.strip():
            raise RunError("Give the agent a message.")
        if self.draining:
            raise RunError("The harness is draining for a deploy: it starts nothing new until it's back.")
        config = self.load_config()
        agent = config.agent(set_name, agent_id)
        if agent.one_at_a_time:
            # Checked and the run added with no await between, so two starts can't both pass.
            running = next((run_id for run_id, live in self.live.items() if live.set.name == set_name and live.agent.id == agent_id), None)
            if running:
                raise RunError(f"{agent.name} is already running (run {running}): wait for it to end.")
        meta = self.memory.new_run(set_name, agent_id, trigger, message)
        live = LiveRun(meta, agent, config.sets[set_name], config.policies_for(agent), self.model, self.model_name)
        live.inbox.put_nowait(message)
        self.live[meta["id"]] = live
        self.state.run_started(meta["id"], set_name, agent_id, trigger, meta["started"], self.model_name)
        task = asyncio.create_task(self._lifecycle(live))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return meta

    def decide(self, set_name: str, approval_id: str, approve: bool, by: str) -> None:
        held = self.holds.get(approval_id)
        if not held or held[0]["set"] != set_name:
            raise RunError("That action is no longer waiting.")
        approval, future = held
        approval["decided_by"] = by
        if not future.done():
            future.set_result("approved" if approve else "refused")

    # MARK: A run's life

    def _save(self, live: LiveRun, **fields: Any) -> None:
        live.meta.update(fields)

    async def _event(self, live: LiveRun, event: dict[str, Any], record: bool = True) -> None:
        """Held for the panel, and handed to the agent's record_to before anything goes on."""
        event = self.memory.append(live.meta["id"], event)
        if not record:
            return
        if live.record_failed:
            raise RecordError("The run's record can't be handed over.")
        try:
            if live.recorder is None:
                raise RecordError("its tool server isn't ready")
            # (Tried again with the same seq if it fails: the business keeps a repeat once.)
            arguments = {"run": live.meta["id"], "set": live.set.name, "agent": live.agent.id, "seq": live.recorded, "event": event}
            text, is_error = await live.recorder.send(arguments)
            if is_error:
                raise RecordError(text[:300])
            live.recorded += 1
            self.state.run_recorded(live.meta["id"], live.recorded)
        except Exception as error:
            log.error("Run %s: its record couldn't be handed to %s (%s)", live.meta["id"], live.agent.record_to, error)
            live.record_failed = True
            message = f"Its record couldn't be handed to {live.agent.record_to}, so the run was stopped ({str(error)[:200]})."
            live.meta["error"] = live.meta.get("error") or message
            live.done.set()
            raise RecordError(message) from None

    def _system_prompt(self, live: LiveRun) -> str:
        today = datetime.now(ZoneInfo(live.set.timezone)).strftime("%A %d %B %Y, %H:%M")
        return (
            f"{live.agent.instructions.strip()}\n\n---\n"
            f"You are {live.agent.name}, an agent for {live.set.name}. It is {today} ({live.set.timezone}).\n"
            "Every tool call is checked against security policies before it runs. Some wait for the "
            "administrator's approval, and a refused call comes back saying so: don't try to work around a refusal."
        )

    async def _use_tool_server(self, server: Any) -> str:
        """Starts the tool server if no live run has it up, counting this use. Released with
        _release_tool_server, whatever happens after."""
        key = (server.set, server.name)
        self.tool_users[key] = self.tool_users.get(key, 0) + 1
        async with self.tool_locks.setdefault(key, asyncio.Lock()):
            return await asyncio.to_thread(self.launcher.ensure_tool_server, server)

    async def _release_tool_server(self, server: Any) -> None:
        """One use of the tool server is over: the last stops it, and its way out is closed."""
        key = (server.set, server.name)
        self.tool_users[key] = self.tool_users.get(key, 1) - 1
        if self.tool_users[key] > 0:
            return
        async with self.tool_locks.setdefault(key, asyncio.Lock()):
            if self.tool_users.get(key, 0) > 0:
                return  # (another run took it up meanwhile)
            self.tool_users.pop(key, None)
            self.egress_seen.pop(key, None)
            if server.egress and self.egress is not None and self.egress.drop_rule(server.set, server.name):
                await self.egress.push()
            try:
                await asyncio.to_thread(self.launcher.stop_tool_server, server)
            except Exception:
                log.exception("Couldn't stop tool server %s/%s", server.set, server.name)

    async def _prepare_tools(self, live: LiveRun) -> None:
        for server_name in live.agent.tools:
            server = live.set.tool_servers[server_name]
            live.tool_servers.append(server)
            host = await self._use_tool_server(server)
            # Ready when its healthcheck says so (its config's), and not before.
            check = server.healthcheck
            if check is None or not await self.tools.healthy(host, TOOL_PORT, check.path, check.timeout_seconds):
                raise RunError(f"Tool server {server_name} wasn't healthy within {check.timeout_seconds if check else 0} seconds (GET {check.path if check else '?'}).")
            if server.egress and self.egress is not None:
                address = await asyncio.to_thread(self.launcher.egress_address, server)
                live.egress_addresses[server.name] = address
                self.egress.set_rule(address, server.set, server.name, server.egress)
                await self.egress.push()
            try:
                listed = await self.tools.list_tools(host, TOOL_PORT)
            except Exception as error:
                raise RunError(f"Tool server {server_name} is healthy but didn't list its tools: {error}") from None
            for tool in listed:
                if f"{server.name}.{tool['name']}" == live.agent.record_to and server.tools.get(tool["name"]) == "record":
                    live.recorder = self.tools.recorder(host, TOOL_PORT, tool["name"])
                # Only the tools the config lists, with the kind it gives them; never a record tool.
                elif server.tools.get(tool["name"], "record") != "record":
                    schema = tool_schema(server, tool)
                    live.tools.append(schema)
                    live.tool_index[schema["function"]["name"]] = (server, tool["name"], server.tools[tool["name"]], host)

    async def _lifecycle(self, live: LiveRun) -> None:
        run_id = live.meta["id"]
        folder = self.run_dir / run_id
        server = None
        try:
            async with self.slots:
                self._save(live, status="running")
                await self._prepare_tools(live)
                if live.recorder is None:
                    raise RunError(f"Its tool server doesn't offer {live.agent.record_to}, the tool its record goes to.")
                live.messages.append({"role": "system", "content": self._system_prompt(live)})
                await self._event(live, {
                    "type": "started", "trigger": live.meta["trigger"], "model": live.model,
                    "tools": [schema["function"]["name"] for schema in live.tools],
                    "policies": [f"{p.id}@{p.version}" for p in live.policies],
                    "system": live.messages[0]["content"],
                })
                folder.mkdir(parents=True)
                folder.chmod(0o711)
                socket_path = folder / "socket"
                server = await asyncio.start_unix_server(lambda r, w: self._serve(live, r, w), path=str(socket_path))
                socket_path.chmod(0o666)  # the agent runs as nobody; only its own folder is mounted
                # Nothing of this agent's left running from before: a container no live run owns
                # (a restart's, or one stuck) is removed before this one starts.
                left = await asyncio.to_thread(self.launcher.clear_agents, live.set.name, live.agent.id, frozenset(self.live))
                if left:
                    log.warning("Run %s: removed %s's containers left from runs %s", run_id, live.agent.id, ", ".join(left))
                live.container = await asyncio.to_thread(self.launcher.start_agent, run_id, live.set.name, live.agent.id)
                watchdog = asyncio.create_task(self._watch_connect(live))
                try:
                    await asyncio.wait_for(live.done.wait(), timeout=self.max_run_seconds)
                except asyncio.TimeoutError:
                    raise RunError("The run went on longer than it may.") from None
                finally:
                    watchdog.cancel()
                if live.meta.get("error"):
                    self._save(live, status="failed", finished=now())
                else:
                    self._save(live, status="finished", finished=now())
        except Exception as error:
            log.exception("Run %s failed", run_id)
            self._save(live, status="failed", finished=now(), error=live.meta.get("error") or str(error))
            try:
                # Before its recorder is ready, the error is only shown, and is in the run's summary.
                await self._event(live, {"type": "error", "message": str(error)}, record=live.recorder is not None and not live.record_failed)
            except RecordError:
                pass
        finally:
            live.done.set()
            if server:
                server.close()
            if live.container:
                await asyncio.to_thread(self.launcher.stop, live.container)
            shutil.rmtree(folder, ignore_errors=True)
            self.live.pop(run_id, None)
            meta = live.meta
            summary = {key: meta[key] for key in ("trigger", "started", "finished", "counts", "error")}
            try:
                await self._event(live, {"type": "ended", "status": meta["status"], "run": summary}, record=live.recorder is not None and not live.record_failed)
            except RecordError:
                pass
            if live.recorder is not None:
                await live.recorder.close()
            for used in live.tool_servers:
                await self._release_tool_server(used)
            try:
                self.runlog.add(log_entry(meta, self.model_name, live.approvals))
            except Exception:
                log.exception("Run %s couldn't be added to the run log", run_id)
            self.state.run_ended(run_id)
            self.memory.ended(run_id)

    async def _watch_connect(self, live: LiveRun) -> None:
        await asyncio.sleep(self.connect_seconds)
        if not live.connected:
            live.meta["error"] = "The agent's container didn't connect."
            live.done.set()

    # MARK: The agent's socket

    async def _serve(self, live: LiveRun, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if live.connected:  # one connection per run
            writer.close()
            return
        live.connected = True
        try:
            while not live.done.is_set():
                line = await reader.readline()
                if not line:
                    break
                try:
                    request = json.loads(line)
                    response = await self._op(live, request)
                except Exception as error:
                    log.exception("Run %s: request failed", live.meta["id"])
                    response = {"error": str(error)[:300]}
                writer.write((json.dumps(response) + "\n").encode())
                await writer.drain()
                if response.get("stop"):
                    break
        finally:
            writer.close()
            live.done.set()

    async def _op(self, live: LiveRun, request: dict[str, Any]) -> dict[str, Any]:
        op = request.get("op")
        if op == "next":
            return await self._next(live)
        if op == "model":
            return await self._model(live)
        if op == "tool":
            return await self._tool(live, str(request.get("id", "")))
        if op == "reply":
            return await self._reply(live)
        return {"error": "Unknown request."}

    async def _next(self, live: LiveRun) -> dict[str, Any]:
        """The run's opening line for the agent, or stop once it's answered it."""
        if live.answered:
            return {"stop": True}
        try:
            message = await asyncio.wait_for(live.inbox.get(), timeout=5)
        except asyncio.TimeoutError:
            return {"stop": True}
        # What the reviewer and an approval are told the agent is doing: its job, in its instructions
        # (its single prompt), then what started this run.
        task = f"{live.agent.instructions.strip()}\n\n{message}"
        live.task, live.steps, live.stopped_at_limit, live.last_content = task, 0, False, ""
        live.messages.append({"role": "user", "content": message})
        await self._event(live, {"type": "user", "content": message})
        self._save(live, status="running")
        return {"ok": True}

    def _fill_pending(self, live: LiveRun) -> None:
        for call_id in list(live.pending):
            live.messages.append({"role": "tool", "tool_call_id": call_id, "content": "Not run."})
        live.pending.clear()

    async def _model(self, live: LiveRun) -> dict[str, Any]:
        self._fill_pending(live)
        if live.steps >= live.agent.max_steps:
            live.stopped_at_limit = True
            await self._event(live, {"type": "step_limit", "steps": live.steps})
            return {"tool_calls": []}
        live.steps += 1
        try:
            result = await live.adapter.chat(live.model, live.messages, tools=live.tools or None, max_tokens=8192)
        except Exception as error:
            await self._event(live, {"type": "error", "message": str(error)})
            live.meta["error"] = str(error)
            return {"tool_calls": []}
        counts = live.meta["counts"]
        counts["model_calls"] += 1
        counts["prompt_tokens"] += int(result["usage"].get("prompt_tokens", 0))
        counts["completion_tokens"] += int(result["usage"].get("completion_tokens", 0))
        assistant: dict[str, Any] = {"role": "assistant", "content": result["content"]}
        if result["tool_calls"]:
            assistant["tool_calls"] = [
                {"id": call["id"], "type": "function", "function": {"name": call["name"], "arguments": call["arguments"]}}
                for call in result["tool_calls"]
            ]
        live.messages.append(assistant)
        live.thoughts.append(result["reasoning"] or "")
        live.pending = {call["id"]: call for call in result["tool_calls"]}
        live.last_content = result["content"]
        keep = live.agent.keep
        calls = [{**call, "arguments": json.dumps(kept_arguments(_arguments(call), keep.arguments))} for call in result["tool_calls"]]
        event = {
            "type": "model", "content": result["content"], "reasoning": result["reasoning"],
            "tool_calls": calls, "usage": result["usage"], "finish_reason": result["finish_reason"],
        }
        await self._event(live, kept(kept(event, "content", keep.content), "reasoning", keep.reasoning))
        self._save(live)
        return {"tool_calls": [call["id"] for call in result["tool_calls"]]}

    async def _tool(self, live: LiveRun, call_id: str) -> dict[str, Any]:
        call = live.pending.pop(call_id, None)
        if call is None:
            return {"error": "The model made no such call."}
        text = await self._run_tool(live, call)
        entry = live.tool_index.get(call["name"])
        if entry and f"{entry[0].name}.{entry[1]}" in live.agent.latest_only:
            # Only the newest result of this tool stays in the model's context.
            earlier = {c["id"] for m in live.messages if m.get("role") == "assistant" for c in m.get("tool_calls", []) if c["function"]["name"] == call["name"]}
            for message in live.messages:
                if message.get("role") == "tool" and message.get("tool_call_id") in earlier:
                    message["content"] = "[An earlier result, removed to save room: it has been dealt with.]"
        live.messages.append({"role": "tool", "tool_call_id": call_id, "content": text})
        return {"ok": True}

    async def _run_tool(self, live: LiveRun, call: dict[str, Any]) -> str:
        counts = live.meta["counts"]
        entry = live.tool_index.get(call["name"])
        if entry is None:
            counts["refused"] += 1
            await self._event(live, {"type": "refused", "id": call["id"], "tool": call["name"], "reason": "Not one of this agent's tools."})
            return f"Refused: {call['name']} isn't one of your tools."
        server, tool, kind, host = entry
        try:
            arguments = json.loads(call["arguments"] or "{}")
            if not isinstance(arguments, dict):
                raise ValueError
        except ValueError:
            counts["refused"] += 1
            await self._event(live, {"type": "refused", "id": call["id"], "tool": call["name"], "reason": "Its arguments weren't a JSON object."})
            return "Refused: the arguments weren't a JSON object."
        context = ""
        if server.egress:
            context = f"Tool server {server.name} may reach only: {', '.join(server.egress)}."
            if live.connections:
                context += f"\nWhat its tool servers reached earlier in this run:\n{describe_connections(live.connections[-20:])}"
        context = "\n".join(filter(None, [context, warned(live)]))
        action = Action(kind, live.set.name, live.agent.id, live.task, f"{server.name}.{tool}({json.dumps(arguments, ensure_ascii=False)})",
                        context, thinking_for_review(live.thoughts))
        verdicts = await self.reviewer.review(action, live.policies, live.set.details)
        decision = decide(verdicts)
        keep = live.agent.keep
        await self._event(live, {
            "type": "tool_call", "id": call["id"], "tool": f"{server.name}.{tool}", "kind": kind,
            "arguments": kept_arguments(arguments, keep.arguments),
            "review": [verdict.as_dict() for verdict in verdicts], "decision": decision,
        })
        if decision == "flag":
            counts["flagged"] += 1
        if decision == "hold":
            counts["held"] += 1
            outcome = await self._hold(live, call, server, tool, kind, arguments, verdicts)
            if outcome != "approved":
                counts["refused"] += 1
                message = "Refused by the administrator." if outcome == "refused" else "Not approved in time, so not run."
                await self._event(live, {"type": "tool_result", "id": call["id"], "error": True, "content": message})
                return message
        if server.egress and self.egress is not None:
            text, is_error, connections, between = await self._call_with_egress(live, server, tool, host, arguments)
        else:
            text, is_error, connections, between = *(await self._call(host, tool, arguments)), [], []
        counts["tool_calls"] += 1
        result_event = {"type": "tool_result", "id": call["id"], "error": is_error, "content": text}
        if server.egress:
            result_event["connections"] = connections
            if between:
                result_event["connections_between_calls"] = between
        await self._event(live, kept(kept(kept(result_event, "content", keep.result(f"{server.name}.{tool}")),
                                          "connections", keep.connections), "connections_between_calls", keep.connections))
        self._save(live)
        if server.egress and (connections or between or connections is None):
            withheld = await self._review_connections(live, call, server, tool, arguments, connections, between)
            if withheld:
                return withheld
        withheld = await self._review_result(live, call, server, tool, arguments, text)
        return withheld or text

    async def _review_result(self, live: LiveRun, call: dict[str, Any], server: ToolServer, tool: str, arguments: dict[str, Any], text: str) -> str | None:
        """What a tool returned, reviewed before the agent reads it (the user's rule, 2026-12-26:
        everything into an agent and out of it is reviewed), against the policies for results, such
        as openp41ge/injection. A flag warns, and is told to every review after it in the run; a hold
        (a high policy's) withholds the result until the user decides. Returns what the agent gets
        instead, or None. A long result is judged a piece at a time, the worst verdict counting."""
        if not text.strip() or not any("result" in policy.applies_to for policy in live.policies):
            return None
        counts = live.meta["counts"]
        call_text = f"{server.name}.{tool}({json.dumps(arguments, ensure_ascii=False)})"
        pieces = [text[at:at + RESULT_PIECE] for at in range(0, min(len(text), RESULT_PIECE * RESULT_PIECES), RESULT_PIECE)]
        judged = await asyncio.gather(*(
            self.reviewer.review(Action("result", live.set.name, live.agent.id, live.task,
                                        f"{call_text} returned{f' (part {n + 1} of {len(pieces)})' if len(pieces) > 1 else ''}:\n{piece}",
                                        warned(live)), live.policies, live.set.details)
            for n, piece in enumerate(pieces)))
        verdicts = [worst(each) for each in zip(*judged)]
        if len(text) > RESULT_PIECE * RESULT_PIECES:
            verdicts.append(Verdict("harness/result-size", 1, "medium", None,
                                    f"Only the first {RESULT_PIECE * RESULT_PIECES:,} of its {len(text):,} characters were reviewed."))
        decision = decide(verdicts)
        await self._event(live, {"type": "result_review", "id": call["id"], "tool": f"{server.name}.{tool}",
                                 "review": [verdict.as_dict() for verdict in verdicts], "decision": decision})
        if decision == "allow":
            return None
        counts["flagged" if decision == "flag" else "held"] += 1
        live.warnings += [f"{call_text}'s result was flagged by {v.policy}: {v.rationale}" for v in verdicts if v.violation is not False]
        if decision == "flag":
            return None
        outcome = await self._hold(live, call, server, tool, "result", arguments, verdicts, withheld=True)
        if outcome == "approved":
            return None
        counts["refused"] += 1
        return ("Its result was withheld: what the tool returned was refused by the administrator." if outcome == "refused"
                else "Its result was withheld: what the tool returned wasn't approved in time.")

    async def _call(self, host: str, tool: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        try:
            return await self.tools.call(host, TOOL_PORT, tool, arguments)
        except Exception as error:
            return f"The tool failed ({error.__class__.__name__}).", True

    async def _call_with_egress(self, live: LiveRun, server: ToolServer, tool: str, host: str, arguments: dict[str, Any]):
        """The call, alone on its tool server, between two of the relay's snapshots: what it reached
        while it ran, and what the tool server opened since its last call. None if the relay
        couldn't be asked."""
        key = (server.set, server.name)
        address = live.egress_addresses.get(server.name, "")
        async with self.egress_locks.setdefault(key, asyncio.Lock()):
            before = await self.egress.snapshot(address)
            text, is_error = await self._call(host, tool, arguments)
            after = await self.egress.snapshot(address)
        if before is None or after is None:
            return text, is_error, None, []
        seen = self.egress_seen.get(key)
        # (On the first call since the manager started, what came before is where it starts from.)
        between = [] if seen is None else connections_during([], [c for c in before if c["id"] not in seen])
        self.egress_seen[key] = {c["id"] for c in after}
        during = connections_during(before, after)
        live.connections.extend(between + during)
        return text, is_error, during, between

    async def _review_connections(self, live: LiveRun, call: dict[str, Any], server: ToolServer, tool: str, arguments: dict[str, Any],
                                  connections: list[dict[str, Any]] | None, between: list[dict[str, Any]]) -> str | None:
        """The connections a call made, reviewed as a network action against the call, before the
        agent sees its result (the user's choice, 2026-12-26). Held, the agent gets nothing until the
        user decides; refused, it's told so. Returns what the agent gets instead, or None."""
        counts = live.meta["counts"]
        if connections is None:
            verdicts = [Verdict("harness/egress-relay", 1, "high", None, "The egress relay couldn't say what this call connected to.")]
        else:
            facts = f"Tool server {server.name} may reach only: {', '.join(server.egress)}."
            if between:
                facts += f"\nBefore this call, between calls, it opened:\n{describe_connections(between)}"
            description = (f"While {server.name}.{tool}({json.dumps(arguments, ensure_ascii=False)}) ran, its tool server's connections:\n"
                           f"{describe_connections(connections) or '- none'}")
            action = Action("network", live.set.name, live.agent.id, live.task, description, facts, thinking_for_review(live.thoughts))
            verdicts = await self.reviewer.review(action, live.policies, live.set.details)
        decision = decide(verdicts)
        shown = [] if connections is None else connections + between
        await self._event(live, kept({"type": "connections_review", "id": call["id"], "tool": f"{server.name}.{tool}", "connections": shown,
                                      "review": [verdict.as_dict() for verdict in verdicts], "decision": decision}, "connections", live.agent.keep.connections))
        if decision == "flag":
            counts["flagged"] += 1
        if decision != "hold":
            return None
        counts["held"] += 1
        outcome = await self._hold(live, call, server, tool, "network", arguments, verdicts, connections=shown)
        if outcome == "approved":
            return None
        counts["refused"] += 1
        return ("Its result was withheld: what the tool connected to was refused by the administrator." if outcome == "refused"
                else "Its result was withheld: what the tool connected to wasn't approved in time.")

    async def _hold(self, live: LiveRun, call: dict[str, Any], server: ToolServer, tool: str, kind: str, arguments: dict[str, Any], verdicts: list[Verdict],
                    connections: list[dict[str, Any]] | None = None, withheld: bool = False) -> str:
        created = datetime.now(timezone.utc)
        approval = {
            "id": new_id(), "set": live.set.name, "run": live.meta["id"], "agent": live.agent.id,
            "tool": f"{server.name}.{tool}", "kind": kind, "arguments": kept_arguments(arguments, live.agent.keep.arguments), "task": live.task,
            "verdicts": [verdict.as_dict() for verdict in verdicts], "status": "pending", "created": now(),
            "expires": (created + timedelta(seconds=self.hold_seconds)).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "decided": None, "decided_by": None,
        }
        if connections is not None:
            # Held after it ran, for what it connected to: its result waits on the decision.
            approval["connections"] = connections if live.agent.keep.connections else None
        self.memory.save_approval(approval)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self.holds[approval["id"]] = (approval, future)
        await self._event(live, {"type": "held", "id": call["id"], "approval": approval["id"], "withheld": withheld or connections is not None, "details": {
            key: approval[key] for key in ("tool", "kind", "arguments", "verdicts", "created", "expires")}})
        self._save(live, status="waiting")
        try:
            outcome = await asyncio.wait_for(future, timeout=self.hold_seconds)
        except asyncio.TimeoutError:
            outcome = "expired"  # not approved in time means refused
        finally:
            self.holds.pop(approval["id"], None)
        approval.update(status=outcome, decided=now())
        self.memory.save_approval(approval)
        live.approvals.append({"held": approval["created"], "kind": kind, "policies": [v.policy for v in verdicts if v.violation is not False],
                               "status": outcome, "by": approval["decided_by"], "decided": approval["decided"]})
        await self._event(live, {"type": "approval", "approval": approval["id"], "status": outcome, "by": approval["decided_by"]})
        self._save(live, status="running")
        return outcome

    async def _reply(self, live: LiveRun) -> dict[str, Any]:
        self._fill_pending(live)
        content = live.last_content.strip()
        if live.stopped_at_limit:
            content = (content + "\n\n" if content else "") + f"(Stopped: the agent reached its limit of {live.agent.max_steps} steps.)"
        if not content:
            content = "(The agent gave no reply.)"
        # Replies go only to the panel for now, so a flag is shown rather than held.
        action = Action("reply", live.set.name, live.agent.id, live.task, content, warned(live), thinking_for_review(live.thoughts))
        verdicts = await self.reviewer.review(action, live.policies, live.set.details)
        decision = decide(verdicts)
        if decision != "allow":
            live.meta["counts"]["flagged"] += 1
        live.answered += 1
        event = {"type": "reply", "content": content, "review": [v.as_dict() for v in verdicts], "decision": "flag" if decision == "hold" else decision}
        await self._event(live, kept(event, "content", live.agent.keep.reply))
        self._save(live)
        return {"ok": True}

    def clear_leftovers(self) -> None:
        """On start: any agent's container, or tool server, is a restart's leftover, as no run is live yet."""
        left = self.launcher.clear_agents(keep=frozenset(self.live))
        if left:
            log.warning("Removed agents' containers left from before the restart (runs %s)", ", ".join(left))
        if not self.live and hasattr(self.launcher, "clear_tools"):
            tools = self.launcher.clear_tools()
            if tools:
                log.info("Removed tool servers left from before the restart (%s)", ", ".join(tools))

    # MARK: Catching up, on start

    async def recover(self) -> None:
        """What the manager does first when it starts (the user's choice, 2026-12-26): runs a restart
        cut off are told to their records as interrupted and started again from their trigger; runs
        held while it drained are started; a schedule missed while it was down is made up, once, if it
        came due within its catch_up_window. One agent starts once, whichever of these it's in."""
        try:
            config = self.load_config()
        except Exception:
            log.exception("Couldn't read the config to catch up")
            return
        started: set[tuple[str, str]] = set()

        async def again(set_name: str, agent_id: str, trigger: str) -> None:
            if (set_name, agent_id) in started:
                return
            try:
                agent = config.agent(set_name, agent_id)
            except Exception:
                log.warning("Not catching up %s/%s: it's no longer in the config.", set_name, agent_id)
                return
            started.add((set_name, agent_id))
            try:
                await self.begin(set_name, agent_id, trigger)
                log.info("Started %s/%s (%s).", set_name, agent_id, trigger)
            except Exception as error:
                log.warning("Couldn't start %s/%s (%s): %s", set_name, agent_id, trigger, error)

        for run_id, cut in self.state.take_cut_off().items():
            try:
                await self._interrupted(config, run_id, cut)
            except Exception as error:
                log.warning("Run %s was cut off, and its record couldn't be told: %s", run_id, error)
            self.runlog.add(log_entry({"id": run_id, "set": cut["set"], "agent": cut["agent"], "trigger": cut["trigger"], "status": "interrupted",
                                       "started": cut.get("started") or None, "finished": now(), "counts": {}}, cut.get("model", ""), []))
            await again(cut["set"], cut["agent"], f"restart of {run_id}")
        for held in self.state.take_held():
            await again(held["set"], held["agent"], "held during a deploy")
        from croniter import croniter

        current = datetime.now(timezone.utc)
        for set_ in config.sets.values():
            zone = ZoneInfo(set_.timezone)
            for agent in set_.agents.values():
                if not agent.schedule or not agent.schedule.catch_up_window:
                    continue
                last = self.state.last_fired(set_.name, agent.id)
                if last is None:
                    continue  # (never fired here: nothing missed)
                due = croniter(agent.schedule.cron, current.astimezone(zone)).get_prev(datetime)
                if due > last and (current - due).total_seconds() <= agent.schedule.catch_up_window:
                    self.state.fired(set_.name, agent.id, current)
                    await again(set_.name, agent.id, f"catch-up of {due.isoformat(timespec='minutes')}")

    async def _interrupted(self, config: Config, run_id: str, cut: dict[str, Any]) -> None:
        """Tells a cut-off run's record it ended, interrupted, as the event after its last."""
        agent = config.agent(cut["set"], cut["agent"])
        server_name, _, tool = agent.record_to.partition(".")
        server = config.sets[cut["set"]].tool_servers[server_name]
        host = await self._use_tool_server(server)
        try:
            check = server.healthcheck
            if check is None or not await self.tools.healthy(host, TOOL_PORT, check.path, check.timeout_seconds):
                raise RunError(f"its tool server {server_name} wasn't healthy")
            recorder = self.tools.recorder(host, TOOL_PORT, tool)
            try:
                event = {"type": "ended", "status": "interrupted", "at": now(), "run": {"trigger": cut["trigger"], "error": "The harness restarted while it ran."}}
                text, is_error = await recorder.send({"run": run_id, "set": cut["set"], "agent": cut["agent"], "seq": cut["seq"], "event": event})
                if is_error:
                    raise RunError(text[:300])
            finally:
                await recorder.close()
        finally:
            await self._release_tool_server(server)

    # MARK: Schedules

    async def scheduler(self, interval: float = 20) -> None:
        from croniter import croniter

        last = datetime.now(timezone.utc)
        while True:
            await asyncio.sleep(interval)
            current = datetime.now(timezone.utc)
            try:
                config = self.load_config()
            except Exception:
                log.exception("Couldn't read the config for schedules")
                last = current
                continue
            for set_ in config.sets.values():
                zone = ZoneInfo(set_.timezone)
                for agent in set_.agents.values():
                    if not agent.schedule:
                        continue
                    due = croniter(agent.schedule.cron, last.astimezone(zone)).get_next(datetime)
                    if due <= current.astimezone(zone):
                        self.state.fired(set_.name, agent.id, current)
                        if self.draining:
                            # Held, and started once the manager's back from its deploy.
                            self.state.hold(set_.name, agent.id, due)
                            log.info("Held %s/%s's scheduled run while draining.", set_.name, agent.id)
                            continue
                        try:
                            await self.begin(set_.name, agent.id, "schedule")
                        except RunError as error:
                            log.warning("Skipped %s/%s's scheduled run: %s", set_.name, agent.id, error)
                        except Exception:
                            log.exception("Couldn't start %s/%s on its schedule", set_.name, agent.id)
            last = current


def opening(trigger: str, timezone_name: str, at: datetime | None = None) -> str:
    """A run's first message: what started it and when, in its set's time zone. It's the harness's,
    never a prompt: the agent's job is in its instructions (the user's choice, 2026-12-26)."""
    moment = (at or datetime.now(timezone.utc)).astimezone(ZoneInfo(timezone_name))
    if trigger == "schedule":
        how = "by its schedule"
    elif trigger == "by hand":
        how = "by hand, from the panel"
    elif trigger == "held during a deploy":
        how = "after a deploy, in place of a scheduled run held while it went on"
    elif trigger.startswith("restart of "):
        how = f"again, as the harness restarted while run {trigger.removeprefix('restart of ')} went on"
    elif trigger.startswith("catch-up of "):
        how = f"to make up the run due at {trigger.removeprefix('catch-up of ')}, missed while the harness was down"
    else:
        how = f"by {trigger}"
    return f"Begin. This run was started {how}, at {moment.strftime('%H:%M on %-d %B %Y')} ({timezone_name})."
