"""Read-only planner discovery and stable dependencies (test-standard R001, R004, R006)."""
from __future__ import annotations

import json
import os
import subprocess
import time
from types import SimpleNamespace

import pytest
from converge import assignments, ledger, plan

from conftest import BATCH_1, DISABLED, GEAR, MAIN, REPO_ROOT, Converge


def _request(cv: Converge) -> dict:
    store = cv.root / "store"
    store.mkdir(exist_ok=True)
    if cv.dir != store / "slates":
        cv.dir.rename(store / "slates")
        cv.dir = store / "slates"
    slate = ledger.read(cv.path(), "s1")
    roster = {MAIN: "main", **assignments.workers(slate), "cutter": "cutter"}
    return {"store": str(store), "slate": {"id": "s1", "workflow": [], "roster": roster},
            "seat": MAIN, "role": "main", "discover": True, "deadline": time.monotonic() + 10,
            "seats": {seat: {"role": role, "mechanism": "native", "occupant": None}
                      for seat, role in roster.items()}}


def _call(request: dict, host: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(GEAR), "--root", str(REPO_ROOT), "--host", host, "converge", "plan"],
                          env=dict(os.environ, BOOTGEAR_HOST=host), input=json.dumps(request),
                          text=True, capture_output=True, timeout=15, check=False)


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_public_discovery_lists_unassigned_numbered_owners_without_writes(cv: Converge, host):
    cv.init("s1", "correctness", config={"parallelism": {"finder": 2}})
    request = _request(cv)
    before = cv.path().read_bytes()
    result = _call(request, host)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert set(data) == {"state", "ready", "dependencies"}
    assert data["state"] == "working"
    ready = {row["seat"]: row["subjects"] for row in data["ready"]}
    assert set(ready) == {"finder", "finder-2"}
    assert any("changed-contract" in subject for subject in ready["finder"])
    assert any("failure-path" in subject for subject in ready["finder-2"])
    stat = cv.path().stat()
    assert data["dependencies"] == [{"path": "slates/s1.jsonl", "fingerprint": {
        field: getattr(stat, "st_" + field) for field in ("dev", "ino", "size", "mtime_ns", "ctime_ns")}}]
    assert cv.path().read_bytes() == before


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_public_discovery_tracks_claim_reply_and_waiting_owners(cv: Converge, host):
    cv.init("s1", "correctness", config={"parallelism": {"finder": 2, "r1": 2},
            "steps": {"cut": "none", "gap_hunt": False, "escalate": False}, "angles": {"disable": DISABLED}})
    for actor, angle in (("finder", "changed-contract"), ("finder-2", "failure-path")):
        claim = cv.file(agent=actor, angle=angle)
        cv.ok("find-run", "s1", "--as", actor, "--lens", "correctness", "--angle", angle,
              "--tell", "changed caller", "--searches", "rg caller", "--positive-control", "caller found",
              "--result", claim)

    def ready():
        result = _call(_request(cv), host)
        assert result.returncode == 0, result.stderr
        return {row["seat"]: row["subjects"] for row in json.loads(result.stdout)["ready"]}

    assert set(ready()) == {"r1", "r1-2"}
    cv.check_cli("F002", BATCH_1[0], agent="r1-2", outcome="refuted")
    for angle in BATCH_1[1:]:
        cv.check_cli("F002", angle, agent="r1-2")
    owners = ready()
    assert set(owners) == {"finder-2", "r1"}
    assert any("reply" in subject and "F002" in subject for subject in owners["finder-2"])
    cv.ok("reply", "s1", "--as", "finder-2", "--claim", "F002", "--batch", "1", "--stance", "rebut",
          "--evidence", "caller rejects the reported value")
    assert set(ready()) == {"r1", "r1-2"}


def test_discovery_retries_a_changed_read(cv: Converge, monkeypatch):
    cv.init("s1", "correctness")
    request = _request(cv)
    read = ledger.read
    calls = []

    def changed(*args, **kwargs):
        current = read(*args, **kwargs)
        calls.append(current)
        if len(calls) == 1:
            cv.file()
        return current

    monkeypatch.setattr(ledger, "read", changed)
    result = plan.plan(request)
    assert len(calls) == 2
    assert result is not None
    assert result["dependencies"][0]["fingerprint"]["size"] == cv.path().stat().st_size


