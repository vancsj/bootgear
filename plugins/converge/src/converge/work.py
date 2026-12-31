"""Role work and editable actions derived from the validated slate."""
from __future__ import annotations

import copy
from typing import Any

from bootgear_cli.clikit import gear_command

from . import (
    assignments,
    decisions,
    finder_routing,
    ledger,
    model,
    native_profiles,
    protocol,
    protocol_event_checks,
    render,
    requirement_display,
    review_evidence,
    seats,
)
from .model import Claim, Slate

ACTION_KINDS = tuple(kind for kind in model.EVENTS if kind not in ("init", "fix-check"))
META = {"slate", "source_seq", "role", "seat", "action", "context"}
CONFLICT_RULE = ("Apply settled decisions. To reopen one, cite it and give new grounds. "
                 "Use a new request quote, a factual error, security risk or data loss. Check deviations separately.")
COMPUTED = {"event", "as", "seq", "ts", "id", "results", "evidence_sha256", "exact_basis"}


def seat(slate: Slate, actor: str, requested: str | None = None) -> str:
    routed = (slate.finder_plan is not None and (requested == "finder" or actor == "finder")) or actor in native_profiles.profiles(slate)
    if assignments.parallel(slate) or routed:
        assigned = assignments.workers(slate).get(actor)
        if assigned is not None:
            if requested not in (None, assigned):
                raise ledger.LedgerError([f"work: {actor} belongs to seat {assigned}"])
            return assigned
        if requested in model.WORKER_SEATS or actor in model.WORKER_SEATS:
            raise ledger.LedgerError([f"work: {actor} has no configured worker assignment"])
    if requested in finder_routing.NATIVE_SEATS and actor != requested and requested in native_profiles.profiles(slate):
        raise ledger.LedgerError([f"work: {requested} belongs to native identity {requested}"])
    if requested is not None:
        return requested
    if actor == slate.events[0]["as"]:
        return "main"
    for role, agent in protocol.role_agents(slate).items():
        if actor == agent:
            return role
    for claim in slate.claims.values():
        if actor == claim.finder:
            return protocol.finder_role(claim)
        if actor in claim.state.cutters:
            return "cutter"
    if actor in seats.SEATS:
        return actor
    raise ledger.LedgerError([(f"work: no saved seat for {actor!r}; supply --role "
                              f"from {', '.join(seats.SEATS)}")])


def _check(angle: str) -> dict[str, str]:
    return {"angle": angle, "tell": "", "evidence": "", "searches": "", "positive_control": ""}


def _grouped_check() -> dict[str, Any]:
    return {"angles": [], "tell": "", "evidence": "", "searches": "", "positive_control": ""}


def _claim(slate: Slate, claim: Claim, row: dict[str, Any]) -> dict[str, Any]:
    item = {"kind": decisions.kind(claim), "truth_target": decisions.target(claim),
            "reviewers": {"fixed": assignments.claim_owner(slate, claim, "r1"),
                          "fresh_eye": assignments.claim_owner(slate, claim, protocol.fresh_eye_role(slate))},
            "id": claim.id, "claim": claim.text, "loc": claim.loc, "trigger": claim.trigger,
            "evidence": claim.evidence, "tier": claim.tier, "lens": claim.lens,
            "status": claim.state.status,
            **{key: value for key, value in row.items() if key != "claim"}}
    batch = row.get("batch")
    if batch is not None:
        item.update(attacks=claim.state.attacks.get(batch, []),
                    replies=claim.state.replies.get(batch, []),
                    verdicts=claim.state.verdicts.get(batch, []))
    elif row["action"] == "cut-after":
        attacks = [check for checks in claim.state.attacks.values() for check in checks
                   if check["outcome"] == "refuted"]
        batches = {check["batch"] for check in attacks}
        item["attacks"] = sorted(attacks, key=lambda event: event["seq"])
        for field in ("replies", "verdicts"):
            responses = getattr(claim.state, field)
            item[field] = sorted((event for batch in batches for event in responses.get(batch, [])),
                                 key=lambda event: event["seq"])
    if row["action"] in ("cut-before", "cut-after", "accept"):
        item["cuts"] = {when: {"rounds": list(track.rounds.values()), "pending": track.pending,
                               "accepted": track.accepted,
                               **({"rebuttals": list(track.rebuttals)}
                                  if row["action"] == f"cut-{when}" and track.rebuttals else {})}
                        for when, track in claim.state.cuts.items() if track.rounds}
    return item


