"""Independent requirement checks and repair relations in the review ledger."""
from __future__ import annotations

from typing import Any

from . import assignments, model
from .model import Slate


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _checks(evidence: dict[str, Any], problems: list[str]) -> list[dict[str, Any]]:
    results, checks = evidence.get("results", {}), evidence.get("checks", [])
    if not isinstance(results, dict) or any(not _text(key) or not isinstance(row, dict) for key, row in results.items()):
        problems.append("requirements.results must map result IDs to check records")
        results = {}
    if not isinstance(checks, list):
        problems.append("requirements.checks must be a list")
        return []
    output = []
    for row in checks:
        if not isinstance(row, dict):
            problems.append("each requirement check must be an object")
            continue
        if "ref" in row:
            if set(row) != {"quote", "ref"} or not _text(row["ref"]) or row["ref"] not in results:
                problems.append("a shared check needs quote and a known result ref")
                continue
            output.append({**results[row["ref"]], **row})
        else:
            output.append(row)
    unused = set(results) - {row.get("ref") for row in output}
    if unused:
        problems.append("shared results need quoted requirement links: " + ", ".join(sorted(unused)))
    return output


def report(slate: Slate, actor: str | None = None) -> dict[str, Any]:
    basis = slate.requirement_basis
    quotes: list[str] = [row["quote"] for row in basis["rows"]] if basis else []
    checks: dict[str, dict[str, Any]] = {
        row["quote"]: row for row in basis["rows"]
        if row["outcome"] == "pass" and (actor is None or row.get("reader") == actor)
    } if basis and slate.review_scope == "patch" else {}
    affected: set[str] | None = None
    complete = False
    comparison = None
    authors = set()
    for event in slate.events:
        if event["event"] != "review-check":
            continue
        evidence = event.get("requirements", {})
        resolved = _checks(evidence, [])
        if "affected" in evidence:
            affected = (affected or set()) | set(evidence["affected"])
            checks = {quote: row for quote, row in checks.items()
                      if quote not in affected or row.get("checked_pass") == slate.review_pass}
        audit = evidence.get("comparison")
        if audit:
            comparison = {**audit, "reader": event["as"], "quotes": list(quotes)}
        if resolved or evidence.get("quotes"):
            authors.add(event["as"])
        for quote in [*evidence.get("quotes", []), *(row["quote"] for row in resolved), *(audit or {}).get("missing", [])]:
            if quote not in quotes:
                quotes.append(quote)
        for row in resolved if actor is None or event["as"] == actor else []:
            checks[row["quote"]] = {**row, "reader": event["as"], "seq": event["seq"], "checked_pass": slate.review_pass or 1}
        complete = complete or evidence.get("complete", False)
    rows = [checks.get(quote, {"quote": quote, "outcome": "open"}) for quote in quotes]
    compared = bool(comparison and comparison["reader"] not in authors and set(comparison["quotes"]) == set(quotes)
                    and not comparison["missing"])
    return {"request": slate.request, "inventory_complete": complete, "inventory_compared": compared, "rows": rows,
            **({"affected": sorted(affected) if affected is not None else None} if slate.review_scope == "patch" else {}),
            **({"comparison": comparison} if comparison and actor is None else {}),
            **({"previous": basis} if basis and actor is None else {}),
            **{name: sum(row["outcome"] == outcome for row in rows)
               for name, outcome in (("passed", "pass"), ("failed", "fail"), ("unchecked", "unchecked"), ("open", "open"))}}


def summary(coverage: dict[str, Any]) -> dict[str, Any]:
    return {name: coverage[name] for name in
            ("inventory_complete", "inventory_compared", "passed", "failed", "unchecked", "open")}


