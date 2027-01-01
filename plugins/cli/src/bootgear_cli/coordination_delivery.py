"""Project committed offers for one authorized seat and occupant generation."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

from bootgear_cli import clikit, coordination, coordination_prose, participant_evidence

COORDINATES = {"action", "claim", "lens", "angle", "batch", "when", "round", "phase", "origin"}
RULES = ("difficulty_basis", "caps", "steps", "policies", "patch_limits", "correction", "scope", "conflict_rule", "requirements", "review", "review_context", "model_rule", "request")
CHOICES = {"stance": ["rebut", "withdraw"], "verdict": ["accept-reply", "reject-reply"],
           "tier": ["reproduced", "traced", "inferred"]}
COMMUNICATION = {"message", "blocked", "result"}


def role_input(store, seat):
    """Use the same seat-specific opening for launch, retry, join and recovery."""
    active = coordination.active_slate(store)
    selected = active.get("role_inputs", {}).get(seat) if active else None
    entry = store.state["seats"][seat]
    if (not selected or store.state["seats"]["main"]["occupant"]["host"] != "codex"
            or entry.get("mechanism") == "advisor" or coordination.linked(store, seat)):
        return selected
    return {**selected, "opening": selected["opening"] + (
        "\n\nFor long commands, set a long `exec` yield and loop on `write_stdin` "
        "within that call until the command finishes.")}


def role_brief(store, seat):
    """Deliver the current role rules to a new or retained occupant once."""
    active = coordination.active_slate(store)
    entry = store.state["seats"][seat]
    generation = [active["id"], entry["generation"]] if active else None
    if not active or entry.get("role_input_generation") == generation:
        return None
    selected = role_input(store, seat)
    if selected:
        entry["role_input_generation"] = generation
        return "\n\n".join([*([selected["opening"]]
            if entry.get("role_opening_generation") != generation else []), selected["instructions"],
            *(["Use bootgear_gear for Gear commands."] if clikit.host() == "pi" else [])])
    return None


def native_brief(store, seat, invitation):
    """Keep launch instructions private and role instructions separate."""
    active = coordination.active_slate(store)
    entry = store.state["seats"][seat]
    selected = role_input(store, seat)
    host = store.state["seats"]["main"]["occupant"]["host"]
    prompt = selected["opening"] if selected else None
    if prompt:
        entry["role_opening_generation"] = [active["id"], entry["generation"] + 1]
    return {"join_command": coordination.native_join_command(invitation, host),
            **({"prompt": prompt} if prompt else {})}


def validate_request(source, *, main=False):
    """Refuse a changed bound request before delivering or accepting worker work."""
    if "path" not in source:
        return
    recovery = ("Restore the original file or start a fresh review." if main
                else "Notify main to restore the file or start a fresh review.")
    try:
        digest = hashlib.sha256(Path(source["path"]).read_bytes()).hexdigest()
    except OSError as error:
        clikit.refuse(f"cannot read original request: {error}. {recovery}")
    if digest != source["sha256"]:
        clikit.refuse(f"original request changed: {source['path']}. {recovery}")


def communication_batch(messages):
    """Keep one delivery or return the batch with its exact acknowledgement IDs."""
    return (messages[0] if len(messages) == 1 else
            {"kind": "messages", "message_id": ",".join(row["message_id"] for row in messages), "messages": messages})


def _text(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _digest(value) -> str:
    return hashlib.sha256(_text(value).encode()).hexdigest()


def _generation(store) -> str:
    return f"{store.seat}:{store.state['seats'][store.seat]['generation']}"


def _delta(history, key, value):
    digest = _digest(value)
    if history.get(key) == digest:
        return False
    history[key] = digest
    return True


def _compact(value):
    """Drop empty containers from presentations only. Keep false, zero, action indices and example checks."""
    if isinstance(value, dict):
        return {key: clean for key, item in value.items()
                if (clean := item if key == "check" else _compact(item)) not in ([], {})}
    if isinstance(value, list):
        return [clean for item in value if (clean := _compact(item)) not in ([], {})]
    return value


def project(store, result):
    """Commit delivery history under the same lock as seat authorization."""
    if result.get("kind") != "assignment" or not result.get("work"):
        return result
    active = coordination.active_slate(store)
    if active is None or result.get("slate") != active["id"]:
        return result
    key = _generation(store)
    history = active.setdefault("delivery_history", {}).setdefault(key, {})
    offer = result["work"]
    validate_request(offer.get("request", {}), main=store.seat == "main")
    assignment = store.state["assignments"][result["assignment_id"]]
    left = assignment.get("remaining_angles")
    needed = {angle for angles in left.values() for angle in angles} if left is not None else None
    work = {"phase": offer["phase"]}
    if store.seat != "main" and (brief := role_brief(store, store.seat)):
        work["role_brief"] = brief
    for name in RULES:
        if name in offer and _delta(history, "rule:" + name, offer[name]):
            work[name] = offer[name]
    work["definitions"] = [row for row in offer.get("definitions", [])
                           if needed is None or row["id"] in needed
                           if _delta(history, "angle:" + row["id"], row)]
    work["items"] = []
    for row in offer.get("items", []):
        if offer["phase"] == "find" and row.get("action") == "find":
            # The coordinates already identify every assigned lens and angle.
            continue
        identifier = row.get("id")
        if left is not None and not left.get(identifier):
            continue
        if identifier is None:
            work["items"].append(row)
            continue
        item = {"id": identifier}
        for field, value in row.items():
            if field == "angles" and row.get("action") == "attack" and isinstance(row.get("batch"), int):
                item[field] = left[identifier] if left is not None else value
                item["progress"] = f"{len(item[field])} fixed angles left"
                continue
            if field in {"attacks", "replies", "verdicts"} and isinstance(value, list):
                item[field + "_refs"] = [event["seq"] for event in value]
                fresh = [event for event in value
                         if _delta(history, f"event:{identifier}:{field}:{event['seq']}", event)]
                if fresh:
                    item[field] = fresh
                continue
            if (field in COORDINATES and field != "claim") or _delta(history, f"claim:{identifier}:{field}", value):
                item[field] = value
        if row.get("action") == "attack" and row.get("batch") == "fresh-eye" and not row.get("attacks"):
            item["progress"] = "No checks recorded yet."
        work["items"].append(item)
    templates = {}
    coordinates = {}
    for index, row in enumerate(offer["actions"]):
        value = row["input"]
        if left is not None and not left.get(value.get("claim")):
            continue
        kind = value["action"]
        template = templates.setdefault(kind, {"required": row.get("required", [])[:], "conditions": [],
                                               "fields": [], "choices": {}, "required_when": []})
        template["fields"] = list(dict.fromkeys([*template["fields"],
            *(name for name in value if name not in COORDINATES | {"context", "source_seq"})]))
        template["choices"].update({name: choices for name, choices in CHOICES.items() if name in value})
        template["choices"].update(row.get("choices", {}))
        if row.get("formats"):
            template.setdefault("formats", {}).update(row["formats"])
        if kind == "no-refutation" and value.get("checks"):
            template["check"] = value["checks"][0]
        if isinstance(value.get("evidence"), dict):
            template["evidence_keys"] = list(value["evidence"])
            if value.get("claim"):
                template.setdefault("evidence_keys_by_claim", {})[value["claim"]] = list(value["evidence"])
        if "effect" in row:
            effect = {"when": {name: value[name] for name in ("stance", "verdict") if name in value},
                      "effect": row["effect"]}
            if effect not in template.setdefault("effects", []):
                template["effects"].append(effect)
        template["required"] = [name for name in template["required"] if name in row.get("required", [])]
        template["conditions"] = list(dict.fromkeys([*template["conditions"], *row.get("conditions", [])]))
        rule = {"values": {name: value[name] for name in ("stance", "verdict") if name in value},
                "required": row.get("required", [])}
        if kind == "cut":
            rule["values"]["claim"] = value["claim"]
        if kind == "file" and "requirement" in value:
            rule["values"] = {"lens": value["lens"], "angle": value["angle"]}
        if rule not in template["required_when"]:
            template["required_when"].append(rule)
        focus = {field: item for field, item in value.items()
                 if field in COORDINATES - {"action", "origin", "phase"} and item != ""}
        coordinate = coordinates.setdefault(_text(focus), {**focus, "actions": {}})
        coordinate["actions"].setdefault(kind, index)
    work["templates"] = {kind: row for kind, row in templates.items()
                         if _delta(history, "template:" + kind, row)}
    work["coordinates"] = list(coordinates.values())
    projected = {name: value for name, value in result.items()
                 if name not in {"work", "progress_at", "batch", "presentations", "responses", "remaining_angles"}}
    if left is not None and not coordinates:
        projected["message"] = "All fixed checks are recorded. Complete the assignment with no further actions."
    else:
        notes = []
        if offer.get("definitions") and not work["definitions"]:
            notes.append("Definitions were sent earlier.")
        if templates and not work["templates"]:
            notes.append("Templates were sent earlier.")
        if notes:
            work["note"] = " ".join(notes)
    projected["work"] = _compact(work)
    # Retain each presentation so pages stay stable after later polls and actions.
    presentations = assignment.setdefault("presentations", {}).setdefault(key, [])
    if not presentations or presentations[-1] != projected:
        presentations.append(copy.deepcopy(projected))
    return {**projected, "_presentation": len(presentations) - 1, "_submitted": history.get("submitted", {})}


def submitted(store, active, events):
    """Track only records written by this occupant. Replacements receive the original evidence."""
    history = active.setdefault("delivery_history", {}).setdefault(_generation(store), {})
    own = history.setdefault("submitted", {})
    for event in events:
        if event["event"] == "file":
            own[event["id"]] = event["seq"]
        elif event["event"] in {"attack", "no-refutation", "reply", "verdict", "cut"}:
            own[str(event["seq"])] = True


def structured_work(result, page_id):
    text = _text(result)
    if len(text.encode()) > 11000:
        chunk = page(text, 0)
        return {"kind": "assignment", "status": result["status"], "slate": result["slate"],
                "assignment_id": result["assignment_id"], "message_id": result["message_id"],
                "work_page": chunk, "presentation": page_id, "phase": result["work"]["phase"],
                "retrieve": f"lookup work {result['assignment_id']} --presentation {page_id} --offset {chunk['next_offset']}"}
    return result


def page(text: str, offset: int):
    encoded = text.encode()
    if offset < 0 or offset > len(encoded):
        clikit.refuse("offset must identify a UTF-8 page boundary")
    try:
        encoded[:offset].decode()
    except UnicodeError:
        clikit.refuse("offset must identify a UTF-8 page boundary")
    chunk = encoded[offset:offset + 7500].decode(errors="ignore")
    while len(_text(chunk).encode()) > 10000:
        chunk = chunk[:len(chunk) // 2]
    end = offset + len(chunk.encode())
    return {"text": chunk, "offset": offset, "next_offset": end if end < len(encoded) else None}


def lookup(caller, kind: str, identifier: str, offset: int = 0, presentation: int = 0, *, prose=False):
    """Read only committed content exposed to the current occupant."""
    with coordination.transaction(caller) as store:
        return _lookup(store, kind, identifier, offset, presentation, prose=prose)


def _lookup(store, kind, identifier, offset, presentation, *, prose=True):
    active = coordination.active_slate(store)
    key = _generation(store)

    def visible(assignment):
        return (assignment and active and assignment.get("slate") == active["id"]
                and assignment["executor_seat"] == store.seat and key in assignment.get("presentations", {}))

    value = None
    if kind == "brief":
        if active and identifier == store.seat:
            entry = store.state["seats"][store.seat]
            if entry.get("role_input_generation") == [active["id"], entry["generation"]]:
                value = role_input(store, store.seat)
    elif kind == "delivery":
        identifiers = identifier.split(",")
        messages = [row["body"] for row in store.state["deliveries"]
                    if row["message_id"] in identifiers
                    and row.get("paged_for", {}).get(store.seat) == store.state["seats"][store.seat]["generation"]]
        value = communication_batch(messages) if len(messages) == len(identifiers) else None
        if value and value.get("writer"):
            value = {name: item for name, item in value.items() if name != "progress_at"}
    elif kind == "report":
        value = active.get("reports", {}).get(key, {}).get(identifier) if active else None
    elif kind in {"work", "result"}:
        assignment = store.state["assignments"].get(identifier)
        field = "presentations" if kind == "work" else "responses"
        pages = assignment.get(field, {}).get(key, []) if visible(assignment) else []
        if 0 <= presentation < len(pages):
            value = pages[presentation]
    else:
        for assignment in filter(visible, store.state["assignments"].values()):
            field = "definitions" if kind == "angle" else "items"
            matching = [row for row in assignment["work"].get(field, []) if row.get("id") == identifier]
            if matching:
                value = matching[-1]
    if value is None:
        scope = "this occupant" if kind == "delivery" else "this occupant on the active slate"
        clikit.refuse(f"{kind} {identifier} was not delivered to {scope}")
    reference = {"kind": kind, "id": identifier,
                 **({"presentation": presentation} if kind in {"work", "result"} else {})}
    if prose:
        own = active.get("delivery_history", {}).get(key, {}).get("submitted", {}) if active else {}
        return {**reference, "offset": offset, "_value": value, "_submitted": own}
    data = value["data"] if kind in {"result", "report"} else value
    chunk = page(_text(data), offset)
    if kind == "report" and chunk["next_offset"] is None:
        chunk["next"] = value["next"]
    if (kind == "delivery" and chunk["next_offset"] is None
            and store.state["seats"][store.seat]["occupant"]["host"] == "codex"):
        chunk["_delivery"] = value
    return {**reference, **({"phase": data["work"]["phase"]} if kind == "work" else {}), **chunk}


def response(caller, assignment_id, data, lines, *, prose, offer=None):
    """Measure the selected output. Save only results that need continuation."""
    if (coordination_prose.size(lines, data["next"]) if prose else len(_text(data).encode())) <= 10500:
        return data, lines, data["next"]
    program = clikit.gear_command("cli", "coordination")
    step = data["next"]
    with coordination.transaction(caller) as store:
        assignment = store.state["assignments"].get(assignment_id)
        if not assignment or assignment["executor_seat"] != store.seat:
            clikit.refuse("result does not belong to this seat")
        key = _generation(store)
        if data["assignment"]["status"] == "open" and "remaining_angles" not in assignment:
            presentations = assignment.get("presentations", {}).get(key, [])
            if presentations:
                offer = (assignment_id, len(presentations) - 1)
        if offer:
            step = f"{program} lookup work {offer[0]} --presentation {offer[1]} --offset 0 --prose"
        elif not prose and (follow := data.get("next_work")):
            if follow.get("kind") in {"delivery", "report"}:
                step = f"{program} lookup {follow['kind']} {follow['id']} --offset 0 --prose"
            else:
                lines = coordination_prose.lines(follow) + lines
        saved = {"data": data, "lines": lines, "next": step}
        rows = assignment.setdefault("responses", {}).setdefault(key, [])
        if not rows or rows[-1] != saved:
            rows.append(copy.deepcopy(saved))
        number = len(rows) - 1
    if prose:
        command = f"{program} lookup result {assignment_id} --presentation {number}"
        chunk, step = coordination_prose.page(lines, 0, command, step)
        return {**data, "result_page": chunk, "presentation": number}, [chunk["text"]], step
    summary = {key: value for key, value in data["assignment"].items() if key != "reply"}
    result = {"assignment": summary, "result_page": page(_text(data), 0), "presentation": number}
    step = (f"{program} lookup result {assignment_id} "
            f"--presentation {number} --offset {result['result_page']['next_offset']} --json")
    return result, [], step


def bounded_report(caller, data, step, *, prose=False):
    """Page large status reports without dropping owner subjects or recovery instructions."""
    if not prose and len(_text(data).encode()) <= 10500:
        return data
    with coordination.transaction(caller) as store:
        if data.get("writer") and data.get("kind") == "assignment":
            deliveries = [row for row in store.state["deliveries"] if row["recipient"] == store.seat
                          and row["message_id"] == data["message_id"] and row["kind"] == "assignment"]
        else:
            deliveries = [row for row in store.state["deliveries"] if row["kind"] in COMMUNICATION
                          and row["body"] in data.get("messages", [data])
                          and (row["recipient"] == store.seat or row["body"].get("sender_seat") == store.seat
                               or row["body"].get("seat") == store.seat)]
        if deliveries:
            for delivery in deliveries:
                delivery.setdefault("paged_for", {})[store.seat] = store.state["seats"][store.seat]["generation"]
            return {"kind": "delivery", "id": data["message_id"], **({} if prose else page(_text(data), 0))}
        active = coordination.active_slate(store)
        if active is None:
            return data
        rows = active.setdefault("reports", {}).setdefault(_generation(store), {})
        identifier = "report-" + _digest({"state": data if prose else participant_evidence.reminder_state(data), "next": step,
            "generations": {seat: entry["generation"] for seat, entry in store.state["seats"].items()}})[:16]
        rows.setdefault(identifier, {"data": copy.deepcopy(data), "next": step})
    return {"kind": "report", "id": identifier, **({} if prose else page(_text(data), 0))}


def expand(assignment, value):
    """Resolve one action coordinate before the provider validates its conclusions."""
    index = value.get("at")
    choices = assignment["work"]["actions"]
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(choices):
        raise ValueError("at must identify an action from the saved assignment")
    saved = choices[index]["input"]
    problems = []
    for name in COORDINATES | {"source_seq", "context", "slate", "role", "seat"}:
        if saved.get(name) and name in value and value[name] != saved[name]:
            problems.append(f"{name} must match saved action {index}")
    if problems:
        raise ValueError("; ".join(sorted(problems)))
    return {**{name: item for name, item in saved.items() if item != ""},
            **{name: item for name, item in value.items() if name != "at"}}