def test_discovery_changed_read_stops_at_shared_deadline(cv: Converge, monkeypatch):
    cv.init("s1", "correctness")
    request = _request(cv)
    read = ledger.read
    ticks = iter([request["deadline"] - 1, request["deadline"] + 1])

    def changed(*args, **kwargs):
        current = read(*args, **kwargs)
        cv.file()
        return current

    monkeypatch.setattr(ledger, "read", changed)
    monkeypatch.setattr(plan, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    with pytest.raises(ledger.LedgerError, match="discovery deadline"):
        plan.plan(request)


def test_role_work_uses_occupant_host_and_preserves_offer_shape(cv: Converge, monkeypatch):
    cv.init("s1", "correctness")
    request = _request(cv)
    request.update(discover=False, seat="finder", role="finder")
    request["seats"]["finder"]["occupant"] = {"host": "codex"}
    package = plan.work.package
    hosts = []

    def observed(slate, actor, role_host, **kwargs):
        hosts.append(role_host)
        return package(slate, actor, role_host, **kwargs)

    monkeypatch.setattr(plan.work, "package", observed)
    result = plan.plan(request)
    assert hosts == ["codex"]
    assert result is not None
    assert set(result) == {"batch", "receiver", "message", "work"}
    assert result["message"]
    assert result["work"]["actions"]


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_public_ordinary_plan_keeps_launch_and_completion_shapes(cv: Converge, host):
    cv.init("s1", "correctness", config={"steps": {"cut": "none", "gap_hunt": True}})
    cv.cover(lenses=("correctness",))
    request = _request(cv)
    request.update(discover=False, pending_advisors=["r2"])
    request["slate"]["advisors"] = ["r2"]
    before = cv.path().read_bytes()
    launch = _call(request, host)
    assert launch.returncode == 0, launch.stderr
    assert json.loads(launch.stdout) == {"launch": "r2"}
    request.update(seat="r2", role="r2")
    offer = _call(request, host)
    assert offer.returncode == 0, offer.stderr
    data = json.loads(offer.stdout)
    assert set(data) == {"batch", "receiver", "message", "work"}
    assert "gap-hunt-done" in data["message"]
    assert "even with zero claims" in data["message"]
    assert "last: true" in data["message"]
    request["complete"] = {"work": data["work"]}
    completed = _call(request, host)
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert set(result) == {"workflow"}
    assert result["workflow"][0]["event"] == "gap-hunt-done"
    assert cv.path().read_bytes() == before


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_public_fresh_eye_plan_explains_scope_cap_and_closure(cv: Converge, host):
    cv.ready(angles_per_claim=7)
    cv.batch_1()
    request = _request(cv)
    request.update(discover=False, seat="r2", role="r2")
    result = _call(request, host)
    assert result.returncode == 0, result.stderr
    message = json.loads(result.stdout)["message"]
    assert "attacks" in message and "angles" in message and "used" in message
    assert "7 checks" in message
    assert "last: true" in message
    assert "does not close a gap hunt" in message
    assert "no-refutation check row" in message
    assert "including attack and no-refutation rows" in message


@pytest.mark.parametrize("host", ["claude", "codex"])
def test_early_finder_completion_is_a_domain_refusal_that_names_the_owed_actions(cv: Converge, host):
    cv.init("s1", "correctness", config={"steps": {"cut": "none", "gap_hunt": False}})
    request = _request(cv)
    request.update(discover=False, seat="finder", role="finder")
    offer = plan.plan(request)
    assert offer is not None
    request["complete"] = {"work": offer["work"]}
    before = cv.path().read_bytes()
    result = _call(request, host)
    assert result.returncode == 3, result.stderr
    lines = result.stderr.splitlines()
    assert lines[0] == "finish the assignment's evidence before completing it"
    assert "find-run or angle-na lens correctness angle changed-contract" in lines
    assert "find-run or angle-na lens correctness angle failure-path" in lines
    assert not any(line.startswith(("file", "claim")) for line in lines)
    assert cv.path().read_bytes() == before


def test_discovery_deadline_stays_a_plain_failure_with_exit_1(cv: Converge):
    cv.init("s1", "correctness")
    request = _request(cv)
    request["deadline"] = time.monotonic() - 1
    result = _call(request, "claude")
    assert result.returncode == 1
    assert "discovery deadline" in result.stderr
