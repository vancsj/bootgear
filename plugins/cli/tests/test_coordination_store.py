"""Test the index, immutable records, and multi-record publication."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bootgear_cli import clikit, coordination, coordination_store


@pytest.fixture(params=["claude", "codex"])
def store(request, tmp_path):
    caller = coordination.Caller(tmp_path, "root", request.param, None)
    coordination.initialize(caller, coordination.DEFAULT_TIMEOUT)
    with coordination.transaction(caller) as current:
        coordination.reserve(current, "advisor", "advisor")
        assignment = coordination._assign_from_plan(
            current, "main", "advisor", "Review the draft", request_key="review-draft")
    return tmp_path, caller, assignment


def test_work_bodies_live_in_immutable_record_versions(store):
    root, caller, assignment = store
    index_path = root / "root" / "store.json"
    index = coordination_store.read_index(index_path, "root")
    assignment_ref = index["records"]["assignments"][assignment["assignment_id"]]
    first_record = index_path.parent / assignment_ref["path"]
    first_bytes = first_record.read_bytes()
    first_body = json.loads(first_bytes)
    assert assignment_ref["status"] == "open"
    assert first_body["message"] == "Review the draft"
    assert index["records"]["deliveries"][0]["record"] == assignment_ref
    assert "assignments" not in index and "deliveries" not in index and "slates" not in index

    coordination.complete(caller, assignment["assignment_id"], "Reviewed")

    updated = coordination_store.read_index(index_path, "root")
    updated_ref = updated["records"]["assignments"][assignment["assignment_id"]]
    assert updated_ref["revision"] == 2
    assert updated_ref["status"] == "complete"
    assert first_record.read_bytes() == first_bytes
    assert json.loads((index_path.parent / updated_ref["path"]).read_text())["status"] == "complete"
    assert updated["records"]["deliveries"][0]["record"] == assignment_ref
    assert updated["records"]["deliveries"][0]["ack"] is True
    assert [item["kind"] for item in updated["records"]["deliveries"]] == ["assignment", "result"]


def test_acknowledged_open_work_survives_an_older_index(store):
    # R006: an acknowledged assignment can still need a reply.
    root, caller, assignment = store
    path = root / "root" / "store.json"
    index = coordination_store.read_index(path)
    key = assignment["assignment_id"]
    index["records"]["assignments"][key].pop("status", None)
    delivery = index["records"]["deliveries"][0]
    delivery["record"].pop("status", None)
    delivery["ack"] = True
    coordination_store.write_json(path, index)
    assert coordination.poll(caller, None)["assignment_id"] == key
    coordination.complete(caller, key, "Done")
    assert coordination_store.read_index(path)["records"]["assignments"][key]["status"] == "complete"


def test_record_write_failure_keeps_the_old_index_and_hides_partial_records(store, monkeypatch):
    root, caller, assignment = store
    index_path = root / "root" / "store.json"
    before = index_path.read_bytes()
    write = coordination_store.write_json

    def fail_result(path: Path, value):
        if path.parent.parent.name == "deliveries" and path.parent.name == "m2":
            raise OSError("result record write failed")
        write(path, value)

    monkeypatch.setattr(coordination_store, "write_json", fail_result)
    with pytest.raises(OSError, match="result record write failed"):
        coordination.complete(caller, assignment["assignment_id"], "Reviewed")

    assert index_path.read_bytes() == before
    old = coordination_store.read_index(index_path, "root")
    reference = old["records"]["assignments"][assignment["assignment_id"]]
    current = json.loads(index_path.parent.joinpath(reference["path"]).read_text())
    assert current["status"] == "open"
    assert not old["records"]["deliveries"][0]["ack"]
    assert (index_path.parent / "records" / "assignments" / "a1" / "2.json").is_file()


def test_unsupported_schema_is_refused_before_any_write(store):
    root, caller, _assignment = store
    index_path = root / "root" / "store.json"
    index = coordination_store.read_index(index_path, "root")
    index["schema_version"] = 99
    coordination_store.write_json(index_path, index)
    before = index_path.read_bytes()
    records_before = {path: path.read_bytes() for path in (root / "root" / "records").rglob("*.json")}

    with pytest.raises(clikit.Refusal) as error, coordination.transaction(caller) as current:
        coordination.send(current, "advisor", "Context")

    assert "unsupported coordination store schema version" in error.value.message
    assert index_path.read_bytes() == before
    assert {path: path.read_bytes() for path in records_before} == records_before


def test_planner_completion_publishes_assignment_result_and_slate_once(store, monkeypatch):
    root, caller, assignment = store
    index_path = root / "root" / "store.json"
    with coordination.transaction(caller) as current:
        coordination.activate(current, "review", "converge", "plan")
        current.state["assignments"][assignment["assignment_id"]]["slate"] = "review"

    event = {"event": "gap-hunt-done", "as": "r2", "seq": 1, "ts": "now"}
    monkeypatch.setattr(coordination, "_planner", lambda _request, _timeout: {"workflow": [event]})
    write = coordination._write
    index_writes = []

    def track_index_write(path: Path, value):
        if path == index_path:
            index_writes.append(value)
        write(path, value)

    monkeypatch.setattr(coordination, "_write", track_index_write)
    coordination.complete(caller, assignment["assignment_id"], "Reviewed")

    assert len(index_writes) == 1
    index = coordination_store.read_index(index_path, "root")
    state = coordination_store.load_state(index_path.parent, index)
    assert state["assignments"][assignment["assignment_id"]]["status"] == "complete"
    assert state["slates"]["review"]["workflow"] == [event]
    assert state["deliveries"][-1]["body"]["kind"] == "result"


def test_planner_completion_hides_partial_records_when_slate_write_fails(store, monkeypatch):
    root, caller, assignment = store
    index_path = root / "root" / "store.json"
    with coordination.transaction(caller) as current:
        coordination.activate(current, "review", "converge", "plan")
        current.state["assignments"][assignment["assignment_id"]]["slate"] = "review"
    before = index_path.read_bytes()
    monkeypatch.setattr(coordination, "_planner", lambda _request, _timeout: {
        "workflow": [{"event": "gap-hunt-done", "as": "r2", "seq": 1, "ts": "now"}]})
    write = coordination_store.write_json

    def fail_slate(path: Path, value):
        if path.parent.parent.name == "slates" and path.parent.name == "review" and path.name == "2.json":
            raise OSError("slate record write failed")
        write(path, value)

    monkeypatch.setattr(coordination_store, "write_json", fail_slate)
    with pytest.raises(OSError, match="slate record write failed"):
        coordination.complete(caller, assignment["assignment_id"], "Reviewed")

    assert index_path.read_bytes() == before
    index = coordination_store.read_index(index_path, "root")
    state = coordination_store.load_state(index_path.parent, index)
    assert state["assignments"][assignment["assignment_id"]]["status"] == "open"
    assert state["slates"]["review"]["workflow"] == []
    assert [row["body"]["kind"] for row in state["deliveries"]] == ["assignment"]
    assert (index_path.parent / "records" / "assignments" / "a1" / "3.json").is_file()