def _assignment(slate: Slate, actor: str, role: str,
                find_owners: dict[tuple[str, str], str]) -> dict[str, Any]:
    fixed = []
    fresh_eye = []
    if role in ("r1", "r2"):
        for claim in slate.claims.values():
            if assignments.claim_owner(slate, claim, role) != actor:
                continue
            if role == "r1":
                fixed.append(claim.id)
            if protocol.fresh_eye_role(slate) == role:
                fresh_eye.append(claim.id)
    return {"find": [list(pair) for pair, owner in find_owners.items() if owner == actor],
            "fixed": fixed, "fresh_eye": fresh_eye,
            "gap_hunt": actor == model.GAP_HUNTER and assignments.needs_gap_hunt(slate)}


def _workers(slate: Slate, phase: str, plan: list[list[dict[str, Any]]],
             find_owners: dict[tuple[str, str], str]) -> list[dict[str, Any]]:
    ready = {row.get("agent", "cutter" if row["agent_role"] == "cutter" else None)
             for chunk in plan for row in chunk}
    if not assignments.parallel(slate):
        ready.update(row["agent_role"] for chunk in plan for row in chunk)
    if phase == "find":
        ready.update(find_owners[lens, angle] for lens, coverage in render.coverage(slate).items()
                     for angle in coverage.missing)
    if phase == "gap-hunt":
        ready.add(model.GAP_HUNTER)
    result = []
    profiles = native_profiles.profiles(slate)
    for actor, role in {**assignments.workers(slate), **({"cutter": "cutter"} if "cutter" in profiles else {})}.items():
        scope = _assignment(slate, actor, role, find_owners)
        if any(scope.values()) or actor in profiles:
            row = {"id": actor, "seat": role, "mechanism": slate.mechanism(role),
                   "ready": actor in ready, "assignment": scope}
            if actor in profiles:
                row["profile"] = profiles[actor]
            result.append(row)
    return result


def _worker_pending(slate: Slate, actor: str, phase: str, scope: dict[str, Any]) -> bool:
    if scope["gap_hunt"] and not slate.gap_hunt_done:
        return True
    if any(claim.finder == actor and protocol.claim_phase(slate, claim) is not None
           for claim in slate.claims.values() if claim.live):
        return True
    if phase in ("find", "gap-hunt", "escalate", "cut-before"):
        return bool(scope["fixed"] or scope["fresh_eye"])
    unverified = protocol.unverified_ids(slate)
    fixed_batches = range(1, len(protocol.table_batches(slate)) + 1)
    for claim in slate.live_claims():
        if claim.id in unverified:
            continue
        if claim.id in scope["fixed"] and any(
            protocol.batch_state(slate, claim, batch) != "done" for batch in fixed_batches
        ):
            return True
        if claim.id in scope["fresh_eye"] and protocol.batch_state(
            slate, claim, protocol.FRESH_EYE
        ) != "done":
            return True
    return False


def _waiting_replies(slate: Slate, actor: str, role: str,
                     plan: list[list[dict[str, Any]]]) -> list[str]:
    claims = []
    for chunk in plan:
        for row in chunk:
            if row["action"] != "reply":
                continue
            claim = slate.claims[row["claim"]]
            refuter = protocol.fresh_eye_role(slate) if row["batch"] == protocol.FRESH_EYE else "r1"
            if role == refuter and assignments.claim_owner(slate, claim, role) == actor:
                claims.append(claim.id)
    return claims


