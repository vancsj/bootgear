"""Offer the next review batch for a coordination seat."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from bootgear_cli import clikit

from . import ledger, protocol, seats, work
from .model import Slate

DOMAIN_REFUSAL_CODE = 3


class DomainRefusal(ledger.LedgerError):
    """The requested completion is not allowed yet; the planner exits with `DOMAIN_REFUSAL_CODE`."""


def plan(request: dict[str, Any]) -> dict[str, Any] | None:
    active = request["slate"]
    slate_id = active["id"]
    path = ledger.slate_path(Path(request["store"]) / "slates", slate_id)
    if request.get("discover"):
        return _discover(request, path)
    slate = ledger.read(path, slate_id, workflow=active["workflow"])
    actor, role = request["seat"], request["role"]
    role_host = _role_host(request, actor)
    if role not in seats.SEATS:
        return None
    if completion := request.get("complete"):
        return completion_events(slate, actor, role, completion, role_host)
    offer = _offer(slate, actor, role, role_host)
    if offer is not None:
        if actor in active.get("advisors", ()) and active.get("advisor_scope"):
            offer["work"]["scope"] = active["advisor_scope"]
        return offer
    if role == "main":
        for seat in request.get("pending_advisors", ()):
            advisor_role = active.get("roster", {}).get(seat)
            if advisor_role and work.package(slate, seat, _role_host(request, seat), requested=advisor_role)["actions"]:
                return {"launch": seat}
    return None


def _role_host(request: dict[str, Any], actor: str) -> str:
    occupant = request.get("seats", {}).get(actor, {}).get("occupant")
    return occupant["host"] if occupant else clikit.host() or "claude"


def _fingerprint(path: Path) -> dict[str, int]:
    stat = path.stat()
    return {field: getattr(stat, "st_" + field)
            for field in ("dev", "ino", "size", "mtime_ns", "ctime_ns")}


def _discover(request: dict[str, Any], path: Path) -> dict[str, Any]:
    active = request["slate"]
    while time.monotonic() < request["deadline"]:
        before = _fingerprint(path)
        slate = ledger.read(path, active["id"], workflow=active["workflow"])
        after = _fingerprint(path)
        if before == after:
            break
    else:
        raise ledger.LedgerError(["converge discovery deadline reached; retry with current slate state"])
    ready = []
    for actor, role in active.get("roster", {}).items():
        package = work.package(slate, actor, _role_host(request, actor), requested=role)
        if package["actions"]:
            subjects = list(dict.fromkeys(_subject(row["input"]) for row in package["actions"]))
            ready.append({"seat": actor, "subjects": subjects})
    return {"state": "done" if protocol.slate_phase(slate) == "done" else "working",
            "ready": ready, "dependencies": [
        {"path": str(path.relative_to(request["store"])), "fingerprint": after}]}


def _subject(value: dict[str, Any]) -> str:
    coordinates = ("claim", "lens", "angle", "batch", "when", "round")
    return " ".join([value["action"], *(f"{key} {value[key]}" for key in coordinates if value.get(key))])


def fixed_angles(slate: Slate, offer: dict[str, Any]) -> dict[str, list[str]]:
    """Restrict remaining fixed checks to claims in this assignment."""
    return {row["id"]: protocol.open_angles(slate, slate.claims[row["id"]], row["batch"])
            for row in offer["items"] if row.get("action") == "attack" and isinstance(row.get("batch"), int)}


def completion_events(slate: Slate, actor: str, role: str, completion: dict[str, Any],
                      role_host: str, saved: Slate | None = None) -> dict[str, Any]:
    """The workflow events that complete an assignment, or a `DomainRefusal` that names the remaining subjects."""
    if role == "gap-hunter" and completion["work"]["phase"] == "gap-hunt" and protocol.slate_phase(slate) == "gap-hunt":
        event = {"event": "gap-hunt-done", "as": actor, "seq": len(slate.events) + 1, "ts": ledger.now()}
        if problems := ledger.validate_event(slate, event):
            raise DomainRefusal(problems)
        return {"workflow": [event]}
    fixed = fixed_angles(slate, completion["work"])
    if fixed:
        if any(fixed.values()):
            # A refused batch commits nothing. Report the same checks as the next poll.
            angles = completion.get("remaining_angles", {row["id"]: row["angles"] for row in completion["work"]["items"]})
            raise DomainRefusal([f"{claim}: {len(names)} fixed angles left"
                                 for claim, names in angles.items() if names])
        return {"workflow": []}
    current = _offer(slate, actor, role, role_host)
    remaining = _focus(current["work"]) & _focus(completion["work"]) if current else set()
    if remaining:
        subjects = set()
        closing = set()
        for item in sorted(remaining):
            value = json.loads(item)
            claim = slate.claims.get(value.get("claim"))
            if (value["action"] in {"attack", "no-refutation"} and value.get("batch") == protocol.FRESH_EYE
                    and claim and claim.state.attacks.get(protocol.FRESH_EYE)):
                closing.add(claim.id)
            elif value.get("context", {}).get("phase") == "find" and value["action"] in {"file", "find-run", "angle-na"}:
                if value["action"] != "file":
                    subjects.add(f"find-run or angle-na lens {value['lens']} angle {value['angle']}")
            else:
                subjects.add(_subject(value))
        if closing:
            for index, row in enumerate(completion["work"]["actions"]):
                value = row["input"]
                if (value["action"] != "no-refutation" or value.get("batch") != protocol.FRESH_EYE
                        or value.get("claim") not in closing):
                    continue
                cid = value["claim"]
                checks = slate.claims[cid].state.attacks[protocol.FRESH_EYE]
                if saved is None or checks == saved.claims[cid].state.attacks.get(protocol.FRESH_EYE):
                    action = json.dumps({"at": index, "checks": [], "last": True})
                    subjects.add(f"{cid}: checks saved. Close with {action} without resubmitting evidence.")
                    closing.remove(cid)
            if closing:
                subjects.add(f"{', '.join(sorted(closing))}: put last: true on the final fresh-eye action of each claim")
            raise DomainRefusal(sorted(subjects))
        raise DomainRefusal(["finish the assignment's evidence before completing it", *sorted(subjects)])
    return {"workflow": []}


def _focus(work: dict[str, Any]) -> set[str]:
    """Compare required actions across batches. Attack annotations can repeat."""
    coordinates = ("action", "context", "claim", "lens", "angle", "batch", "when", "round")
    return {
        json.dumps({key: row["input"][key] for key in coordinates if key in row["input"]}, sort_keys=True)
        for row in work["actions"]
        if (row["input"]["action"], row["input"].get("phase")) != ("angle-na", "attack")
        and not (row["input"]["action"] == "review-check" and "comparison" not in row["input"].get("requirements", {}))
    }


def _offer(slate: Slate, actor: str, role: str, role_host: str) -> dict[str, Any] | None:
    package = work.package(slate, actor, role_host, requested=role)
    if not package["actions"]:
        return None
    for action in package["actions"]:
        action["input"].pop("slate")
        action["input"].pop("role")
        action["input"].pop("seat")
    actions = [
        {key: value for key, value in action["input"].items() if key != "source_seq"}
        for action in package["actions"]
    ]
    identity = hashlib.sha256(json.dumps(actions, sort_keys=True).encode()).hexdigest()
    public = {key: package[key] for key in ("phase", "items", "definitions", "difficulty_basis",
                                            "caps", "steps", "policies", "patch_limits", "actions")}
    if slate.correction is not None:
        public["correction"] = slate.correction
    if "filing_rule" in package:
        public["filing_rule"] = package["filing_rule"]
    for key in ("requirements", "review", "review_context", "model_rule"):
        if key in package:
            public[key] = package[key]
    return {"batch": identity, "receiver": "main", "message": _description(public, actions), "work": public}


def _description(package: dict[str, Any], actions: list[dict[str, Any]]) -> str:
    message = "The work field lists Converge actions. Complete required work in one act call. Add optional evidence when available."
    if package["phase"] == "gap-hunt":
        return ("Find gaps in the assigned scope. Send the claims in one act call, also with zero claims. "
                "The call completes this assignment. "
                "Completing this assignment records gap-hunt-done, even with zero claims. "
                "last: true closes only a fresh-eye batch.")
    if not any(action.get("batch") == "fresh-eye" for action in actions):
        return message
    kinds = {action.get("action") for action in actions}
    if "reply" in kinds:
        return message + " Use rebut with evidence or withdraw for each assigned attack."
    if "verdict" in kinds:
        return message + " Use accept-reply or reject-reply with evidence for each assigned reply."
    cap = package.get("caps", {}).get("fresh_eye", 5)
    return ("The work field lists the fresh-eye checks. "
            "attacks lists prior checks for this claim and batch, including attack and no-refutation rows. "
            "Choose your own angle names for fresh-eye checks. Avoid names in used across all batches. "
            "reviewers names the assigned fixed and fresh-eye seats for each claim. "
            "Use no-refutation for checks that do not refute the claim. Use attack only for a refutation. "
            f"The cap is {cap} checks. Each attack and each no-refutation check row counts once. "
            "The batch closes automatically at the cap. "
            "Put last: true on the final fresh-eye action of each claim to close its batch below the cap. "
            "For a claim with saved checks, use its no-refutation coordinate with checks: [] and last: true to close it. "
            "last: true does not close a gap hunt. "
            "Send all actions in one act call. The call completes this assignment.")


def main() -> None:
    if clikit.event_help("converge", "plan",
                         "stdin JSON from coordination: slate, store, seat, role, and optional seats. "
                         "discover=true requires a monotonic deadline and returns ready owners and dependency fingerprints. "
                         "Otherwise, complete validates completion; ordinary calls return an offer, launch, or null.",
                         {"slate": {"id": "review-example", "workflow": []},
                          "store": "<store>", "seat": "main", "role": "main"}):
        return
    try:
        request = json.load(sys.stdin)
        print(json.dumps(plan(request)))
    except DomainRefusal as refusal:
        print(refusal, file=sys.stderr)
        sys.exit(DOMAIN_REFUSAL_CODE)
    except (ledger.LedgerError, OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
