"""A run's record handed over on one connection, each event tried again (same seq) before giving up."""

import asyncio
from contextlib import asynccontextmanager

import pytest

from harness.tools import Recorder, ToolError


class Store:
    """A record tool: `fail` says how each connection or call goes, in turn."""

    def __init__(self, plan=()):
        self.plan = list(plan)  # "drop" a connection mid-call, "refuse" an event, "down" a connect
        self.kept = []  # (run, seq) as kept, a repeat kept once
        self.seen = []  # every seq sent, repeats too

    @asynccontextmanager
    async def connect(self):
        if self.plan and self.plan[0] == "down":
            self.plan.pop(0)
            raise ConnectionError("can't reach it")

        async def call(name, arguments):
            self.seen.append(arguments["seq"])
            step = self.plan.pop(0) if self.plan else "ok"
            if step == "drop":
                raise ConnectionError("the connection dropped")
            if step == "refuse":
                return "The store is down.", True
            if (arguments["run"], arguments["seq"]) not in self.kept:
                self.kept.append((arguments["run"], arguments["seq"]))
            return "Kept.", False

        yield call


def event(seq):
    return {"run": "r-1", "set": "s", "agent": "a", "seq": seq, "event": {"type": "x"}}


async def test_a_runs_events_go_on_one_connection():
    store = Store()
    recorder = Recorder(store.connect, "record", waits=(0,))
    for seq in range(5):
        assert await recorder.send(event(seq)) == ("Kept.", False)
    await recorder.close()
    assert recorder.connections == 1 and store.kept == [("r-1", n) for n in range(5)]


async def test_a_dropped_connection_is_opened_again_and_the_event_sent_with_its_seq():
    store = Store(["ok", "drop", "down"])
    recorder = Recorder(store.connect, "record", waits=(0,))
    await recorder.send(event(0))
    assert await recorder.send(event(1)) == ("Kept.", False)
    await recorder.close()
    assert store.seen == [0, 1, 1] and store.kept == [("r-1", 0), ("r-1", 1)]
    assert recorder.connections == 2  # the first, then one after the drop (the second try couldn't connect)


async def test_a_refusal_is_tried_again_then_reported():
    store = Store(["refuse", "ok"])
    recorder = Recorder(store.connect, "record", waits=(0,))
    assert await recorder.send(event(0)) == ("Kept.", False)
    store.plan = ["refuse"] * 3
    assert await recorder.send(event(1)) == ("The store is down.", True)
    await recorder.close()
    assert store.seen == [0, 0, 1, 1, 1]


async def test_it_gives_up_after_its_tries():
    store = Store(["down", "down", "down"])
    recorder = Recorder(store.connect, "record", waits=(0,))
    with pytest.raises(ToolError, match="can't reach it"):
        await recorder.send(event(0))
    # And it can still try the next event afresh.
    assert await recorder.send(event(1)) == ("Kept.", False)
    await recorder.close()


async def test_a_call_that_hangs_counts_as_a_failed_try():
    calls = []

    @asynccontextmanager
    async def connect():
        async def call(name, arguments):
            calls.append(arguments["seq"])
            if len(calls) == 1:
                await asyncio.sleep(10)
            return "Kept.", False
        yield call

    recorder = Recorder(connect, "record", waits=(0,), timeout=0.05)
    assert await recorder.send(event(0)) == ("Kept.", False)
    await recorder.close()
    assert calls == [0, 0]
