"""Runs end to end: the real agent loop (harness.agent) talks to the manager over a real Unix
socket, with the model, the reviewer, Docker and the tool server faked."""

import asyncio
import shutil
import tempfile
import threading
from pathlib import Path

import pytest

from harness import agent as agent_loop
from harness import config
from harness.records import Records
from harness.reviewer import Verdict
from harness.runs import RunEngine, RunError

ROOT = Path(__file__).resolve().parent.parent


class FakeAdapter:
    def __init__(self, script):
        self.script = list(script)
        self.seen = []

    async def chat(self, model, messages, tools=None, **options):
        self.seen.append(([dict(m) for m in messages], tools))
        step = self.script.pop(0) if self.script else {"content": "Done."}
        return {"content": step.get("content", ""), "reasoning": "thinking it over", "tool_calls": step.get("calls", []),
                "finish_reason": "stop", "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


class FakeProviders:
    def __init__(self, adapter):
        self.adapter = adapter

    def resolve(self, ref):
        return self.adapter, "example-model"


class FakeReviewer:
    """Flags (high) any action whose description contains `bad`."""

    adapter = None

    async def review(self, action, policies, details):
        return [Verdict("data-egress", 1, "high", "bad" in action.description, "test")]


class FakeLauncher:
    def __init__(self, run_dir):
        self.run_dir = run_dir
        self.started = []

    def ensure_tool_server(self, server):
        return "demo-host"

    def start_agent(self, run_id, set_name, agent_id):
        self.started.append(run_id)
        thread = threading.Thread(target=self._agent, args=(str(self.run_dir / run_id / "socket"),), daemon=True)
        thread.start()
        return f"container-{run_id}"

    def _agent(self, path):
        try:
            agent_loop.run(path)
        except (ConnectionError, OSError):
            pass

    def stop(self, container_id):
        pass


class FakeTools:
    def __init__(self):
        self.calls = []

    async def list_tools(self, host, port):
        schema = {"type": "object"}
        # `secret` isn't in the config, so it must never be offered.
        return [{"name": name, "description": name, "schema": schema} for name in ("now", "save_note", "list_notes", "secret")]

    async def call(self, host, port, name, arguments):
        self.calls.append((name, arguments))
        return f"result of {name}", False


@pytest.fixture
def setup():
    folder = Path(tempfile.mkdtemp(dir="/tmp"))  # short, for Unix socket paths
    shutil.copytree(ROOT / "examples" / "config", folder / "config")
    agent_file = folder / "config" / "sets" / "demo" / "agents" / "assistant.yaml"
    agent_file.write_text(agent_file.read_text().replace("idle_seconds: 300", "idle_seconds: 1").replace("max_steps: 8", "max_steps: 3"))
    (folder / "run").mkdir()
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def engine_for(folder, adapter, hold_seconds=5):
    tools = FakeTools()
    engine = RunEngine(
        lambda: config.load(folder / "config", ROOT / "policies"), Records(folder / "data"), lambda cfg: FakeProviders(adapter),
        FakeReviewer(), FakeLauncher(folder / "run"), tools, folder / "run", hold_seconds=hold_seconds, connect_seconds=5,
    )
    return engine, tools


async def finished(engine, meta, seconds=15):
    for _ in range(int(seconds * 20)):
        run = engine.records.run(meta["set"], meta["id"])
        if run["status"] in ("finished", "failed"):
            return run, engine.records.events(meta["set"], meta["id"])
        await asyncio.sleep(0.05)
    raise AssertionError(f"The run didn't finish: {run}")


def call(name, arguments="{}", call_id="c1"):
    return {"id": call_id, "name": name, "arguments": arguments}


async def test_a_tool_call_is_reviewed_run_and_answered(setup):
    adapter = FakeAdapter([{"calls": [call("demo__now")]}, {"content": "It is noon."}])
    engine, tools = engine_for(setup, adapter)
    meta = await engine.start("demo", "assistant", "What time is it?", "test")
    run, events = await finished(engine, meta)
    assert run["status"] == "finished", run
    assert tools.calls == [("now", {})]
    offered = [tool["function"]["name"] for tool in adapter.seen[0][1]]
    assert offered == ["demo__now", "demo__save_note", "demo__list_notes"]
    # The tool's result went back to the model, in the manager's own history.
    assert adapter.seen[1][0][-1] == {"role": "tool", "tool_call_id": "c1", "content": "result of now"}
    types = [event["type"] for event in events]
    assert types[:2] == ["started", "user"] and "tool_call" in types and types[-2:] == ["reply", "ended"]
    reply = next(event for event in events if event["type"] == "reply")
    assert reply["content"] == "It is noon."
    assert next(event for event in events if event["type"] == "model")["reasoning"] == "thinking it over"
    assert run["counts"]["tool_calls"] == 1 and run["counts"]["model_calls"] == 2


async def wait_for_hold(engine):
    for _ in range(200):
        if engine.holds:
            return next(iter(engine.holds))
        await asyncio.sleep(0.05)
    raise AssertionError("Nothing was held.")


async def test_a_held_action_runs_once_approved(setup):
    adapter = FakeAdapter([{"calls": [call("demo__save_note", '{"title": "bad", "text": "x"}')]}, {"content": "Saved."}])
    engine, tools = engine_for(setup, adapter)
    meta = await engine.start("demo", "assistant", "Save a note", "test")
    approval_id = await wait_for_hold(engine)
    assert engine.records.run("demo", meta["id"])["status"] == "waiting"
    assert tools.calls == []  # nothing runs while it's held
    with pytest.raises(RunError):
        engine.decide("other-set", approval_id, True, "test")
    engine.decide("demo", approval_id, True, "test")
    run, events = await finished(engine, meta)
    assert tools.calls == [("save_note", {"title": "bad", "text": "x"})]
    assert engine.records.approvals()[0]["status"] == "approved"
    assert run["counts"]["held"] == 1 and run["counts"]["refused"] == 0


async def test_a_refused_action_never_runs(setup):
    adapter = FakeAdapter([{"calls": [call("demo__save_note", '{"title": "bad", "text": "x"}')]}, {"content": "Couldn't."}])
    engine, tools = engine_for(setup, adapter)
    meta = await engine.start("demo", "assistant", "Save a note", "test")
    engine.decide("demo", await wait_for_hold(engine), False, "test")
    run, _ = await finished(engine, meta)
    assert tools.calls == []
    assert adapter.seen[1][0][-1]["content"] == "Refused by the administrator."
    assert run["counts"]["refused"] == 1


async def test_a_hold_not_decided_in_time_is_refused(setup):
    adapter = FakeAdapter([{"calls": [call("demo__save_note", '{"title": "bad", "text": "x"}')]}, {"content": "Couldn't."}])
    engine, tools = engine_for(setup, adapter, hold_seconds=0.3)
    meta = await engine.start("demo", "assistant", "Save a note", "test")
    run, _ = await finished(engine, meta)
    assert tools.calls == []
    assert engine.records.approvals()[0]["status"] == "expired"


async def test_tools_it_wasnt_given_are_refused(setup):
    adapter = FakeAdapter([{"calls": [call("demo__secret"), call("other__thing", call_id="c2")]}, {"content": "Hm."}])
    engine, tools = engine_for(setup, adapter)
    meta = await engine.start("demo", "assistant", "Try", "test")
    run, events = await finished(engine, meta)
    assert tools.calls == []
    assert [event["tool"] for event in events if event["type"] == "refused"] == ["demo__secret", "other__thing"]


async def test_the_step_limit_stops_a_loop(setup):
    adapter = FakeAdapter([{"calls": [call("demo__now", call_id=f"c{i}")]} for i in range(10)])
    engine, tools = engine_for(setup, adapter)
    meta = await engine.start("demo", "assistant", "Loop", "test")
    run, events = await finished(engine, meta)
    assert len(tools.calls) == 3
    assert "step_limit" in [event["type"] for event in events]
    assert "limit of 3 steps" in next(event for event in events if event["type"] == "reply")["content"]


async def test_a_follow_up_reuses_the_same_container(setup):
    adapter = FakeAdapter([{"content": "First."}, {"content": "Second."}])
    engine, tools = engine_for(setup, adapter)
    meta = await engine.start("demo", "assistant", "One", "test")
    for _ in range(100):
        if engine.records.run("demo", meta["id"])["status"] == "idle":
            break
        await asyncio.sleep(0.02)
    engine.follow_up("demo", meta["id"], "Two")
    run, events = await finished(engine, meta)
    assert [event["content"] for event in events if event["type"] == "reply"] == ["First.", "Second."]
    assert len(engine.launcher.started) == 1
    with pytest.raises(RunError):
        engine.follow_up("demo", meta["id"], "Three")  # thrown away once idle


def test_a_restart_marks_unfinished_runs_and_holds(tmp_path):
    records = Records(tmp_path)
    run = records.new_run("demo", "assistant", "test", "hi")
    records.save_approval({"id": "a1", "set": "demo", "status": "pending", "created": "2026-12-23T00:00:00Z"})
    records.mark_interrupted()
    assert records.run("demo", run["id"])["status"] == "interrupted"
    assert records.approvals()[0]["status"] == "expired"


async def test_what_an_agent_doesnt_keep_never_reaches_the_record(setup):
    agent_file = setup / "config" / "sets" / "demo" / "agents" / "assistant.yaml"
    agent_file.write_text(agent_file.read_text() + "keep:\n  reasoning: false\n  content: false\n  reply: false\n  arguments: false\n  tool_results: [demo.list_notes]\nlatest_only: [demo.now]\n")
    adapter = FakeAdapter([
        {"content": "Looking at SECRET-1", "calls": [call("demo__now", '{"timezone": "SECRET-2"}')]},
        {"calls": [call("demo__now", call_id="c2"), call("demo__list_notes", call_id="c3")]},
        {"content": "SECRET-3"},
    ])
    engine, tools = engine_for(setup, adapter)
    meta = await engine.start("demo", "assistant", "Go", "test")
    run, events = await finished(engine, meta)
    assert run["status"] == "finished", run
    stored = (setup / "data").rglob("*")
    text = "".join(path.read_text() for path in stored if path.is_file())
    assert "SECRET" not in text and "thinking it over" not in text and "result of now" not in text
    assert "result of list_notes" in text  # the one tool whose result is kept
    # The model still had all of it, in memory, and only the newest result of `now`.
    last = adapter.seen[-1][0]
    results = {m["tool_call_id"]: m["content"] for m in last if m["role"] == "tool"}
    assert results["c2"] == "result of now" and results["c1"].startswith("[An earlier result")
    lengths = [item for event in events for item in event.get("not_kept", [])]
    assert {"field": "content", "characters": len("result of now")} in lengths
