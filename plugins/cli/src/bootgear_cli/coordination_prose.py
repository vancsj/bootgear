"""Render the authorized projection as prose blocks. Each claim stays in one block."""
from __future__ import annotations

from bootgear_cli import clikit, coordination_report

LIMIT = 10500


def size(lines, step=None):
    return sum(len(line.encode()) + 1 for line in lines) + (len(step.encode()) + 7 if step else 0)


def page(blocks, offset, command, final, reserve=0):
    """Offsets count printed UTF-8 bytes between blocks, excluding the page's next command."""
    start = 0
    lines = []
    step = final
    for index, block in enumerate(blocks):
        end = start + size([block])
        if start >= offset:
            if start > offset and not lines:
                clikit.refuse("This offset does not start a section. Use the offset in the previous page’s next command.")
            following = f"{command} --offset {end} --prose" if index + 1 < len(blocks) else final
            if lines and end - offset + size([], following) + reserve > LIMIT:
                break
            step = following
            lines.append(block)
        start = end
    if not lines and offset != start:
        clikit.refuse("This offset does not start a section. Use the offset in the previous page’s next command.")
    return {"text": "\n".join(lines), "offset": offset, "next_offset": start if start < size(blocks) else None}, step


def paragraphs(lines):
    """Long messages and source documents can continue inside a line. Claims bypass this split."""
    for line in lines:
        data = line.encode()
        while len(data) > 8500:
            chunk = data[:8500].decode(errors="ignore")
            yield chunk
            data = data[len(chunk.encode()):]
        yield data.decode()


def fields(value, prefix=""):
    """Keep nested labels and list membership, including false and zero."""
    if isinstance(value, dict) and value:
        return [line for key, child in value.items() for line in fields(child, f"{prefix} {key}".strip())]
    if isinstance(value, list) and value:
        if any(isinstance(item, (dict, list)) for item in value):
            return [line for i, child in enumerate(value, 1) for line in fields(child, f"{prefix} {i}")]
        value = ", ".join(map(str, value))
    if isinstance(value, bool):
        value = str(value).lower()
    return [f"{prefix}: {value}"] if value is not None and value != {} and value != [] else []


def inventory(view):
    rows = dict(view)
    quotes = rows.pop("quotes", [])
    checks = rows.pop("results", {})
    previous = rows.pop("previous", None)
    output = [f"REQUEST: {rows.pop('request')}"] if "request" in rows else []
    if "inventory" in rows:
        output.append(f"INVENTORY {rows.pop('inventory')}")
    output.extend(fields(rows, "Requirements"))
    output.extend(f"Q{i} {quote}" for i, quote in enumerate(quotes, 1))
    for key, check in checks.items():
        output.extend(fields(check, key))
    if previous:
        output.extend(["Previous inventory", *inventory(previous)])
    return list(paragraphs(output))


def _actions(row):
    topic = " ".join(f"{key}={value}" for key, value in row.items() if key not in {"actions", "claim"})
    choices = ", ".join(f"{name} at={index}" for name, index in row["actions"].items())
    return f"{topic}  {choices}".strip()


def _saved(event):
    header = f"seq={event['seq']}  {event['as']}"
    if "outcome" in event:
        angles = ", ".join(event["angles"]) if "angles" in event else event["angle"]
        return [f"Check {header}  {angles}  {event['outcome']}", f"Tell: {event['tell']}",
                f"Evidence: {event['evidence']}", f"Searches: {event['searches']}",
                f"Control: {event['positive_control']}"]
    hidden = {"event", "seq", "as", "claim", "batch", "ts", "action_id", "action_hash", "evidence_sha256"}
    return [f"{event['event'].title()} {header}", *fields({k: v for k, v in event.items() if k not in hidden})]