def package(slate: Slate, actor: str, role_host: str,
            requested: str | None = None) -> dict[str, Any]:
    role = seat(slate, actor, requested)
    product_writer = review_evidence.writer(slate)
    if role == "main" and actor != slate.events[0]["as"]:
        raise ledger.LedgerError([f"work: main is {slate.events[0]['as']}; use that --as value"])
    parallel = assignments.parallel(slate)
    routed = slate.finder_plan is not None
    bound = None if parallel else protocol.role_agents(slate).get(role)
    if bound is not None and bound != actor:
        raise ledger.LedgerError([f"work: {role} is {bound}; use that --as value"])
    phase = protocol.slate_phase(slate)
    profiles = native_profiles.profiles(slate)
    find_owners = assignments.find_owners(slate) if parallel or routed or profiles else {}
    plan = protocol.batch_plan(slate)
    actions: list[dict[str, Any]] = []
    definitions: set[tuple[str, str]] = set()
    items: list[dict[str, Any]] = []

    def add(kind: str, fields: dict[str, Any], required: list[str] | None = None,
            conditions: list[str] | None = None, context: dict[str, Any] | None = None) -> None:
        value = {"slate": slate.slate_id, "source_seq": len(slate.events), "role": actor,
                 "seat": role, "action": kind,
                 "context": (context or {}) if kind == "review-check" else {"phase": phase, **(context or {})},
                 **fields}
        description = decisions.describe(slate.claims[fields["claim"]], value) if fields.get("claim") in slate.claims else {}
        formats: dict[str, Any] = {
            "file": {"loc": "path:line or path:start-end; separate ranges with ',' and files with ';'; example a.py:1-5,9;b.py:3",
                     "rule": "optional documented rule ID",
                     "guidance": "File real faults even when rare. The cutoff decides repair. "
                         "Give the trigger and evidence. Cite documented rule violations with rule. "
                         "Report wording only when it causes a wrong action. Use searches and positive controls for every search angle."},
            "find-run": {"result": "none, or a list of claim IDs; actions[N] uses a zero-based submitted position, not at"},
            "angle-na": {"angles": "for attack, a nonempty list of owed fixed IDs instead of angle; one reason per claim"},
            "review-check": {"requirements": {"comparison": {
                "inventory": "<ID from requirements.inventory>",
                "missing": ["<missing raw quote; use [] when none>"],
                "check": "<executed inventory comparison>", "result": "<actual result>"}}},
            "cut": {"patch": "unified diff with --- a/path, +++ b/path, and @@ hunk headers",
                    "size": {"wrong-output": ["many", "one", "rare"], "other impacts": ["many", "one"],
                             "basis": "affected-count"},
                    "rate": "integer count backed by the rate evaluate angle; required when rate appears in required",
                    "evidence": "object using evidence_keys_by_claim[claim]; each value holds source evidence",
                    "choice": "Rare wrong-output needs no repair choice or patch. Otherwise, an after cut needs choice when policies[lens].choice_if matches. Choice is also required when patch_limits.enabled and difficulty is cross-cutting or redesign."},
        }.get(kind, {})
        if kind == "file" and fields.get("origin") == "gap-hunt":
            formats["angle"] = ("For conflicting requests use request-against-itself. Quote both statements and their shared input. "
                                "Otherwise choose a short angle name.")
        if kind == "file" and "requirement" in fields:
            formats["requirement"] = "only this extra file-only product action needs the exact failed quote linked in the same batch"
        if kind == "review-check" and "comparison" not in fields.get("requirements", {}):
            formats = {"requirements": {"quotes": "exact product quotes, indexed locally as Q1, Q2, ...",
                       "results": "check ID -> check, result, pass:[Q1], fail:{Q2:actions[N]}, unchecked:{Q3:{mechanism,diagnostic}}"}}
            if actor != product_writer:
                formats["requirements"]["results"] = "check ID -> check, result, fail:{Q1:actions[N]}; link only your own product findings"
        choices = {name: list(model.FIELD_ENUMS[name]) for name in fields
                   if name in model.FIELD_ENUMS and name != "size"} if kind == "cut" else {}
        if kind == "cut" and "exact" in fields:
            choices["exact"] = ["yes", "no"]
            formats["exact"] = (
                "Does any failed quote alone state the result for this case? "
                "yes: the quoted text by itself names the case or its rule, and the code breaks it. "
                "no: the text states only a general aim, a list heading, a place to change, or asks for tests; "
                "the exact right result needs an inference or a decision.")
        if kind == "cut" and "difficulty" in fields:
            choices["difficulty"] = list(model.DIFFICULTY)
        actions.append({"input": value, "required": required or [], "conditions": conditions or [],
                        "formats": formats, "choices": choices, **description})

    if phase == "find" and role == "finder":
        for lens, coverage in render.coverage(slate).items():
            for angle in coverage.missing:
                if (parallel or routed) and find_owners[lens, angle] != actor:
                    continue
                definitions.add(("find", angle))
                items.append({"lens": lens, "angle": angle, "action": "find"})
                add("file", {"lens": lens, "angle": angle, "origin": "lens", "rule": "", "loc": "",
                             "claim": "", "trigger": "", "evidence": "", "tier": ""},
                    ["loc", "claim", "trigger", "evidence", "tier"],
                    ["tier: reproduced, traced, or inferred; file each supported claim",
                     *(["lens claims: file one artifact assertion per claim, up to caps.claims"]
                       if lens == model.CLAIM_LENS else [])])
                add("find-run", {"lens": lens, "angle": angle, "tell": "", "searches": "",
                                 "positive_control": "", "result": ""},
                    ["tell", "searches", "positive_control", "result"])
                add("angle-na", {"phase": "find", "lens": lens, "angle": angle, "reason": ""},
                    ["reason"], ["use only when the angle's tell does not apply"])

        if slate.request and actor == product_writer and any(row["input"]["action"] == "find-run" for row in actions):
            for (lens, angle), owner in assignments.find_owners(slate).items():
                if lens == model.CLAIM_LENS or owner == actor:
                    continue
                definitions.add(("find", angle))
                add("file", {"lens": lens, "angle": angle, "origin": "lens", "requirement": "", "rule": "",
                             "loc": "", "claim": "", "trigger": "", "evidence": "", "tier": ""},
                    ["requirement", "loc", "claim", "trigger", "evidence", "tier"],
                    ["file only a failed product requirement linked in this batch; peer search coverage stays with its owner"],
                    context={"product_failure": True})

    if actor == model.GAP_HUNTER and phase == "gap-hunt":
        # Only these fields: the gap hunter reads the source itself, not another seat's evidence.
        filed = [{"id": claim.id, "lens": claim.lens, "loc": claim.loc, "claim": claim.text}
                 for claim in slate.claims.values()]
        items.append({"action": "gap-hunt", "filed": filed, "lenses": slate.lenses,
                      "missing_test_cap": model.GAP_TEST_CLAIMS,
                      "test_lens": model.CLAIM_LENS if slate.mode == "claim" else model.TEST_LENS})
        definitions.update(("find", angle["id"]) for angle in slate.angles if angle["tag"] == "find")
        add("file", {"origin": "gap-hunt", "lens": "", "angle": "", "rule": "", "loc": "", "claim": "",
                     "trigger": "", "evidence": "", "tier": ""},
            ["lens", "angle", "loc", "claim", "trigger", "evidence", "tier"])
        if not slate.coordinated:
            add("gap-hunt-done", {}, conditions=["record after gap hunt, including with zero claims"])

    if slate.request and role in {"finder", model.GAP_HUNTER} and any(row["input"]["action"] == "file" for row in actions):
        add("review-check", {"requirements": {"quotes": [], "results": {}}}, ["requirements"],
            ["optional product checks; fail claim may refer to a file action with actions[N]"])

    own_chunks = [chunk for chunk in plan if any(
        row["agent_role"] == role and row.get("agent", actor) == actor for row in chunk)]
    if phase == "attack":
        own_chunks = own_chunks[:1]
    for chunk in own_chunks:
        for row in chunk:
            if row["agent_role"] != role or row.get("agent", actor) != actor:
                continue
            claim = slate.claims[row["claim"]]
            if row["action"] in ("cut-before", "cut-after", "attack", "verdict"):
                problems: list[str] = []
                ledger.roles(slate, claim, actor, "cut" if role == "cutter" else "attack", problems)
                if role in ("r1", "r2"):
                    protocol_event_checks._refuter_role(slate, claim, actor, row["batch"], "attack", problems)
                if problems:
                    continue
            if role in ("finder", model.GAP_HUNTER) and row["action"] in ("escalate", "accept", "reply") \
                    and claim.finder != actor:
                continue
            items.append(_claim(slate, claim, row))
            kind, batch = row["action"], row["batch"]
            base = {"claim": claim.id}
            if batch is not None:
                base["batch"] = batch
            if kind == "escalate":
                add("escalate", base, conditions=["no widening: submit this action without wider or evidence"])
                if not claim.is_assertion:
                    add("escalate", {**base, "wider": "", "evidence": ""}, ["wider", "evidence"],
                        ["widening needs a concrete route in evidence"])
            elif kind == "attack":
                definitions.update(("attack", name) for name in row["angles"])
                conditions = [("One check is one real observation in the sources. Name every angle that this "
                               "observation answers. Never repeat the same observation in two checks. Make another "
                               "check when an angle needs another observation.")]
                if batch == protocol.FRESH_EYE:
                    conditions.append("Each angle counts toward caps.fresh_eye. The cap closes the batch. "
                                      "Set last=true per claim to close below the cap. Use checks=[] to close saved checks.")
                add("no-refutation", {**base, "checks": [_grouped_check()]},
                    ["checks[].angles", "checks[].tell", "checks[].evidence", "checks[].searches",
                     "checks[].positive_control"], conditions)
                add("attack", {**base, **_check("")}, list(protocol_event_checks.CHECK_FIELDS),
                    ["Use attack only for a check that refutes the claim. Otherwise use no-refutation. Fresh-eye permits last=true."])
                if batch != protocol.FRESH_EYE:
                    add("angle-na", {"phase": "attack", "claim": claim.id, "angle": "",
                                     "reason": ""}, ["reason"],
                        ["choose one angle from the current item; or omit angle and supply angles as a list of owed IDs",
                         "one reason can cover multiple named exclusions on this claim",
                         "check absent triggers against the source",
                         "at least one fixed angle needs an evidence check before all other angles can be excluded"])
            elif kind == "reply":
                assert batch is not None
                context = {"reply_stage": protocol.batch_state(slate, claim, batch)}
                add("reply", {**base, "stance": "rebut", "evidence": ""}, ["evidence"],
                    ["reply to your own claim with new evidence or withdraw; text may clarify the claim"], context=context)
                add("reply", {**base, "stance": "withdraw"}, context=context)
            elif kind == "verdict":
                add("verdict", {**base, "verdict": "accept-reply"})
                add("verdict", {**base, "verdict": "reject-reply", "evidence": ""}, ["evidence"])
            else:
                when = kind.removeprefix("cut-") if kind.startswith("cut-") else phase.removeprefix("cut-")
                track = claim.state.cuts[when]
                context = {"claim": claim.id, "when": when, "round": track.round}
                if kind == "accept":
                    add("accept", {**base, "when": when, "round": track.round}, context=context)
                    add("rebut", {**base, "when": when, "evidence": ""}, ["evidence"],
                        ["accept your rating or rebut it with evidence"], context=context)
                else:
                    fields = [field for field in model.CUT_FIELDS if field != "rate" or slate.counts_rate(claim.lens)]
                    if when == "after":
                        fields.extend(model.AFTER_FIELDS)
                    evaluate = [angle for angle in slate.angles if angle["tag"] == "evaluate"
                                and angle.get("field") in fields and angle.get("lens") in (None, claim.lens)]
                    definitions.update(("evaluate", angle["id"]) for angle in evaluate)
                    if basis := protocol.exact_basis(slate, claim, when):
                        context["exact_basis"] = basis
                        items[-1]["failed_quotes"] = basis[1:]
                        fields.append("exact")
                    values = {field: "" for field in fields}
                    if when == "after":
                        values.update(patch="", callers="", migration="", choice="")
                    add("cut", {**base, "when": when, "round": track.round + 1, **values,
                                "evidence": {angle["id"]: "" for angle in evaluate}},
                        [*fields, "evidence"],
                        ["after: difficulty is required; choice is required when policy needs a decision",
                         "artifact trivial/local: supply patch, callers=none, migration=none",
                         "implementation: supply callers and migration; patch is optional",
                         "blank optional keys are omitted; callers: none or changed; migration: none or needed"], context=context)

    if role == "main":
        items.extend({"action": "dispatch", **row} for chunk in protocol.batch_plan(slate) for row in chunk)
        if phase == "cutoff":
            add("cutoff", {})

    inventory = review_evidence.report(slate) if slate.request else None
    compare_inventory = review_evidence.audit_due(slate, actor, inventory)
    if inventory and compare_inventory:
        add("review-check", {"requirements": {"comparison": {
            "inventory": inventory["inventory"],
            "missing": ["<exact missing quote; use [] when none>"], "check": "", "result": ""}}}, ["requirements"],
            context={"inventory": [row["quote"] for row in inventory["rows"]]})
    state = "ready" if actions else "complete" if phase == "done" else "waiting"
    result: dict[str, Any] = {
            "slate": slate.slate_id, "source_seq": len(slate.events), "role": actor, "seat": role,
            "role_host": role_host, "phase": phase, "state": state, "items": items,
            "definitions": [copy.deepcopy(angle) for angle in slate.angles
                            if (angle["tag"], angle["id"]) in definitions],
            "difficulty_basis": slate.config["cutoff"]["difficulty_basis"],
            "caps": slate.config["caps"], "steps": slate.config["steps"],
            "policies": {claim.lens or "default": slate.lens_policy(claim.lens)
                         for claim in slate.claims.values()
                         if role in ("main", "cutter")},
            "patch_limits": slate.config["cutoff"]["cheap"] if role == "cutter" else None,
            "actions": actions}
    if "review_context" in slate.events[0]:
        result["review_context"] = slate.events[0]["review_context"]
    if role == "cutter" and role_host in {"codex", "pi"} and actor not in profiles:
        result["model_rule"] = native_profiles.CUTTER_MODEL_RULE
    if parallel or routed and role in ("main", "finder") or actor in profiles or profiles and role == "main":
        if role == "main":
            result["workers"] = _workers(slate, phase, plan, find_owners)
            if slate.finder_plan is not None:
                result["unused_finder_lenses"] = slate.finder_plan.unused_lenses
        elif role in model.WORKER_SEATS:
            scope = _assignment(slate, actor, role, find_owners)
            result["assignment"] = scope
            if state == "waiting":
                if not _worker_pending(slate, actor, phase, scope):
                    result["state"] = "complete"
                else:
                    result["waiting_for_reply"] = _waiting_replies(slate, actor, role, plan)
    if slate.correction is not None:
        result["correction"] = slate.correction
    if result.get("review_context", {}).get("conflicts"):
        result["conflict_rule"] = CONFLICT_RULE
        if role in {"r1", "r2"}:
            result["conflict_rule"] += " Refute repeats without the decision reference and new grounds."
    write_inventory = False
    if inventory:
        report = inventory if role == "main" else review_evidence.report(slate, actor)
        needs_inventory = actor == product_writer and (
            not inventory["inventory_complete"] or inventory["open"] > 0
            or (slate.review_scope == "patch" and inventory["affected"] is None))
        write_inventory = needs_inventory and phase == "find"
        result["requirements"] = requirement_display.compact(report) if write_inventory or compare_inventory else review_evidence.summary(report)
        result["requirements"]["read"] = gear_command("converge", "converge", host=role_host) + " review-check --show"
        if role != "main" and slate.coordinated:
            result["requirements"].pop("request", None)
        if needs_inventory and not write_inventory:
            result["requirements"]["rule"] = "Read the inventory and complete outstanding checks with review-check --input before finishing."
    if write_inventory or compare_inventory:
        requirements = result["requirements"]
        requirements["record"] = gear_command("converge", "converge", host=role_host) + " review-check --input <evidence.json>"
        if compare_inventory:
            requirements["template"] = {"requirements": {"comparison": {
                "inventory": requirements["inventory"],
                "missing": ["<missing raw quote; use [] when none>"], "check": "<executed check>", "result": "<actual result>"}}}
        else:
            requirements["template"] = {"requirements": {"complete": True, "quotes": ["<exact product quote>"],
                "results": {"C1": {"check": "<executed check>", "result": "<observed result>", "pass": ["Q1"]}}}}
            if slate.review_scope == "patch":
                requirements["template"]["requirements"]["affected"] = ["<quotes touched by the patch; use [] when none>"]
    if slate.review_scope:
        result["review"] = {"scope": slate.review_scope, "base": slate.review_base,
                            "diff": model.delta_command(slate),
                            **({"previous": slate.since} if role in {"main", "finder"} else {})}
    if actor in profiles:
        result["profile"] = profiles[actor]
    return result


