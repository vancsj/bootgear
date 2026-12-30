"""JSONL slate ledger: locked replay-validate-append, and replay on every read.

One file per slate, `<dir>/<slate-id>.jsonl`, one event per line. Every write
takes an exclusive `flock`, replays and validates the whole file, validates the
new event against the replayed state, appends one line and fsyncs. Every read
replays and validates the whole file; a malformed line refuses every command.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bootgear_cli import coordination
from bootgear_cli.clikit import current_program

from . import (
    assignments,
    model,
    protocol,
    protocol_event_checks,
    protocol_replay,
    review_evidence,
    seats,
)
from .model import Claim, Slate

DEFAULT_DIR = Path("~/.bootgear/converge")


def _program() -> str:
    return current_program("converge", "converge")

REQUIRED: dict[str, tuple[str, ...]] = {
    "init": ("mode", "lenses", "angles", "config", "refuters", "seat_model"),
    "file": ("id", "loc", "claim", "trigger", "evidence", "tier", "origin"),
    "escalate": ("claim",),
    "find-run": ("lens", "angle", "tell", "searches", "positive_control", "result"),
    "review-check": (),
    "angle-na": ("phase", "angle", "reason"),
    "gap-hunt-done": (),
    "no-refutation": ("claim", "batch", "checks"),
    "attack": ("claim", "batch", "angle", "tell", "evidence", "searches",
               "positive_control"),
    "reply": ("claim", "batch", "stance"),
    "verdict": ("claim", "batch", "verdict"),
    "cut": ("claim", "when", "round", "impact", "size", "reach", "evidence"),
    "rebut": ("claim", "when", "evidence", "evidence_sha256"),
    "accept": ("claim", "when", "round"),
    "cutoff": ("results",),
    "fix-check": ("claim", "outcome", "evidence"),
}
OPTIONAL: dict[str, tuple[str, ...]] = {
    "init": ("snapshot", "pass", "since", "seats", "advisor", "project_root", "task_config",
             "native_host", "coordinated", "correction", "review_base", "review_scope", "request", "request_source", "requirement_basis", "review_context"),
    "file": ("lens", "angle", "depends", "rule", "requirement"),
    "escalate": ("wider", "evidence"),
    "find-run": (),
    "review-check": ("requirements", "repairs"),
    "angle-na": ("lens", "claim"),
    "gap-hunt-done": (),
    "no-refutation": ("last",),
    "attack": ("last",),
    "reply": ("evidence", "evidence_sha256", "text"),
    "verdict": ("evidence",),
    "cut": ("rate", "difficulty", "patch", "callers", "migration", "choice", "exact", "exact_basis"),
    "rebut": (),
    "accept": (),
    "cutoff": (),
    "fix-check": ("review_slate",),
}
ENVELOPE = ("seq", "ts", "event", "as", "action_id", "action_hash")


class LedgerError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


class OlderSlate(LedgerError):
    """A slate from an earlier replay contract."""

    def __init__(self, slate_id: str, init: dict[str, Any]):
        self.init = init
        super().__init__([(f"slate {slate_id!r} was opened by an older converge version. "
                           f"Its replay contract is incompatible. If it is the active coordinated slate, "
                           f"run `{_program()} abort --reason \"<why>\"`. Then init a fresh slate with "
                           f"`{_program()} init`")])


class NewerSlate(LedgerError):
    """A slate that needs a later replay contract."""

    def __init__(self, slate_id: str, version: int):
        super().__init__([(f"slate {slate_id!r} needs replay contract {version}. This version reads {model.SEAT_MODEL}. "
                           "Upgrade Converge to a matching version. Preserve this slate.")])


def slate_path(directory: Path, slate_id: str) -> Path:
    if not model.ID_RE.match(slate_id):
        raise LedgerError([f"slate id must match {model.ID_RE.pattern}: {slate_id!r}"])
    return directory.expanduser() / f"{slate_id}.jsonl"


def evidence_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# field checks


def nonempty(event: dict[str, Any], key: str, problems: list[str]) -> str | None:
    value = event.get(key)
    if not isinstance(value, str) or not value.strip():
        problems.append(f"`{key}` must be a non-empty string")
        return None
    return value


def one_line(event: dict[str, Any], key: str, problems: list[str]) -> str | None:
    """A non-empty string that status prints on one line."""
    value = nonempty(event, key, problems)
    if value is not None and not value.isprintable():
        problems.append(f"`{key}` must be one printable line")
        return None
    return value


def enum(event: dict[str, Any], key: str, allowed: tuple[str, ...], problems: list[str]) -> str | None:
    value = event.get(key)
    if value not in allowed:
        problems.append(f"`{key}` must be one of {', '.join(allowed)}; got {value!r}")
        return None
    return value


def round_number(event: dict[str, Any], problems: list[str]) -> int | None:
    value = event.get("round")
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        problems.append(f"`round` must be a positive integer; got {value!r}")
        return None
    return value


def _shape(event: dict[str, Any], problems: list[str]) -> str | None:
    kind = event.get("event")
    if kind not in model.EVENTS:
        problems.append(f"`event` must be one of {', '.join(model.EVENTS)}; got {kind!r}")
        return None
    allowed = set(ENVELOPE) | set(REQUIRED[kind]) | set(OPTIONAL[kind])
    for key in REQUIRED[kind]:
        if key not in event:
            problems.append(f"{kind}: missing required field `{key}`")
    for key in sorted(set(event) - allowed):
        problems.append(f"{kind}: unknown field `{key}`")
    agent = event.get("as")
    if not isinstance(agent, str) or not model.ID_RE.match(agent):
        problems.append(f"`as` (agent id) must match {model.ID_RE.pattern}; got {agent!r}")
    return kind


def known_claim(slate: Slate, event: dict[str, Any], problems: list[str]) -> Claim | None:
    cid = event.get("claim")
    claim = slate.claims.get(cid) if isinstance(cid, str) else None
    if claim is None:
        problems.append(f"unknown claim {cid!r}")
    return claim


def angle(slate: Slate, tag: str, angle_id: Any, problems: list[str]) -> dict[str, Any] | None:
    if not isinstance(angle_id, str) or not angle_id:
        problems.append(f"`angle` must be a {tag} angle id; got {angle_id!r}")
        return None
    row = slate.angle(tag, angle_id)
    if row is None:
        found = ""
        if tag == "find":
            ids = slate.angle_ids("find")
            found = f"; find angles: {', '.join(ids)}" if ids else "; this slate has no find angles"
        problems.append(f"unknown {tag} angle {angle_id!r} (not in this slate's init snapshot){found}")
    return row


def angle_lens(row: dict[str, Any] | None, lens: Any, problems: list[str]) -> None:
    if row is None:
        return
    if row.get("lens") and row["lens"] != lens:
        problems.append(f"angle {row['id']!r} belongs to lens {row['lens']!r}, not {lens!r}")
    elif lens == model.CLAIM_LENS and not row.get("lens"):
        problems.append(f"angle {row['id']!r} has no lens; lens {lens} uses only angles of "
                        f"lens {lens}")


def roles(slate: Slate, claim: Claim, agent: Any, kind: str, problems: list[str]) -> None:
    """The finder never judges its own claim, the orchestrator and the gap hunter judge none,
    and a claim's refuters and cutters are disjoint."""
    state = claim.state
    if agent == model.GAP_HUNTER:
        problems.append(f"{kind}: {agent} files gap-hunt claims and answers attacks on them; "
                        f"it never writes {kind}")
    if agent == claim.finder:
        problems.append(f"{kind}: {agent} filed {claim.id} and may not {kind} it")
    if agent == slate.events[0]["as"]:
        problems.append(f"{kind}: {agent} wrote init; the orchestrator never writes {kind}")
    if kind in ("no-refutation", "attack", "verdict") and agent in state.cutters:
        problems.append(f"{kind}: {agent} cut {claim.id}; refuters and cutters are disjoint")
    if kind == "cut" and agent in state.refuters:
        problems.append(f"cut: {agent} attacked {claim.id}; refuters and cutters are disjoint")
    if kind == "cut" and assignments.parallel(slate) and agent in assignments.workers(slate):
        problems.append(f"cut: {agent} holds a finder or refuter worker assignment")