def lines(coverage: dict[str, Any] | None) -> list[str]:
    if coverage is None:
        return []
    output = [f"REQUIREMENTS passed={coverage['passed']} failed={coverage['failed']} unchecked={coverage['unchecked']} open={coverage['open']}"]
    if "read" in coverage:
        output.append(f"READ: {coverage['read']}")
    if not coverage["inventory_complete"]:
        output.append("REQUIREMENTS inventory incomplete; compare every requirement against the original request")
    for row in coverage.get("rows", []):
        text = f"REQUIREMENT {row['outcome']}: {row['quote']}"
        if row.get("check"):
            text += f"; check={row['check']}; result={row['result']}"
        if row.get("checked_pass"):
            text += f"; last checked in pass {row['checked_pass']}"
        if row.get("unavailable"):
            missing = row["unavailable"]
            text += f"; unavailable={missing['mechanism']}: {missing['diagnostic']}"
        elif row["outcome"] == "open":
            text += "; reason=no executed check in this view"
        output.append(text)
    return output


def problems(slate: Slate) -> list[str]:
    if not slate.request:
        return []
    current = report(slate)
    found = []
    if slate.review_scope == "patch" and current["affected"] is None:
        found.append("patch review needs the finder's affected quotes after reading the patch; use [] when none")
    if not current["inventory_complete"]:
        found.append("original requirement inventory needs independent completion against the raw request")
    if not current["inventory_compared"]:
        found.append("another existing reader must compare the inventory against the raw request through review-check")
    found.extend(f"requirement has no executed check: {row['quote']}" for row in current["rows"] if row["outcome"] == "open")
    from . import protocol
    dispositions = {row.claim.id: row.result for row in protocol.compute_cutoff(slate)}
    found.extend(f"failed requirement remains open: {row['quote']}" for row in current["rows"]
                 if row["outcome"] == "fail" and dispositions.get(row.get("claim")) not in {"finding", "fix-now", "fixed"})
    return found


def audit_due(slate: Slate, actor: str, current: dict[str, Any] | None) -> bool:
    if current is None:
        return False
    authors = {event["as"] for event in slate.events if event["event"] == "review-check"
               and (event.get("requirements", {}).get("checks") or event.get("requirements", {}).get("quotes"))}
    reader = next((seat for seat, role in assignments.workers(slate).items()
                   if role in {"r1", "r2", model.GAP_HUNTER} and seat not in authors), "r1")
    return actor == reader and current["inventory_complete"] and not current["open"] and not current["inventory_compared"]


