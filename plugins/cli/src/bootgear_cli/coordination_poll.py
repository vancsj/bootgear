"""Keep participant poll evidence fresh while provider work runs outside the index lock."""

from __future__ import annotations

import threading
import time
from types import TracebackType
from typing import NamedTuple, Self
from uuid import uuid4

from bootgear_cli import clikit, coordination, participant_evidence


class WaitKey(NamedTuple):
    index_version: coordination.Record
    active_slate: str | None
    slate: coordination.Record | None
    participants: list


def wait_key(caller: coordination.Caller) -> WaitKey:
    """Sample before polling so a concurrent publication cannot hide a wakeup."""
    from bootgear_cli import coordination_discovery

    path = coordination._state_path(caller)
    version = coordination_discovery._fingerprint(path)
    index = coordination.coordination_store.read_index(path, path.parent.name)
    slate = None
    if active := index["active_slate"]:
        try:
            slate = coordination_discovery._fingerprint(path.parent / "slates" / f"{active}.jsonl")
        except FileNotFoundError:
            pass
    # A pulse changes timestamps even while both seats stay idle.
    participants = []
    now = time.time()
    for seat in index["seats"].values():
        status, evidence = participant_evidence._load_status(path.parent, seat["occupant"], seat["generation"], now)
        participants.append((status["liveness"], status["activeness"], status.get("native_check_at"),
                             status.get("diagnostic"), (evidence or {}).get("status_query"),
                             (evidence or {}).get("poll_state") == "yield"))
    return WaitKey(version, active, slate, participants)


def valid(store: coordination.Store, _deadline: float) -> tuple[bool, str]:
    return participant_evidence.poll_valid(store, store.seat)


class Pulse:
    def __init__(self, caller: coordination.Caller, wait: float, timeout: float):
        self.caller, self.wait, self.timeout = caller, wait, timeout
        self.token = uuid4().hex
        self.stop = threading.Event()
        self.failure: Exception | clikit.Refusal | None = None
        self.worker = threading.Thread(target=self._run, name="coordination-poll-heartbeat")
        self.store: coordination.Store | None = None
        self.report: coordination.Record | None = None
        self.empty: bool | None = None
        self.yielded = False

    def __enter__(self) -> Self:
        self.store = coordination.observe(self.caller)
        if self.store is None:
            coordination._raise_if_stopped(
                coordination._read(coordination._state_path(self.caller)), self.caller)
            clikit.refuse(coordination.NO_SEAT)
        self.report = participant_evidence.start_poll(self.store, self.token)
        self.worker.start()
        return self

    def repeated_status(self, result: coordination.Record) -> bool:
        """Remember only main's waiting reports, independently of hook reminders."""
        if not self.wait or self.store is None or self.store.seat != "main":
            return False
        if result.get("blocked") or result.get("status") not in {"unknown", "native-status-refresh"}:
            if result.get("blocked") or result.get("status") in {"idle", "done"}:
                self.report = None
            return False
        state = self.store.state
        current = {"slate": state["active_slate"],
                   "generations": {name: seat["generation"] for name, seat in state["seats"].items()},
                   "report": participant_evidence.reminder_state(result)}
        repeated = current == self.report
        self.report = current
        return repeated

    def check(self) -> None:
        if self.failure is not None:
            if isinstance(self.failure, coordination.Stopped):
                raise self.failure
            diagnostic = self.failure.message if isinstance(self.failure, clikit.Refusal) else str(self.failure)
            clikit.refuse(f"poll heartbeat failed: {diagnostic}")

    def _current_store(self) -> coordination.Store:
        assert self.store is not None
        store = self.store
        current = coordination.observe(self.caller)
        if (current is None or current.seat != store.seat
                or current.state["seats"][current.seat]["generation"]
                != store.state["seats"][store.seat]["generation"]):
            raise coordination.Stopped(store.seat)
        return current

    def confirm_idle(self, result: coordination.Record) -> coordination.Record:
        """A delivery can arrive between the last idle check and lease closure."""
        assert self.store is not None
        current = self._current_store()
        yielded = self.yielded or result.get("yielded")
        if not yielded and current.index == self.store.index:
            return result
        latest = coordination.poll(self.caller, None, self.timeout, recheck=self.store)
        if yielded and latest.get("status") == "idle":
            latest["yielded"] = True
        return latest

    def _run(self) -> None:
        due = time.monotonic() + 0.5
        while not self.stop.wait(max(0, due - time.monotonic())):
            try:
                participant_evidence.refresh_poll(self._current_store(), self.token)
            except (Exception, clikit.Refusal) as error:  # noqa: BLE001 -- Forward worker failures to the caller.
                self.failure = error
                self.stop.set()
                return
            due += 0.5

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self.stop.set()
        self.worker.join()
        cleanup: Exception | clikit.Refusal | None = None
        try:
            completed = self.empty if error is None and self.failure is None else None
            self.yielded = participant_evidence.end_poll(self.store, self.token, self.report, empty=completed)
        except (clikit.Refusal, OSError, ValueError) as failure:
            cleanup = failure
        failures = [item.message if isinstance(item, clikit.Refusal) else str(item)
                    for item in (self.failure, cleanup) if item is not None]
        if isinstance(self.failure, coordination.Stopped):
            raise self.failure
        if failures:
            if error is not None:
                failures.insert(0, str(error))
            clikit.refuse("poll heartbeat failed: " + "; ".join(failures))
