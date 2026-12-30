"""Independent requirement checks and repair relations in the review ledger."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from . import assignments, model
from .model import Slate


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def contains_quote(request: str | None, quote: str) -> bool:
    """Compare text with normal newlines while keeping the bound request bytes intact."""
    return isinstance(request, str) and quote.replace("\r\n", "\n") in request.replace("\r\n", "\n")


def _quotes(values: Any) -> Any:
    if not isinstance(values, list):
        return values
    return [q.replace("\r\n", "\n") if isinstance(q, str) else q for q in values]


def writer(slate: Slate) -> str | None:
    """The finder that owns the first product search pair, independent of request inheritance."""
    return next((owner for (lens, _), owner in assignments.find_owners(slate).items()
                 if lens != model.CLAIM_LENS), None)


def _checks(evidence: dict[str, Any], problems: list[str]) -> list[dict[str, Any]]:
    quotes, results = _quotes(evidence.get("quotes", [])), evidence.get("results", {})
    if not isinstance(quotes, list) or not all(_text(quote) for quote in quotes):
        problems.append("requirements.quotes must list exact nonempty product quotes")
        quotes = []
    if len(set(quotes)) != len(quotes):
        problems.append("requirements.quotes must not repeat a quote")
    if not isinstance(results, dict):
        problems.append("requirements.results must map check IDs to executed check records")
        return []
    index = {f"Q{i}": quote for i, quote in enumerate(quotes, 1)}
    output = []
    seen: dict[str, list[tuple[str, Any]]] = {}
    for ref, result in results.items():
        label = f"requirements.results[{ref}]"
        if not _text(ref) or not isinstance(result, dict):
            problems.append(f"{label}: use a nonempty check ID and a check record")
            continue
        if set(result) - {"check", "result", "pass", "fail", "unchecked"}:
            problems.append(f"{label}: expected check, result, pass, fail or unchecked")
        for name in ("check", "result"):
            if not _text(result.get(name)):
                problems.append(f"{label}: {name} must name the executed check and observed result")
        references = 0
        for outcome in ("pass", "fail", "unchecked"):
            values = result.get(outcome, [] if outcome == "pass" else {})
            if not isinstance(values, list if outcome == "pass" else dict):
                problems.append(f"{label}: {outcome} must be " + ("a list of quote IDs" if outcome == "pass" else "a quote ID mapping"))
                continue
            for identifier in values:
                references += 1
                if not isinstance(identifier, str) or identifier not in index:
                    problems.append(f"{label}: unknown quote ID {identifier!r}")
                    continue
                prior = seen.setdefault(identifier, [])
                claim = values[identifier] if outcome == "fail" and isinstance(values, dict) else None
                if prior and (outcome != "fail" or any(kind != "fail" or previous == claim for kind, previous in prior)):
                    problems.append(f"{label}: duplicate outcome for {identifier}")
                prior.append((outcome, claim))
                row = {"quote": index[identifier], "ref": ref,
                       "check": result.get("check"), "result": result.get("result"), "outcome": outcome}
                if outcome != "pass" and isinstance(values, dict):
                    row["claim" if outcome == "fail" else "unavailable"] = values[identifier]
                output.append(row)
        if not references:
            problems.append(f"{label}: an executed check needs at least one quoted outcome")
    return output


def report(slate: Slate, actor: str | None = None) -> dict[str, Any]:
    basis = slate.requirement_basis
    quotes = dict.fromkeys(row["quote"] for row in basis["rows"]) if basis else {}
    checks: dict[str, dict[str, Any]] = {
        row["quote"]: row for row in basis["rows"]
        if row["outcome"] == "pass" and (actor is None or row.get("reader") == actor)
    } if basis and slate.review_scope == "patch" else {}
    failures: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}
    affected: set[str] | None = None
    complete = False
    comparison = None
    withdrawn = {event["claim"]: event["seq"] for event in slate.events
                 if event["event"] == "reply" and event.get("stance") == "withdraw"}
    peer_withdrawals: dict[str, int] = {}
    selected = writer(slate)
    for event in slate.events:
        if event["event"] != "review-check":
            continue
        evidence = event.get("requirements", {})
        resolved = _checks(evidence, [])
        for row in resolved:
            if row["outcome"] == "fail" and event["as"] != selected and row["claim"] in withdrawn:
                peer_withdrawals[row["quote"]] = max(peer_withdrawals.get(row["quote"], 0), withdrawn[row["claim"]])
        if "affected" in evidence:
            affected = (affected or set()) | set(_quotes(evidence["affected"]))
            checks = {key: row for key, row in checks.items()
                      if row["quote"] not in affected or row.get("checked_pass") == slate.review_pass}
        audit = evidence.get("comparison")
        if audit:
            comparison = {**audit, "missing": _quotes(audit["missing"]), "reader": event["as"], "quotes": list(quotes)}
        quotes.update(dict.fromkeys(_quotes(evidence.get("quotes", []))))
        if audit:
            quotes.update(dict.fromkeys(_quotes(audit["missing"])))
        for row in resolved if actor is None or event["as"] == actor else []:
            reader, quote = event["as"], row["quote"]
            current = {**row, "slate": slate.slate_id, "reader": reader, "seq": event["seq"],
                       "checked_pass": slate.review_pass or 1}
            if row["outcome"] == "fail":
                links = failures.setdefault(quote, {})
                key = (reader, row["claim"])
                links.pop(key, None)
                links[key] = current
                if checks.get(quote, {}).get("reader") == reader:
                    del checks[quote]
            else:
                # Only the writer can recheck a pass. A peer's failure survives that recheck.
                checks[quote] = current
                if row["outcome"] == "pass" and quote in failures:
                    failures[quote] = {k: v for k, v in failures[quote].items() if k[0] != reader}
        complete = complete or evidence.get("complete", False)
    rows = []
    for quote in quotes:
        retained = [link for link in failures.get(quote, {}).values() if link["claim"] not in withdrawn]
        if retained:
            row = {**retained[-1], "failures": retained}
            if quote in checks:
                row["evidence"] = [*retained, checks[quote]]
            rows.append(row)
        else:
            checked = checks.get(quote)
            latest_withdrawal = peer_withdrawals.get(quote, 0)
            if latest_withdrawal and (not checked or checked["outcome"] not in {"pass", "unchecked"}
                                      or checked["slate"] != slate.slate_id or checked["seq"] <= latest_withdrawal):
                checked = None
            rows.append(checked or {"quote": quote, "outcome": "open"})
    compared = bool(comparison and comparison["reader"] == "r1" and set(comparison["quotes"]) == set(quotes)
                    and not comparison["missing"])
    return {"request": slate.request, "inventory": hashlib.sha256(json.dumps(list(quotes), ensure_ascii=False).encode()).hexdigest(),
            "inventory_complete": complete, "inventory_compared": compared, "rows": rows,
            **({"affected": sorted(affected) if affected is not None else None} if slate.review_scope == "patch" else {}),
            **({"comparison": comparison} if comparison and actor is None else {}),
            **({"previous": basis} if basis and actor is None else {}),
            **{name: sum(row["outcome"] == outcome for row in rows)
               for name, outcome in (("passed", "pass"), ("failed", "fail"), ("unchecked", "unchecked"), ("open", "open"))}}


def summary(coverage: dict[str, Any]) -> dict[str, Any]:
    return {name: coverage[name] for name in
            ("inventory_complete", "inventory_compared", "passed", "failed", "unchecked", "open")}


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
    found.extend(f"failed requirement remains open: {failure['quote']} ({failure['claim']})"
                 for row in current["rows"] for failure in row.get("failures", [row])
                 if failure["outcome"] == "fail" and dispositions.get(failure.get("claim")) not in {"finding", "fix-now", "fixed", "follow-up"})
    return found


def audit_due(slate: Slate, actor: str, current: dict[str, Any] | None) -> bool:
    if current is None:
        return False
    return actor == "r1" and current["inventory_complete"] and not current["open"] and not current["inventory_compared"]


def validate(slate: Slate, event: dict[str, Any], problems: list[str]) -> None:
    actor = event["as"]
    role = assignments.workers(slate).get(actor, actor)
    if actor == slate.events[0]["as"] or role not in {"finder", model.GAP_HUNTER, "r1", "r2", "cutter"}:
        problems.append("review-check: an independent review seat must write review evidence")
    if "requirements" not in event and "repairs" not in event:
        problems.append("review-check needs requirements or repairs")
    evidence = event.get("requirements", {})
    if not isinstance(evidence, dict) or set(evidence) - {"quotes", "results", "complete", "comparison", "affected"}:
        problems.append("requirements must contain quotes, results, complete, comparison or affected")
        return
    if evidence and not slate.request:
        problems.append("requirements need the original request from init --request or --request-file")
    checks = _checks(evidence, problems)
    quotes = _quotes(evidence.get("quotes", []))
    if not isinstance(quotes, list) or not all(_text(quote) for quote in quotes):
        quotes = []
    selected = writer(slate)
    current = report(slate)
    if (checks or quotes or "complete" in evidence or "affected" in evidence or event.get("repairs")) and role not in {"finder", model.GAP_HUNTER}:
        problems.append("only independent finders record requirement checks and repair evidence")
    if evidence and "comparison" not in evidence and selected is None:
        problems.append("product evidence needs a finder with a product filing lens")
    if actor != selected and "comparison" not in evidence:
        if "complete" in evidence or "affected" in evidence or any(row["outcome"] != "fail" for row in checks):
            problems.append("only the product writer records passes, unchecked checks, completeness or affected quotes")
        if set(quotes) - {row["quote"] for row in checks}:
            problems.append("other finders attach quotes only through their own failed findings")
    if "comparison" in evidence:
        audit = evidence["comparison"]
        if actor != "r1" or set(evidence) != {"comparison"}:
            problems.append("inventory comparison belongs only to r1, separate from product evidence")
        if not current["inventory_complete"]:
            problems.append("inventory comparison needs the writer's completed inventory first")
        if (not isinstance(audit, dict) or set(audit) - {"missing", "check", "result", "inventory"}
                or not isinstance(audit.get("missing"), list) or not all(_text(q) for q in audit["missing"])
                or not all(_text(audit.get(name)) for name in ("check", "result"))):
            problems.append("comparison needs missing quotes, executed check, and result")
        else:
            if "inventory" in audit and audit["inventory"] != current["inventory"]:
                problems.append("comparison inventory is stale; read review-check --show again")
            if any(not contains_quote(slate.request, q) for q in audit["missing"]):
                problems.append("comparison.missing must quote the raw request")
    known = {row["quote"] for row in current["rows"]} | set(quotes)
    if "affected" in evidence:
        affected = _quotes(evidence["affected"])
        if not isinstance(affected, list) or not all(_text(quote) for quote in affected):
            problems.append("requirements.affected must list exact requirement quotes; use [] when none")
        elif unknown := set(affected) - known:
            problems.append("requirements.affected names unknown quotes: " + "; ".join(sorted(unknown)))
    if "complete" in evidence and not isinstance(evidence["complete"], bool):
        problems.append("requirements.complete must be true or false")
    for row in checks:
        label = f"requirements.results[{row['ref']}]"
        outcome = row.get("outcome")
        if outcome == "fail":
            reference = row.get("claim")
            claim = slate.claims.get(reference) if isinstance(reference, str) else None
            if claim is None or claim.is_assertion:
                problems.append(f"{label}: a failed check needs a known product finding")
            elif actor != selected and claim.finder != actor:
                problems.append(f"{label}: other finders link only their own findings")
        unavailable = row.get("unavailable")
        if outcome == "unchecked":
            if (not isinstance(unavailable, dict) or set(unavailable) != {"mechanism", "diagnostic"}
                    or not all(_text(item) for item in unavailable.values())):
                problems.append(f"{label}: unchecked needs unavailable with mechanism and the actual diagnostic")
        elif unavailable is not None:
            problems.append(f"{label}: unavailable is only for unchecked outcomes")
    for quote in sorted(known):
        if slate.request is not None and not contains_quote(slate.request, quote):
            problems.append(f"requirement quote is absent from the raw request: {quote!r}")
    if evidence.get("complete") is True and "quotes" not in evidence and not known and not current["inventory_complete"]:
        problems.append("an empty inventory needs an explicit quotes list before completeness")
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