def claim_lines(item, own):
    row = dict(item)
    identifier = row.pop("id")
    title = [identifier, row.pop("kind", "")]
    if identifier in own:
        for key in ("claim", "trigger", "evidence"):
            row.pop(key, None)
    title.append(row.pop("loc", ""))
    for key in ("tier", "lens", "status"):
        if key in row:
            title.append(f"{key}={row.pop(key)}")
    saved = []
    for key in ("attacks", "replies", "verdicts"):
        row.pop(key + "_refs", None)
        for event in row.pop(key, []):
            if str(event["seq"]) not in own:
                saved.extend(_saved(event))
    for when, track in row.pop("cuts", {}).items():
        saved.extend(fields({k: v for k, v in track.items() if k != "rounds"}, when))
        for cut in track["rounds"]:
            if str(cut["seq"]) in own:
                saved.append(f"{when} round={cut['round']} seq={cut['seq']}")
            else:
                if identifier in own and cut.get("exact_basis"):
                    cut = {**cut, "exact_basis": cut["exact_basis"][1:]}
                saved.extend(_saved(cut))
    return [" ".join(filter(None, title)), *fields(row), *saved]


def work_lines(result, own):
    work = dict(result["work"])
    header = f"{result['assignment_id']} {work.pop('phase')} ({result['status']})  {result['slate']}  {result['message_id']}"
    output = [header]
    if result.get("message") != f"{result['executor_seat']}: {result['work']['phase']}":
        output.append(result["message"])
    if brief := work.pop("role_brief", None):
        output.extend(brief.splitlines())
    items = work.pop("items", [])
    definitions = work.pop("definitions", [])
    templates = work.pop("templates", {})
    coordinates = work.pop("coordinates", [])
    if requirements := work.pop("requirements", None):
        output.extend(inventory(requirements))
    output.extend(fields(work))
    for angle in definitions:
        details = dict(angle)
        output.append(f"{details.pop('id')} ({details.pop('tag')})  {details.pop('tell')}  {details.pop('asks')}")
        output.extend(fields(details, "  "))
    for name, template in templates.items():
        rules = dict(template)
        output.append(f"Submit {name}")
        output.extend(rules.pop("conditions", []))
        for condition in rules.pop("required_when", []):
            if values := condition.get("values"):
                when = ", ".join(f"{key}={value}" for key, value in values.items())
                required = ", ".join(condition.get("required", [])) or "no additional fields"
                output.append(f"For {when} supply {required}.")
        if check := rules.pop("check", None):
            output.append(f"{name} checks entry: {', '.join(check)}")
        if "evidence_keys_by_claim" in rules:
            rules.pop("evidence_keys", None)
        if rules:
            output.extend(fields(rules))
    actions = {}
    for row in coordinates:
        if "claim" in row:
            actions.setdefault(row["claim"], []).append(_actions(row))
        else:
            output.append(_actions(row))
    output = list(paragraphs(output))
    groups = {}
    for item in items:
        if "id" in item and item.get("angles"):
            groups.setdefault(tuple(item["angles"]), []).append(item["id"])
    for angles, ids in groups.items():
        if len(ids) > 1:
            output.append(f"Owed by {', '.join(ids)}: {', '.join(angles)}")
    claims = {}
    for item in items:
        row = dict(item)
        if "id" not in row:
            filed = row.pop("filed", [])
            output.extend(fields(row))
            output.extend("\n".join(claim_lines(claim, own)) for claim in filed)
            continue
        if row.get("angles") and len(groups[tuple(row["angles"])]) > 1:
            del row["angles"]
        claims.setdefault(row["id"], []).extend(claim_lines(row, own))
    for identifier, claim in claims.items():
        output.append("\n".join([*claim, *actions.get(identifier, [])]))
    return output


def lines(result):
    if "participants" in result:
        return coordination_report.lines(result, include_next=False)
    if result.get("messages"):
        return [line for row in result["messages"] for line in lines(row)]
    values = dict(result)
    if values.get("kind") == "launch":
        values.pop("launch", None)
    prompt = values.pop("prompt", None)
    return list(paragraphs([*(prompt.splitlines() if prompt else []), *fields(values)]))