# ---------------------------------------------------------------------------
# validate_event: the common checks, then the protocol's


def validate_event(slate: Slate, event: dict[str, Any]) -> list[str]:
    """Every problem with appending `event` to the replayed `slate`."""
    problems: list[str] = []
    kind = _shape(event, problems)
    if kind is None:
        return problems
    agent = event.get("as")
    if kind == "init":
        if slate.initialised:
            problems.append("init: the slate is already initialised (init is written once, first)")
        _validate_init(event, problems)
        return problems
    if not slate.initialised:
        problems.append(f"{kind}: the slate has no init event; run `{_program()} init` first")
        return problems
    if agent == model.CONVERGE_AGENT and kind != "cutoff":
        problems.append(f"agent id {model.CONVERGE_AGENT!r} is reserved for computed cutoff events")
    _agent_budget(slate, agent, problems)
    protocol_event_checks.validate_event(slate, event, problems)
    return problems


def _agent_budget(slate: Slate, agent: Any, problems: list[str]) -> None:
    """Limit distinct writers, with one additional slot per extra worker."""
    if agent in model.NON_AGENT_IDS:
        return
    seen = slate.agents
    cap = slate.agent_cap
    if agent not in seen and len(seen) >= cap:
        limit = "effective agent cap" if cap != slate.cap("agents") else "caps.agents"
        problems.append(f"agent budget: {agent} would be agent {len(seen) + 1} on this slate; "
                        f"{limit} is {cap} ({', '.join(seen)}); reuse one of them")


