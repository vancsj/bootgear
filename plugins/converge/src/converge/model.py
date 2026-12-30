"""Enums, the replayed slate state, and everything computed from it.

Claim state, cutoff results and rank are computed from the event log on every
read, never typed by an agent.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .finder_routing import Plan
    from .protocol import ClaimState

IMPACT = ("security", "data-loss", "wrong-output", "clarity", "cosmetic")
SIZE = ("many", "one", "rare")
REACH = ("normal", "crafted", "unreachable")
# The finder's evidence basis for a filed claim.
TIER = ("reproduced", "traced", "inferred")
DIFFICULTY = ("trivial", "local", "cross-cutting", "redesign")
# A live claim's status as gate 2 reads it.
STATUS = ("survived", "disputed")
RESULT = ("fix-now", "fixed", "finding", "follow-up", "killed", "upheld", "refuted", "disputed")
# What a slate converges on: findings, the artifact's own assertions, or both.
MODES = ("finding", "claim", "both")
# The reserved lens of the artifact's own assertions; the mode adds it, a caller never passes it.
CLAIM_LENS = "claims"
# The results of an assertion; none of them is a finding or a follow-up.
ASSERTION_RESULTS = ("upheld", "refuted", "disputed")
# The phases an `angle-na` event is recorded in.
PHASE = ("find", "attack")
ORIGIN = ("lens", "gap-hunt")
EVENTS = ("init", "file", "escalate", "find-run", "review-check", "angle-na", "gap-hunt-done", "no-refutation", "attack", "reply", "verdict", "cut",
          "rebut", "accept", "cutoff", "fix-check")

# Every cut rates these; `rate` is an integer `>= 0`. An after cut also rates `AFTER_FIELDS`.
CUT_FIELDS = ("impact", "size", "reach", "rate")
AFTER_FIELDS = ("difficulty",)
# The enum-valued cut fields; an evaluate angle of one of them carries a test per value.
FIELD_ENUMS: dict[str, tuple[str, ...]] = {
    "impact": IMPACT,
    "size": SIZE,
    "reach": REACH,
    "difficulty": DIFFICULTY,
}
# Numeric rule keys: each holds an integer and matches when the named value is at least it.
RULE_MINIMUMS = {"rate_at_least": "rate"}
# Fields a cutoff rule may constrain; `lens` values are free-form.
RULE_FIELDS: dict[str, tuple[str, ...] | None] = {
    **FIELD_ENUMS, "tier": TIER, "status": STATUS, "origin": ORIGIN, "lens": None,
    **dict.fromkeys(RULE_MINIMUMS)}
CHOICE_DIFFICULTY = ("cross-cutting", "redesign")
# The difficulty classes of a cheap fix (checks 1-6).
CHEAP_DIFFICULTY = ("trivial", "local")

ID_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,80}\Z")
CLAIM_RE = re.compile(r"\AF\d{3,}\Z")
_LOC_ITEM = r"[^:;,\s]+(?::\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*)?"
LOC_RE = re.compile(rf"\A{_LOC_ITEM}(?:;\s*{_LOC_ITEM})*\Z")
# A git object name: SHA-1 (40 hex) or SHA-256 (64 hex).
SHA_RE = re.compile(r"\A(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
# The CLI's own computed cutoff; it is not an agent and does not count toward `caps.agents`.
CONVERGE_AGENT = "converge"
NON_AGENT_IDS = (CONVERGE_AGENT,)
MAX_AGENTS = 5
# Raise this replay version for incompatible config, cap, seat, or event rules.
SEAT_MODEL = 5
# The seat that owns the gap hunt. It is also the agent id that files gap-hunt claims.
GAP_HUNTER = "gap-hunter"
# The lens of claims about missing tests, and the most of them a gap hunt files.
TEST_LENS = "tests"
GAP_TEST_CLAIMS = 3
WORKER_SEATS = ("finder", "r1", "r2", GAP_HUNTER)
DEFAULT_PARALLELISM = {"finder": 1, "r1": 1, "r2": 1, "max_workers": 4}


def rare_wrong_output(rating: dict[str, Any] | None) -> bool:
    return bool(rating and rating.get("impact") == "wrong-output" and rating.get("size") == "rare")


def absent_seats(refuters: int, gap_hunt: bool) -> set[str]:
    """The optional seats that a slate with this refuter count and gap hunt switch does not hold."""
    absent = set() if refuters == 2 else {"r2"}
    if not gap_hunt:
        absent.add(GAP_HUNTER)
    return absent


def loc_paths(loc: str) -> list[str]:
    """The distinct paths of a `loc` that matches `LOC_RE`, in order."""
    return list(dict.fromkeys(item.strip().partition(":")[0] for item in loc.split(";")))


def loc_ranges(loc: str) -> Iterator[tuple[int, int]]:
    """Every `(start, end)` of a `loc` that matches `LOC_RE`; a single line is `(n, n)`."""
    for item in loc.split(";"):
        if ":" not in item:
            continue
        for text in item.partition(":")[2].split(","):
            start, _, end = text.partition("-")
            yield int(start), int(end or start)


def claim_id(n: int) -> str:
    return f"F{n:03d}"


@dataclass
class Claim:
    id: str
    finder: str
    lens: str | None
    angle: str | None
    loc: str
    original: str
    trigger: str
    evidence: str
    tier: str
    origin: str
    depends: list[str]
    rule: str | None
    filed_seq: int
    state: ClaimState
    text: str = ""
    escalation: dict[str, Any] | None = None
    # The `fix-check` event recorded for the claim's applied fix, if any.
    fix_check: dict[str, Any] | None = None
    used_angles: set[str] = field(default_factory=set)
    # Attack angles a refuter recorded as not applicable to this claim, with the reason.
    na_reasons: dict[str, str] = field(default_factory=dict)

    @property
    def live(self) -> bool:
        return self.state.status != "killed"

    @property
    def is_assertion(self) -> bool:
        return self.lens == CLAIM_LENS


@dataclass
class Slate:
    slate_id: str
    mode: str = "finding"
    lenses: list[str] = field(default_factory=list)
    angles: list[dict[str, Any]] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)
    snapshot: str | None = None
    # The init's resolved --project-root, against which patch and loc paths resolve.
    project_root: str | None = None
    review_pass: int | None = None
    task_config: str | None = None
    since: dict[str, str] | None = None
    review_base: str | None = None
    review_scope: str | None = None
    request: str | None = None
    requirement_basis: dict[str, Any] | None = None
    # Seat -> mechanism from init; a seat not recorded is native_subagent.
    seats: dict[str, str] = field(default_factory=dict)
    # Advisor seat -> its roles, brief, startup and launcher.
    advisor: dict[str, dict[str, Any]] | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    claims: dict[str, Claim] = field(default_factory=dict)
    find_runs: list[dict[str, Any]] = field(default_factory=list)
    angle_na: list[dict[str, Any]] = field(default_factory=list)
    cutoff: dict[str, Any] | None = None
    cutoff_valid: bool = False
    # The init event's refuter seat count, 1 or 2.
    init_refuters: int = 2
    gap_hunt_done: bool = False
    coordinated: bool = False
    correction: dict[str, str] | None = None
    finder_plan: Plan | None = None
    # State derived from the events. `ledger.apply_event` updates it for each event, so that
    # validation reads the agents, roles and phases without a scan of the slate.
    # Distinct agent ids in first-seen order, the init writer first.
    agents: list[str] = field(default_factory=list)
    event_kinds: set[str] = field(default_factory=set)
    # The agent id seen first in each refuter role (`r1`, `r2`).
    refuter_agents: dict[str, str] = field(default_factory=dict)
    find_open: bool = True
    # Claims that gate 1 skipped and nobody attacked.
    unverified: set[str] = field(default_factory=set)
    # Each claim's first open phase, or None, and the number of claims in each phase.
    claim_phases: dict[str, str | None] = field(default_factory=dict)
    phase_counts: dict[str, int] = field(default_factory=dict)
    checks_open: set[str] = field(default_factory=set)
    pending_replies: dict[str, list[int | str]] = field(default_factory=dict)

    @property
    def initialised(self) -> bool:
        return bool(self.events)

    def mechanism(self, seat: str) -> str:
        return self.seats.get(seat, "native_subagent")

    def cap(self, name: str) -> int:
        return int(self.config["caps"][name])

    @property
    def parallelism(self) -> dict[str, int]:
        return self.config.get("parallelism", DEFAULT_PARALLELISM)

    @property
    def gap_hunt(self) -> bool:
        return bool(self.config.get("steps", {}).get("gap_hunt"))

    @property
    def worker_seats(self) -> tuple[str, ...]:
        absent = absent_seats(self.init_refuters, self.gap_hunt)
        return tuple(seat for seat in WORKER_SEATS if seat not in absent)

    @property
    def agent_cap(self) -> int:
        """`caps.agents`, one more slot per extra worker, and one for the gap hunter seat."""
        extra = sum(self.parallelism.get(seat, 1) - 1 for seat in self.worker_seats)
        return self.cap("agents") + extra + (GAP_HUNTER in self.worker_seats)

    def lens_cap(self, lens: str | None) -> int:
        """The `caps.per_lens` entry for `lens`, else its `default`."""
        per_lens = self.config["caps"]["per_lens"]
        return int(per_lens[lens] if lens in per_lens else per_lens["default"])

    def lens_policy(self, lens: str | None) -> dict[str, Any]:
        """The `cutoff.lenses` table for `lens`, else its `default`."""
        lenses = self.config["cutoff"]["lenses"]
        return lenses[lens] if lens in lenses else lenses["default"]

    def counts_rate(self, lens: str | None) -> bool:
        """The lens policy has a `rate_at_least` rule, so its cuts must give `rate`."""
        policy = self.lens_policy(lens)
        return any(name in RULE_MINIMUMS for key in ("attack_if", "report_if", "choice_if")
                   for rule in policy.get(key, []) for name in rule)

    def angle(self, tag: str, angle_id: str) -> dict[str, Any] | None:
        for row in self.angles:
            if row["tag"] == tag and row["id"] == angle_id:
                return row
        return None

    def agent_ids(self) -> list[str]:
        """Distinct agent ids in first-seen order, the init writer first."""
        return list(self.agents)

    def angle_ids(self, tag: str) -> list[str]:
        return [row["id"] for row in self.angles if row["tag"] == tag]

    def live_claims(self) -> list[Claim]:
        return [c for c in self.claims.values() if c.live]

    def remaining_angles(self, claim: Claim) -> list[str]:
        """Attack angles neither used on nor recorded not applicable to the claim."""
        spent = claim.used_angles | claim.na_reasons.keys()
        return [a for a in self.angle_ids("attack") if a not in spent]

    def open_claims(self) -> list[tuple[Claim, str]]:
        """Claims with an open item, with the first phase it is open in."""
        from .protocol import claim_phase

        result = []
        for claim in self.claims.values():
            phase = claim_phase(self, claim)
            if phase is not None:
                result.append((claim, phase))
        return result


def delta_command(slate: Slate) -> str | None:
    """The full or patch diff selected for this review."""
    if slate.snapshot is None:
        return None
    base = slate.review_base if slate.review_scope == "full" else (slate.since or {}).get("snapshot")
    return f"git diff {base} {slate.snapshot}" if base else None


def rating_key(rating: dict[str, Any] | None, tier: str,
               claim_id: str) -> tuple[int, int, int, int, int, int]:
    """Impact, reach, size, rate descending, the finder's tier, then claim id; unrated
    claims last."""
    cut = rating or {}
    return (
        IMPACT.index(cut["impact"]) if "impact" in cut else len(IMPACT),
        REACH.index(cut["reach"]) if "reach" in cut else len(REACH),
        SIZE.index(cut["size"]) if "size" in cut else len(SIZE),
        -int(cut.get("rate", 0)),
        TIER.index(tier),
        int(claim_id[1:]),
    )


def rank_key(claim: Claim) -> tuple[int, int, int, int, int, int]:
    return rating_key(claim.state.rating, claim.tier, claim.id)


def rule_matches(rule: dict[str, Any], values: dict[str, Any]) -> bool:
    """Every key holds: set membership, or for a `RULE_MINIMUMS` key a present value at least
    the rule's integer."""
    for name, allowed in rule.items():
        if name in RULE_MINIMUMS:
            value = values.get(RULE_MINIMUMS[name])
            if not isinstance(value, int) or value < allowed:
                return False
        elif values.get(name) not in allowed:
            return False
    return True


@dataclass
class CutoffRow:
    claim: Claim
    status: str
    cut: str
    result: str
    rank: int
    reason: str
