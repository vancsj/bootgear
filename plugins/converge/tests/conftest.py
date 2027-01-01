"""Drive the registered converge command against a scratch ledger directory."""
from __future__ import annotations

import copy
import json
import os
import shlex
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
import yaml

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_DIR.parents[1]
GEAR = REPO_ROOT / "plugins" / "cli" / "bin" / "gear"
HOST = os.environ.get("BOOTGEAR_TEST_HOST", "claude")


def gear_args(host: str = HOST) -> list[str]:
    return [str(GEAR), "--host", host, "--root", str(REPO_ROOT), "converge", "converge"]


GEAR_ARGS = gear_args()
GEAR_COMMAND = shlex.join([str(GEAR), "--host", HOST, "converge", "converge"])
os.environ["BOOTGEAR_HOST"] = HOST
sys.path.insert(0, str(REPO_ROOT / "plugins" / "cli" / "src"))
sys.path.insert(0, os.environ.get("CONVERGE_SRC", str(PLUGIN_DIR / "src")))

from converge import cli, ledger

from quality.cli_test_support import run_cli

FIND_ANGLES = """\
- id: broken-caller
  tag: find
  tell: signature or semantics changed
  asks: which callers assume the old contract?
- id: broken-write
  tag: find
  tell: I/O or multi-step write
  asks: timeout, partial write?
- id: mixed-duties
  tag: find
  lens: architecture
  tell: one class gains unrelated duties
  asks: what change now touches it?
  cost: every feature edits one file
"""

# The finder's `file --evidence` in the helpers.
FILE_EVIDENCE = "a.py:10 reads x.y with x None"
FILE_ARGS = ("--evidence", FILE_EVIDENCE, "--tier", "traced")

CUT_EVIDENCE = ("--evidence", "entry-points=POST /x reaches it",
                "--evidence", "blast-radius=one row per call",
                "--evidence", "affected-count=one record",
                "--evidence", "files-touched=a.py")
CUT_EVIDENCE_MAP = {key: text for key, _, text in
                    (item.partition("=") for item in CUT_EVIDENCE[1::2])}
# A cut the built-in `default` lens attacks and reports; an after cut adds a fix that is
# not cheap, so gate 2 reports it as a finding with a choice.
CUT_DEFAULTS = {"impact": "wrong-output", "size": "one", "reach": "normal"}
CHOICE = "patch the caller or move the check"
AFTER_DEFAULTS = {"difficulty": "cross-cutting", "choice": CHOICE}

# The attack angles a `ready` slate keeps, in snapshot order: exactly one table batch.
BATCH_1 = ("cited-but-unread", "point-in-time", "provenance", "reachability", "absent-vs-default")
DISABLED = ["downstream-consumer", "inverse-reading", "intended-or-decided", "guarded-or-provided-elsewhere",
            "trigger-exists-today", "already-settled-or-old", "convention-or-preference", "existing-proof",
            "evidence-sufficiency", "alternative-explanation", "independent-derivation", "source-authority"]


# The full-depth allocation: five agent ids per slate, main included.
MAIN, FINDER, R1, R2, CUTTER = "orch", "finder", "r1", "r2", "cutter"
GAP = "gap-hunter"


@pytest.fixture(autouse=True)
def empty_host_profiles(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(home / ".pi"))