def validate(slate: Slate, event: dict[str, Any], problems: list[str]) -> None:
    actor = event["as"]
    role = assignments.workers(slate).get(actor, actor)
    if actor == slate.events[0]["as"] or role not in {"finder", model.GAP_HUNTER, "r1", "r2", "cutter"}:
        problems.append("review-check: an independent review seat must write review evidence")
    if "requirements" not in event and "repairs" not in event:
        problems.append("review-check needs requirements or repairs")
    evidence = event.get("requirements", {})
    if not isinstance(evidence, dict) or set(evidence) - {"quotes", "checks", "results", "complete", "comparison", "affected"}:
        problems.append("requirements must contain quotes, checks, results, or complete")
        return
    if evidence and not slate.request:
        problems.append("requirements need the original request from init --request or --request-file")
    quotes, checks = evidence.get("quotes", []), _checks(evidence, problems)
    if (checks or quotes or "affected" in evidence or event.get("repairs")) and role not in {"finder", model.GAP_HUNTER}:
        problems.append("only independent finders record requirement checks and repair evidence")
    if "comparison" in evidence:
        audit = evidence["comparison"]
        authors = {item["as"] for item in slate.events if item["event"] == "review-check"
                   and (item.get("requirements", {}).get("checks") or item.get("requirements", {}).get("quotes"))}
        if actor in authors or checks or quotes:
            problems.append("inventory comparison needs another existing reader, separate from its inventory writers")
        if (not isinstance(audit, dict) or set(audit) != {"missing", "check", "result"}
                or not isinstance(audit.get("missing"), list) or not all(_text(q) for q in audit["missing"])
                or not all(_text(audit.get(name)) for name in ("check", "result"))):
            problems.append("comparison needs missing quotes, executed check, and result")
        else:
            if any(q not in (slate.request or "") for q in audit["missing"]):
                problems.append("comparison.missing must quote the raw request")
    if "affected" in evidence:
        affected = evidence["affected"]
        if not isinstance(affected, list) or not all(_text(quote) for quote in affected):
            problems.append("requirements.affected must list exact requirement quotes; use [] when none")
        elif unknown := set(affected) - {row["quote"] for row in report(slate)["rows"]}:
            problems.append("requirements.affected names unknown quotes: " + "; ".join(sorted(unknown)))
    if not isinstance(quotes, list) or not all(_text(quote) for quote in quotes):
        problems.append("requirements.quotes must be a list of nonempty quoted requirements")
        quotes = []
    if "complete" in evidence and not isinstance(evidence["complete"], bool):
        problems.append("requirements.complete must be true or false")
    known = {row["quote"] for row in report(slate)["rows"]} | set(quotes)
    seen = set()
    for index, row in enumerate(checks):
        label = f"requirements.checks[{index}]"
        if set(row) - {"quote", "check", "result", "outcome", "claim", "unavailable", "ref"}:
            problems.append(f"{label}: expected quote, check, result, outcome, optional claim and unavailable")
            continue
        quote = row.get("quote")
        if not _text(quote):
            problems.append(f"{label}: quote is required")
            continue
        known.add(quote)
        if quote in seen:
            problems.append(f"{label}: duplicate quote {quote!r}")
        seen.add(quote)
        for field in ("check", "result"):
            if not _text(row.get(field)):
                problems.append(f"{label}: {field} must name the actual check and its result")
        outcome = row.get("outcome")
        if outcome not in ("pass", "fail", "unchecked"):
            problems.append(f"{label}: outcome must be pass, fail, or unchecked")
        if outcome == "fail" and row.get("claim") not in slate.claims:
            problems.append(f"{label}: a failed check needs a known finding in claim")
        unavailable = row.get("unavailable")
        if outcome == "unchecked":
            if (not isinstance(unavailable, dict) or set(unavailable) != {"mechanism", "diagnostic"}
                    or not all(_text(item) for item in unavailable.values())):
                problems.append(f"{label}: unchecked needs unavailable with mechanism and the actual diagnostic")
        elif unavailable is not None:
            problems.append(f"{label}: unavailable is only for unchecked outcomes")
    for quote in sorted(known):
        if slate.request is not None and quote not in slate.request:
            problems.append(f"requirement quote is absent from the raw request: {quote!r}")
    if evidence.get("complete") is True and not known:
        problems.append("a complete inventory needs at least one quoted requirement")
    repairs = event.get("repairs", [])
    if not isinstance(repairs, list):
        problems.append("repairs must be a list")
        return
    for index, row in enumerate(repairs):
        label = f"repairs[{index}]"
        if (not isinstance(row, dict) or set(row) != {"source", "claim", "check", "result", "findings"}
                or not all(_text(row.get(field)) for field in ("source", "claim", "check", "result"))
                or not isinstance(row.get("findings"), dict)):
            problems.append(f"{label}: supply source, claim, check, result, and findings")
            continue
        if not slate.since or row["source"] != slate.since["slate"]:
            problems.append(f"{label}: source must be the prior snapshot slate")
        for cid, relation in row["findings"].items():
            claim = slate.claims.get(cid)
            if (claim is None or not isinstance(relation, dict)
                    or set(relation) != {"relation", "evidence", "finding_text"}
                    or relation.get("relation") not in ("related", "unrelated", "unknown")
                    or not _text(relation.get("evidence")) or relation.get("finding_text") != claim.text):
                problems.append(f"{label}: {cid} needs current finding_text, relation, and independent evidence")


def unrelated(slate: Slate, source: str, claim: str, finding: str) -> bool:
    if slate.review_scope != "full":
        return False
    for event in reversed(slate.events):
        if event["event"] != "review-check":
            continue
        for row in event.get("repairs", []):
            if row["source"] == source and row["claim"] == claim:
                relation = row["findings"].get(finding, {})
                return (relation.get("relation") == "unrelated" and relation.get("evidence")
                        and relation.get("finding_text") == slate.claims[finding].text) is True
    return False
