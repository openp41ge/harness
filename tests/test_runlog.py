import json
from datetime import datetime, timedelta, timezone

import pytest

from harness.runlog import RunLog, entry


def meta(run_id, started, **more):
    return {"id": run_id, "set": "demo", "agent": "triage", "trigger": "by hand", "status": "finished", "started": started,
            "finished": started, "counts": {"tool_calls": 3, "flagged": 1}, "first_message": "secret words", "error": "it quoted data", **more}


def stamp(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")


def test_a_runs_line_holds_who_what_and_when_and_nothing_it_said(tmp_path):
    log = RunLog(tmp_path, 30)
    approval = {"held": stamp(0), "kind": "write", "policies": ["openp41ge/data-egress"], "status": "refused", "by": "panel", "decided": stamp(0), "rationale": "x"}
    log.add(entry(meta("r1", stamp(0)), "some-model", [approval]))
    line = json.loads((tmp_path / "runs.jsonl").read_text())
    assert set(line) == {"id", "set", "agent", "trigger", "status", "started", "finished", "model", "counts", "approvals"}
    assert line["counts"]["flagged"] == 1 and line["counts"]["refused"] == 0 and line["model"] == "some-model"
    assert line["approvals"] == [{k: approval[k] for k in ("held", "kind", "policies", "status", "by", "decided")}]
    text = (tmp_path / "runs.jsonl").read_text()
    assert "secret words" not in text and "it quoted data" not in text and "rationale" not in text
    assert oct((tmp_path / "runs.jsonl").stat().st_mode & 0o777) == "0o600"


def test_runs_past_the_limit_go_and_the_rest_are_read_again(tmp_path):
    log = RunLog(tmp_path, 30)
    log.add(entry(meta("old", stamp(31)), "m", []))
    log.add(entry(meta("new", stamp(1)), "m", []))
    assert [run["id"] for run in log.runs()] == ["new"]
    again = RunLog(tmp_path, 30)
    assert [run["id"] for run in again.runs()] == ["new"]
    assert again.run("demo", "new") and again.run("other", "new") is None
    assert len((tmp_path / "runs.jsonl").read_text().splitlines()) == 1


def test_fewer_days_set_later_lets_older_runs_go(tmp_path):
    log = RunLog(tmp_path, 30)
    log.add(entry(meta("a", stamp(10)), "m", []))
    log.add(entry(meta("b", stamp(2)), "m", []))
    assert [run["id"] for run in RunLog(tmp_path, 7).runs()] == ["b"]


def test_no_days_keeps_nothing(tmp_path):
    log = RunLog(tmp_path, 0)
    log.add(entry(meta("a", stamp(0)), "m", []))
    assert log.runs() == [] and not (tmp_path / "runs.jsonl").exists()
    with pytest.raises(ValueError):
        RunLog(tmp_path, -1)


def test_a_broken_line_is_skipped(tmp_path):
    (tmp_path / "runs.jsonl").write_text('{"id": "a", "set": "demo", "started": "' + stamp(0) + '"}\n{"id": "b", "se\n')
    assert [run["id"] for run in RunLog(tmp_path, 30).runs()] == ["a"]