class Converge:
    def __init__(self, root: Path, *, process: bool = False):
        self.process = process
        self.root = root
        self.dir = root / "ledgers"
        self.home = root / "home"
        self.project = root / "project"
        for path in (self.home, self.project):
            path.mkdir(parents=True, exist_ok=True)
        source_data = (Path(os.environ["XDG_DATA_HOME"]) / "bootgear"
                       if os.environ.get("XDG_DATA_HOME") else Path.home() / ".bootgear")
        test_xdg = self.home / ".local" / "share"
        test_data = test_xdg / "bootgear"
        test_data.mkdir(parents=True)
        (test_data / "python").write_text((source_data / "python").read_text())
        (test_data / "runtimes").symlink_to(source_data / "runtimes", target_is_directory=True)
        self.angles = root / "find-angles.yaml"
        self.angles.write_text(FIND_ANGLES)
        self.env = {**os.environ, "HOME": str(self.home), "XDG_DATA_HOME": str(test_xdg),
                    "BOOTGEAR_OUTPUT": "prose"}
        for var in ("BOOTGEAR_HOST", "BOOTGEAR_PROG", "GEAR_CALLER_CWD", "VIRTUAL_ENV"):
            self.env.pop(var, None)

    def run(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        host = (env or {}).get("BOOTGEAR_HOST", HOST)
        if not self.process and host == HOST and threading.current_thread() is threading.main_thread():
            caller = {**self.env, "BOOTGEAR_HOST": host, "GEAR_CALLER_CWD": str(self.project), **(env or {})}
            return run_cli(cli.main, [GEAR_COMMAND, *args], env=caller, cwd=self.project)
        return subprocess.run(
            [*gear_args(host), *args],
            capture_output=True, text=True, env={**self.env, **(env or {})},
            cwd=self.project, check=False,
        )

    def __call__(self, *args: str, code: int = 0, env: dict[str, str] | None = None
                 ) -> subprocess.CompletedProcess[str]:
        result = self.run(*args, env=env)
        assert result.returncode == code, (
            f"exit {result.returncode} != {code} for {args}\nstdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}")
        return result

    def with_dir(self, *args: str) -> list[str]:
        return [*args, "--dir", str(self.dir)]

    def ok(self, command: str, slate: str, *args: str, code: int = 0) -> subprocess.CompletedProcess[str]:
        return self(command, slate, "--dir", str(self.dir), *args, code=code)

    def refused(self, command: str, slate: str, *args: str) -> str:
        return self.ok(command, slate, *args, code=2).stderr

    # -- event helpers ---------------------------------------------------

    def init(self, slate: str = "s1", lenses: str = "correctness,security", agent: str = MAIN,
             *extra: str, config: dict[str, Any] | None = None) -> None:
        """Init a slate with `config` as its task config layer."""
        args = ["--as", agent, "--project-root", str(self.project)]
        if lenses:
            args += ["--lenses", lenses]
        args += ["--angles", str(self.angles), *extra]
        if config:
            path = self.root / f"{slate}.task.yaml"
            path.write_text(yaml.safe_dump(copy.deepcopy(config)))
            args += ["--config", str(path)]
        self.ok("init", slate, *args)

    def ready(self, cut: str = "none", claims: int = 1, escalate: bool = True,
              config: dict[str, Any] | None = None, refuters: int = 2, loc: str = "src/a.py:10",
              **caps: Any) -> list[str]:
        """A slate whose attack angles are `BATCH_1`, with `claims` claims filed by FINDER,
        find coverage complete and, with `escalate`, every claim escalated."""
        task: dict[str, Any] = {"steps": {"cut": cut, "gap_hunt": False, "escalate": escalate},
                                "angles": {"disable": DISABLED}, **(config or {})}
        if caps:
            task["caps"] = caps
        self.init("s1", "correctness,security", MAIN, "--refuters", str(refuters), config=task)
        ids = [self.file(claim=f"claim {n}", loc=loc) for n in range(1, claims + 1)]
        self.cover()
        if escalate:
            for cid in ids:
                assert self.append("escalate", FINDER, claim=cid) == []
        return ids

    def file(self, slate: str = "s1", agent: str = FINDER, lens: str = "correctness",
             angle: str = "broken-caller", origin: str = "lens", claim: str = "x breaks y",
             extra: tuple[str, ...] = (), code: int = 0, evidence: str = FILE_EVIDENCE,
             tier: str = "traced", loc: str = "src/a.py:10") -> str:
        args = ["--as", agent, "--loc", loc, "--claim", claim,
                "--trigger", "caller passes None", "--origin", origin,
                "--evidence", evidence, "--tier", tier]
        if lens:
            args += ["--lens", lens]
        if angle:
            args += ["--angle", angle]
        result = self.ok("file", slate, *args, *extra, code=code)
        return result.stdout.split()[1] if code == 0 else result.stderr

    def cut(self, claim: str, rnd: int, agent: str = CUTTER, when: str = "after",
            impact: str = "wrong-output", size: str = "one", reach: str = "normal",
            difficulty: str = "cross-cutting", *extra: str,
            slate: str = "s1", code: int = 0) -> subprocess.CompletedProcess[str]:
        """One `cut` through the CLI; `difficulty` is passed at an after cut only, with
        `CHOICE` when it is cross-cutting or redesign and `extra` names no choice."""
        after: tuple[str, ...] = ()
        if when == "after":
            after = ("--difficulty", difficulty)
            if difficulty in ("cross-cutting", "redesign") and "--choice" not in extra:
                after += ("--choice", CHOICE)
        return self.ok("cut", slate, "--as", agent, "--claim", claim, "--round", str(rnd),
                       "--when", when, "--impact", impact, "--size", size, "--reach", reach,
                       *after, *CUT_EVIDENCE, *extra, code=code)

    def accept(self, claim: str, rnd: int, agent: str = FINDER, when: str = "after",
               slate: str = "s1", code: int = 0) -> subprocess.CompletedProcess[str]:
        return self.ok("accept", slate, "--as", agent, "--claim", claim, "--round", str(rnd),
                       "--when", when, code=code)

    def rebut_cut(self, claim: str, evidence: str, agent: str = FINDER, when: str = "after",
                  slate: str = "s1", code: int = 0) -> subprocess.CompletedProcess[str]:
        return self.ok("rebut", slate, "--as", agent, "--claim", claim, "--when", when,
                       "--evidence", evidence, code=code)

    def cover(self, slate: str = "s1", lenses: tuple[str, ...] = ("correctness", "security")) -> None:
        for lens in lenses:
            for angle in ("broken-caller", "broken-write"):
                self.ok("angle-na", slate, "--as", FINDER, "--phase", "find",
                        "--angle", angle, "--lens", lens, "--reason", "no I/O in diff")

    def append(self, kind: str, agent: str, slate: str = "s1", **fields: Any) -> list[str]:
        """Append one event through the ledger, not the CLI; the problems, or [] when written.
        A field given as None is left out."""
        event = {"event": kind, "as": agent, **fields}
        if kind == "cut":
            after = AFTER_DEFAULTS if fields.get("when") == "after" else {}
            event = {**CUT_DEFAULTS, **after, "evidence": dict(CUT_EVIDENCE_MAP), **event}
        event = {key: value for key, value in event.items() if value is not None}
        if kind == "rebut" and "evidence" in fields:
            event["evidence_sha256"] = ledger.evidence_hash(fields["evidence"])
        try:
            ledger.append(self.path(slate), slate, event)
        except ledger.LedgerError as exc:
            return exc.problems
        return []

    def check(self, cid: str, angle: str, agent: str = R1, batch: Any = 1,
               outcome: str = "no-refutation", slate: str = "s1", **extra: Any) -> list[str]:
        fields = {"angle": angle, "tell": "tell applies", "evidence": "read a.py:10",
                  "searches": "rg foo", "positive_control": "rg bar finds bar"}
        if outcome == "no-refutation":
            last = {"last": extra.pop("last")} if "last" in extra else {}
            return self.append("no-refutation", agent, slate=slate, claim=cid, batch=batch,
                               checks=[{**fields, **extra}], **last)
        return self.append("attack", agent, slate=slate, claim=cid, batch=batch,
                           **fields, **extra)

    def check_cli(self, cid: str, angle: str, *extra: str, agent: str = R1, batch: Any = 1,
                   outcome: str = "no-refutation", slate: str = "s1",
                   code: int = 0) -> subprocess.CompletedProcess[str]:
        """One checked angle through the public event command."""
        if outcome == "no-refutation":
            value = {"slate": slate, "source_seq": len(self.events(slate)), "role": agent,
                     "action": "no-refutation", "claim": cid, "batch": batch,
                     "checks": [{"angle": angle, "tell": "tell applies", "evidence": "read a.py:10",
                                 "searches": "rg foo", "positive_control": "rg bar finds bar"}]}
            if "--last" in extra:
                value["last"] = True
                extra = tuple(item for item in extra if item != "--last")
            path = self.root / "check.json"
            path.write_text(json.dumps({"actions": [value]}))
            return self.ok("no-refutation", slate, "--as", agent, "--input", str(path), *extra, code=code)
        return self.ok("attack", slate, "--as", agent, "--claim", cid, "--batch", str(batch),
                       "--angle", angle, "--tell", "tell applies",
                       "--evidence", "read a.py:10", "--searches", "rg foo",
                       "--positive-control", "rg bar finds bar", *extra, code=code)

    def batch_1(self, cid: str = "F001", refuted: tuple[str, ...] = (), agent: str = R1) -> None:
        claim = ledger.read(self.path(), "s1").claims[cid]
        for angle in BATCH_1:
            if angle in claim.used_angles or angle in claim.na_reasons:
                continue
            outcome = "refuted" if angle in refuted else "no-refutation"
            assert self.check(cid, angle, agent=agent, outcome=outcome) == []

    def fresh_eye(self, cid: str = "F001", agent: str = R2) -> None:
        from converge import protocol

        slate = ledger.read(self.path(), "s1")
        if protocol.batch_complete(slate, slate.claims[cid], protocol.FRESH_EYE):
            return
        assert self.check(cid, "retry timing", agent=agent, batch="fresh-eye", last=True) == []

    def finish_checks(self, slate_id: str = "s1") -> None:
        """Complete the public check prerequisites before testing dispute decisions."""
        from converge import assignments, protocol

        slate = ledger.read(self.path(slate_id), slate_id)
        for claim in slate.live_claims():
            if claim.id in slate.unverified:
                continue
            for batch, angles in enumerate(protocol.table_batches(slate), start=1):
                spent = claim.used_angles | claim.na_reasons.keys()
                for angle in angles:
                    if angle not in spent:
                        assert self.check(claim.id, angle, batch=batch, slate=slate_id,
                                          agent=assignments.claim_owner(slate, claim, "r1")) == []
            if not protocol.batch_complete(slate, claim, protocol.FRESH_EYE):
                role = protocol.fresh_eye_role(slate)
                assert self.check(claim.id, "independent control", batch="fresh-eye", slate=slate_id,
                                  agent=assignments.claim_owner(slate, claim, role), last=True) == []

    def no_refutation(self, cid: str = "F001", fresh_eye_agent: str = R2) -> None:
        """Every batch of a `ready` slate's claim has no refutation."""
        self.batch_1(cid)
        self.fresh_eye(cid, agent=fresh_eye_agent)

    def rate(self, cid: str = "F001", when: str = "after", finder: str = FINDER,
             **values: Any) -> None:
        """Cut round 1 of `cid` at `when` with `values`, accepted by its finder."""
        assert self.append("cut", CUTTER, claim=cid, round=1, when=when, **values) == []
        assert self.append("accept", finder, claim=cid, round=1, when=when) == []

    # -- inspection ------------------------------------------------------

    def path(self, slate: str = "s1") -> Path:
        return self.dir / f"{slate}.jsonl"

    def events(self, slate: str = "s1") -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.path(slate).read_text().splitlines()]

    def status(self, slate: str = "s1", *, full: bool = False) -> dict[str, Any]:
        data = json.loads(self.ok("status", slate, "--json", *(("--full",) if full else ())).stdout)
        data["by_id"] = {c["id"]: c for c in data["claims"]}
        return data


@pytest.fixture
def cv(tmp_path: Path, request: pytest.FixtureRequest) -> Converge:
    process = request.node.get_closest_marker("real_gear") is not None or os.getenv("BOOTGEAR_TEST_REAL_GEAR") == "1"
    return Converge(tmp_path, process=process)
