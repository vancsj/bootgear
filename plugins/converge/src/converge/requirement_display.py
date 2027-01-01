"""Project resolved evidence by check without repeating quote text or private results."""
from __future__ import annotations

from typing import Any


def compact(coverage: dict[str, Any]) -> dict[str, Any]:
    """Number quotes in inventory order and checks by their originating evidence."""
    view = coverage.copy()
    rows = view.pop("rows")
    ids = {row["quote"]: f"Q{i}" for i, row in enumerate(rows, 1)}
    view["quotes"] = list(ids)
    results: dict[str, Any] = {}
    names: dict[tuple[Any, ...], str] = {}
    pending = []
    for row in rows:
        qid = ids[row["quote"]]
        if row["outcome"] == "open":
            pending.append(qid)
            continue
        for item in row.get("evidence") or row.get("failures") or [row]:
            key = tuple(item[k] for k in ("slate", "reader", "checked_pass", "seq", "ref"))
            name = names.setdefault(key, f"C{len(names) + 1}")
            if name not in results:
                results[name] = {k: item[k] for k in ("slate", "reader", "checked_pass", "seq", "ref", "check", "result")}
            check = results[name]
            if item["outcome"] == "pass":
                check.setdefault("pass", []).append(qid)
            elif item["outcome"] == "fail":
                check.setdefault("fail", {})[qid] = item["claim"]
            else:
                check.setdefault("unchecked", {})[qid] = item["unavailable"]
    view["results"] = results
    if pending:
        view["pending"] = pending
    if audit := view.get("comparison"):
        view["comparison"] = {**audit, **{field: [ids[q] for q in audit[field]] for field in ("quotes", "missing")}}
    if view.get("affected") is not None:
        view["affected"] = [ids[q] for q in view["affected"]]
    if previous := view.get("previous"):
        view["previous"] = compact(previous)
    return view


def lines(view: dict[str, Any] | None, *, short: bool = False) -> list[str]:
    if view is None:
        return []
    output = [f"REQUIREMENTS passed={view['passed']} failed={view['failed']} unchecked={view['unchecked']} open={view['open']}"]
    if "read" in view:
        output.append(f"READ: {view['read']}")
    if not short and "inventory" in view:
        output.append(f"INVENTORY {view['inventory']}")
    if not view["inventory_complete"]:
        output.append("REQUIREMENTS inventory incomplete")
    results = view.get("results", {})
    outstanding = set(view.get("pending", []))
    if short:
        for check in results.values():
            outstanding.update(check.get("fail", {}))
            outstanding.update(check.get("unchecked", {}))
    output.extend(f"Q{i} {quote}" for i, quote in enumerate(view.get("quotes", []), 1)
                  if not short or f"Q{i}" in outstanding)
    for name, check in results.items():
        if not short and (check.get("fail") or check.get("unchecked")):
            output.append(f"{name} [{check['reader']} pass {check['checked_pass']}] {check['check']} → {check['result']}")
        if not short and (passed := check.get("pass")):
            output.append(f"{name} [{check['reader']} pass {check['checked_pass']}] → {', '.join(passed)} pass")
        for qid, claim in check.get("fail", {}).items():
            output.append(f"{name} → {qid} fail {claim}")
        for qid, reason in check.get("unchecked", {}).items():
            output.append(f"{name} → {qid} unchecked {reason['mechanism']}: {reason['diagnostic']}")
    if pending := view.get("pending"):
        output.append(f"OPEN {', '.join(pending)}: no executed check in this view")
    return output