def event(slate: Slate, value: dict[str, Any], actor: str, basis: Slate | None = None) -> dict[str, Any]:
    """Build one event while the slate's write lock is held. The phase and cut-round context
    checks read `basis` (default `slate`): the slate state that the poll of this work saw."""
    context_slate = basis or slate
    problems = []
    if value.get("slate") != slate.slate_id:
        problems.append(f"action: slate must be {slate.slate_id!r}")
    if value.get("role") != actor:
        problems.append(f"action: role must match --as {actor}")
    kind = value.get("action")
    if kind not in ACTION_KINDS:
        problems.append(f"action: choose from {', '.join(ACTION_KINDS)}")
    for key in sorted(COMPUTED & set(value)):
        problems.append(f"action: `{key}` is computed; omit it")
    source = value.get("source_seq")
    if not isinstance(source, int) or isinstance(source, bool) or source < 1 or source > len(slate.events):
        problems.append("action: source_seq must identify an existing slate snapshot")
    context = value.get("context", {})
    if not isinstance(context, dict):
        problems.append("action: context must be an object")
    else:
        if "inventory" in context and context["inventory"] != [row["quote"] for row in review_evidence.report(context_slate)["rows"]]:
            problems.append("action: stale inventory; refresh work")
        requirements = value.get("requirements")
        audit = requirements.get("comparison") if isinstance(requirements, dict) else None
        if kind == "review-check" and isinstance(audit, dict) and "inventory" not in context and "inventory" not in audit:
            problems.append("action: stale inventory; copy the inventory ID from review-check --show")
        if "phase" in context and context["phase"] != protocol.slate_phase(context_slate):
            problems.append(f"action: stale phase {context['phase']!r}; refresh work")
        if "round" in context:
            claim_id = context.get("claim")
            claim = context_slate.claims.get(claim_id) if isinstance(claim_id, str) else None
            when = context.get("when")
            if claim is None or when not in protocol.WHEN or claim.state.cuts[when].round != context["round"]:
                problems.append("action: stale cut round; refresh work")
    if kind not in ACTION_KINDS:
        raise ledger.LedgerError(problems)
    fields = {key: field for key, field in value.items() if key not in META | COMPUTED
              and not (kind == "file" and key == "rule" and field == "")
              and not (kind == "cut" and key in ("patch", "callers", "migration", "choice") and field == "")}
    built = {"event": kind, "as": actor, **fields}
    if kind == "file":
        built["id"] = model.claim_id(len(slate.claims) + 1)
    if kind == "cut" and isinstance(context, dict) and "exact_basis" in context:
        built["exact_basis"] = context["exact_basis"]
    if kind in ("reply", "rebut") and isinstance(built.get("evidence"), str):
        built["evidence_sha256"] = ledger.evidence_hash(built["evidence"])
    if kind == "cutoff":
        if actor != slate.events[0]["as"]:
            problems.append(f"action: only main {slate.events[0]['as']} may record cutoff")
        built["as"] = model.CONVERGE_AGENT
        built["results"] = protocol.cutoff_results(protocol.compute_cutoff(slate))
    problems.extend(ledger.validate_event(slate, built))
    if problems:
        raise ledger.LedgerError(problems)
    return built