def _validate_init(event: dict[str, Any], problems: list[str]) -> None:
    from .angles import validate_rows
    from .config import validate_config
    from .decisions import context_problems

    if "review_context" in event:
        problems.extend(context_problems(event["review_context"]))

    lenses = event.get("lenses")
    mode = event.get("mode") if "mode" in event else None
    if "mode" in event and mode not in model.MODES:
        problems.append(f"`mode` must be one of {', '.join(model.MODES)}; got {mode!r}")
        mode = None
    if not isinstance(lenses, list) or not all(isinstance(x, str) and model.ID_RE.match(x) for x in lenses):
        problems.append(f"`lenses` must be a list of ids matching {model.ID_RE.pattern}")
    elif len(set(lenses)) != len(lenses):
        problems.append("`lenses` contains duplicates")
    elif not lenses:
        problems.append("init: a slate needs at least one lens")
    elif mode is not None:
        problems.extend(_mode_lens_problems(mode, lenses))
    angles = event.get("angles")
    if not isinstance(angles, list):
        problems.append("`angles` must be the resolved angle snapshot (a list)")
    else:
        problems.extend(f"angles snapshot: {p}" for p in validate_rows(angles, "snapshot"))
    if "seat_model" in event and (type(event["seat_model"]) is not int or event["seat_model"] != model.SEAT_MODEL):
        problems.append(f"`seat_model` must be {model.SEAT_MODEL}; got {event['seat_model']!r}")
    refuters = event.get("refuters")
    if "refuters" in event and not (isinstance(refuters, int) and not isinstance(refuters, bool)
                                    and refuters in (1, 2)):
        problems.append(f"`refuters` must be 1 or 2; got {refuters!r}")
    config = event.get("config")
    native_host = event.get("native_host")
    routed = isinstance(config, dict) and config.get("finder_routing") is not None
    profiled = isinstance(config, dict) and bool(config.get("native_profiles"))
    if (routed or profiled) and native_host not in ("claude", "codex", "pi"):
        problems.append("init: native profiles require a saved host of claude, codex or pi")
    if not (routed or profiled) and "native_host" in event:
        problems.append("init: native_host requires finder routing or native profiles")
    config_problems = validate_config(config, "snapshot", complete=True, native_host=native_host)
    problems.extend(f"config snapshot: {p}" for p in config_problems)
    if not problems:
        initial = Slate("init", mode=event["mode"], lenses=event["lenses"], angles=event["angles"],
                        config=event["config"], init_refuters=event["refuters"])
        if routed:
            initial.finder_plan = assignments.finder_plan(initial, event["native_host"])
            problems.extend(initial.finder_plan.problems)
        identities = assignments.workers(initial)
        configured = initial.config.get("native_profiles") or {}
        native_identities = {actor for actor, seat in {**identities, "cutter": "cutter"}.items()
                             if configured.get(seat) and (event.get("seats") or {}).get(seat) != "advisor"}
        if ((assignments.parallel(initial) or routed) and event.get("as") in identities
                or event.get("as") in native_identities):
            problems.append("init: main must use an ID outside the worker assignments")
    for field in ("project_root", "task_config"):
        if field in event:
            path = event[field]
            if not (isinstance(path, str) and path.startswith("/")):
                problems.append(f"`{field}` must be an absolute path; got {path!r}")
    if "pass" in event:
        value = event["pass"]
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            problems.append(f"`pass` must be a positive integer; got {value!r}")
    if "snapshot" in event:
        if not (isinstance(event["snapshot"], str) and model.SHA_RE.match(event["snapshot"])):
            problems.append(f"`snapshot` must be a commit sha; got {event['snapshot']!r}")
        if "pass" not in event:
            problems.append("init: `snapshot` needs `pass`")
    if "since" in event:
        since = event["since"]
        if (not isinstance(since, dict) or set(since) != {"slate", "snapshot"}
                or not (isinstance(since["slate"], str) and model.ID_RE.match(since["slate"]))
                or not (isinstance(since["snapshot"], str) and model.SHA_RE.match(since["snapshot"]))):
            problems.append(f"`since` must be {{slate: <slate id>, snapshot: <commit sha>}}; "
                            f"got {since!r}")
        if "snapshot" not in event:
            problems.append("init: `since` needs `snapshot`")
    if "request" in event:
        nonempty(event, "request", problems)
    if "request_source" in event:
        source = event["request_source"]
        if (not isinstance(source, dict) or set(source) != {"path", "sha256"}
                or not isinstance(source.get("path"), str) or not Path(source["path"]).is_absolute()
                or not isinstance(source.get("sha256"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", source["sha256"])
                or not isinstance(event.get("request"), str)
                or hashlib.sha256(event["request"].encode()).hexdigest() != source["sha256"]):
            problems.append("request_source needs the absolute original path and SHA-256 of the bound request")
    if "requirement_basis" in event:
        basis = event["requirement_basis"]
        if (not isinstance(basis, dict) or set(basis) != {"slate", "rows"}
                or not isinstance(basis.get("slate"), str) or not model.ID_RE.fullmatch(basis["slate"])
                or not isinstance(basis.get("rows"), list)
                or any(not isinstance(row, dict) or not isinstance(row.get("quote"), str)
                       or not review_evidence.contains_quote(event.get("request"), row["quote"])
                       for row in basis.get("rows", []))):
            problems.append("requirement_basis needs the prior slate and quoted rows from the original request")
    if "review_base" in event or "review_scope" in event:
        if not isinstance(event.get("review_base"), str) or not model.SHA_RE.fullmatch(event["review_base"]):
            problems.append("review_base must be a commit or empty-tree SHA")
        if event.get("review_scope") not in ("full", "patch") or "snapshot" not in event:
            problems.append("review_scope must be full or patch on a snapshot")
    if "correction" in event:
        link = event["correction"]
        if (not isinstance(link, dict) or set(link) != {"slate", "reason"}
                or not isinstance(link["slate"], str) or not model.ID_RE.fullmatch(link["slate"])
                or not isinstance(link["reason"], str) or not link["reason"].strip()):
            problems.append("init: correction requires a source slate and nonempty reason")
    _validate_seats(event, problems)


def _mode_lens_problems(mode: str, lenses: list[str]) -> list[str]:
    """The init event's lens list must be the one its mode builds."""
    claims = model.CLAIM_LENS in lenses
    if mode == "finding" and claims:
        return [f"init: mode finding takes no `{model.CLAIM_LENS}` lens"]
    if mode == "claim" and lenses != [model.CLAIM_LENS]:
        return [f"init: mode claim takes only the `{model.CLAIM_LENS}` lens"]
    if mode == "both" and not (claims and len(lenses) > 1):
        return [f"init: mode both needs the `{model.CLAIM_LENS}` lens and another lens"]
    return []


def _validate_seats(event: dict[str, Any], problems: list[str]) -> None:
    def rename(field: str, old: str, new: str) -> str:
        return new + field[len(old):]

    slate_seats = event.get("seats")
    if "seats" in event:
        problems.extend(f"{rename(f, 'converge_seats', 'seats')}: {m}"
                        for f, m in seats.seat_problems(slate_seats))
    if "advisor" not in event:
        return
    advisors = event["advisor"]
    if not isinstance(advisors, dict) or not advisors:
        problems.append("advisor: must map each advisor seat to its roles, brief and startup")
        return
    for seat, record in advisors.items():
        if not (seat in seats.ADVISOR_SEATS and isinstance(slate_seats, dict)
                and slate_seats.get(seat) == "advisor"):
            problems.append(f"advisor.{seat}: given only for an advisor seat")
        problems.extend(f"{rename(f, 'advisor_roles', f'advisor.{seat}')}: {m}"
                        for f, m in seats.roles_problems(record))


def validate_cutoff(slate: Slate, event: dict[str, Any], problems: list[str]) -> None:
    """The computed cutoff, written in phase cutoff; its results must equal a recompute, on
    write and on every replay."""
    if event.get("as") != model.CONVERGE_AGENT:
        problems.append(f"cutoff is computed by `{_program()} cutoff` only; "
                        "it is rejected from --as input")
    phase = protocol.slate_phase(slate)
    if phase != "cutoff":
        problems.append(f"cutoff: the slate is in phase {phase}; cutoff needs phase cutoff")
        open_claims = slate.open_claims()
        if open_claims:
            problems.append("cutoff: open claims remain: "
                            + ", ".join(f"{c.id} ({phase})" for c, phase in open_claims))
        return
    if event.get("results") != protocol.cutoff_results(protocol.compute_cutoff(slate)):
        problems.append("cutoff: results differ from the computed cutoff")


# ---------------------------------------------------------------------------
# apply


def apply_event(slate: Slate, event: dict[str, Any]) -> None:
    slate.events.append(event)
    if event["event"] == "init":
        _apply_init(slate, event)
    else:
        protocol_replay.apply_event(slate, event)
    protocol_replay.track_event(slate, event)


def _apply_init(slate: Slate, event: dict[str, Any]) -> None:
    slate.mode = event["mode"]
    slate.lenses = list(event["lenses"])
    slate.angles = event["angles"]
    slate.config = event["config"]
    slate.init_refuters = event["refuters"]
    slate.snapshot = event.get("snapshot")
    slate.project_root = event.get("project_root")
    slate.review_pass = event.get("pass")
    slate.task_config = event.get("task_config")
    slate.since = event.get("since")
    slate.review_base = event.get("review_base")
    slate.review_scope = event.get("review_scope")
    slate.request = event.get("request")
    slate.requirement_basis = event.get("requirement_basis")
    slate.seats = event.get("seats") or {}
    slate.advisor = event.get("advisor")
    slate.coordinated = bool(event.get("coordinated"))
    slate.correction = event.get("correction")
    if slate.config.get("finder_routing") is not None:
        slate.finder_plan = assignments.finder_plan(slate, event["native_host"])


# ---------------------------------------------------------------------------
# read / append


def _parse(lines: list[bytes], slate_id: str, workflow: list[dict[str, Any]]) -> Slate:
    slate = Slate(slate_id)
    problems: list[str] = []
    claim_lines = iter(lines)
    workflow_by_seq = {event["seq"]: event for event in workflow}
    for index in range(1, len(lines) + len(workflow) + 1):
        where = f"line {index}"
        if index in workflow_by_seq:
            event = workflow_by_seq[index]
        else:
            if not (raw := next(claim_lines, b"")).endswith(b"\n"):
                problems.append(f"{where}: truncated (no trailing newline)")
                break
            try:
                event = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                problems.append(f"{where}: not valid JSON: {exc}")
                break
        if not isinstance(event, dict):
            problems.append(f"{where}: an event must be a JSON object")
            break
        if event.get("seq") != index:
            problems.append(f"{where}: seq must be {index}; got {event.get('seq')!r}")
        if not isinstance(event.get("ts"), str) or not event["ts"]:
            problems.append(f"{where}: `ts` must be an ISO-8601 timestamp")
        if not problems and index == 1 and event.get("event") == "init":
            version = event.get("seat_model")
            if "seat_model" not in event:
                raise OlderSlate(slate_id, event)
            if type(version) is int and version > 0:
                if version < model.SEAT_MODEL:
                    raise OlderSlate(slate_id, event)
                if version > model.SEAT_MODEL:
                    raise NewerSlate(slate_id, version)
        line_problems = validate_event(slate, event)
        problems.extend(f"{where}: {p}" for p in line_problems)
        if problems:
            break
        apply_event(slate, event)
    if problems:
        raise LedgerError(["ledger is corrupt or out of order; every command refuses it:", *problems])
    return slate


def _read_all(fd: int) -> list[bytes]:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = []
    while True:
        chunk = os.read(fd, 1 << 16)
        if not chunk:
            break
        chunks.append(chunk)
    data = b"".join(chunks)
    return data.splitlines(keepends=True)


def read(path: Path, slate_id: str, *, workflow: list[dict[str, Any]] | None = None) -> Slate:
    if workflow is None:
        with coordination.saved_workflow(path, slate_id) as saved:
            return _read(path, slate_id, saved)
    return _read(path, slate_id, workflow)


def _read(path: Path, slate_id: str, workflow: list[dict[str, Any]]) -> Slate:
    if not path.is_file():
        raise LedgerError([f"no slate {slate_id!r} in {path.parent} (expected {path})"])
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        lines = _read_all(fd)
    finally:
        os.close(fd)
    slate = _parse(lines, slate_id, workflow)
    if not slate.initialised:
        raise LedgerError([f"slate {slate_id!r} has no init event: {path}"])
    return slate


def _file_duplicate(slate: Slate, event: dict[str, Any]) -> list[str]:
    """Refuse unchanged content from the same actor on a new file append."""
    if event["event"] != "file":
        return []

    def content(row: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in {"depends": [], **row}.items()
                if key not in (*ENVELOPE, "id")}

    value = content(event)
    for prior in slate.events:
        if (prior["event"] == "file" and prior["as"] == event["as"]
                and content(prior) == value):
            return [(f"file: unchanged content already filed as {prior['id']} at seq={prior['seq']}; "
                     "keep that claim; refresh work before filing distinct content")]
    return []


def step(slate: Slate, event: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Stamp `seq` and `ts`, validate, and refuse a repeated file; apply the event to `slate`
    only when it is clean. Returns the stamped event and its problems."""
    event = {"seq": len(slate.events) + 1, "ts": now(), **event}
    problems = validate_event(slate, event)
    if not problems:
        problems.extend(_file_duplicate(slate, event))
    if not problems:
        apply_event(slate, event)
    return event, problems


def write(path: Path, slate_id: str, build: Any, *, create: bool = False,
          workflow: list[dict[str, Any]] | None = None) -> None:
    """Lock the slate file, replay it once, and call `build(slate)`. It returns the claim
    events for the file and the workflow events for `workflow`, already stamped with `step`
    (file events first). Claim lines go out in one write and one fsync. `build` raises
    `LedgerError` to refuse; then nothing is written."""
    created = False
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_EXCL, 0o644)
            created = True
        except FileExistsError:
            fd = os.open(path, os.O_RDWR | os.O_APPEND)
    else:
        if not path.is_file():
            raise LedgerError([(f"no slate {slate_id!r} in {path.parent} (expected {path}); "
                                f"run `{_program()} init` first")])
        fd = os.open(path, os.O_RDWR | os.O_APPEND)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            saved_workflow = coordination.workflow_for(path, slate_id) if workflow is None else workflow
            slate = _parse(_read_all(fd), slate_id, saved_workflow)
            file_events, workflow_events = build(slate)
            if file_events:
                data = "".join(json.dumps(event, sort_keys=False, ensure_ascii=False) + "\n"
                               for event in file_events).encode("utf-8")
                while data:
                    data = data[os.write(fd, data):]
                os.fsync(fd)
            if workflow_events:
                assert workflow is not None
                workflow.extend(workflow_events)
        except BaseException:
            if created and os.fstat(fd).st_size == 0:
                path.unlink(missing_ok=True)
            raise
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def append(path: Path, slate_id: str, event: dict[str, Any], *, create: bool = False,
           build: Any = None, workflow: list[dict[str, Any]] | None = None,
           workflow_event: bool = False) -> dict[str, Any]:
    """Lock, replay, validate, append one line, fsync. Returns the written event.

    `build(slate)` may fill computed fields from the replayed state before validation.
    """
    written: list[dict[str, Any]] = []

    def one(slate: Slate) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        fields = dict(event)
        if build is not None:
            fields.update(build(slate))
        stamped, problems = step(slate, fields)
        if problems:
            raise LedgerError(problems)
        written.append(stamped)
        return ([], [stamped]) if workflow_event else ([stamped], [])

    write(path, slate_id, one, create=create, workflow=workflow)
    return written[0]


def given(event: dict[str, Any], key: str) -> bool:
    value = event.get(key)
    return isinstance(value, str) and bool(value.strip())


def rebut_evidence(event: dict[str, Any], problems: list[str]) -> str | None:
    evidence = nonempty(event, "evidence", problems)
    if evidence is not None and event.get("evidence_sha256") != evidence_hash(evidence):
        problems.append("`evidence_sha256` does not match the evidence")
    return evidence
