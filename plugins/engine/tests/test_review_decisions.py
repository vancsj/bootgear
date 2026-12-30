"""Review decision checks through the public commands (R004, R006, R007)."""
import yaml
from engine.operations import expand
from settlement_fixture import valid_settlement
from task_types_test_support import (
    CUT_EVIDENCE,
    MACHINES,
    OVERRIDES,
    REFERENCES,
    RERUN_ONLY,
    Scratch,
)


class ReviewDecisions(Scratch):
    def start(self, kind="change-review"):
        machine = MACHINES / f"{kind}.yaml"
        path = self.tmp / "run.yaml"
        path.write_text(valid_settlement(machine.read_text()).replace("task_type: ticket-to-pr", f"task_type: {kind}"))
        self.ok(self._task("session", "init", "run", "--dir", str(self.session_dir), "--settlement-file", str(path)))
        self.ok(self._move("run", "inspect"))
        self.ok(self._move("run", "review", *(("--force",) if kind == "ticket-to-pr" else ())))
        return self.session_dir / "run.md"

    def ok(self, result):
        self.assertEqual(result.returncode, 0, result.stderr)

    def record(self, *args, mode="resolve", summary="[claim code:F001] F001 and F002"):
        return self._task("session", "record-decision", "run", "--dir", str(self.session_dir),
                          "--mode", mode, "--summary", summary, *args)

    def test_each_surviving_choice_needs_its_own_decision(self):
        ledger = self.start()
        config = self.tmp / "cuts.yaml"
        config.write_text(RERUN_ONLY.replace("cut: none", "cut: after"))
        self.ok(self._slate("code", REFERENCES / "cutoff-product.yaml", "--config", str(config)))
        claims = ("F001", "F002", "F003", "F004")
        for name in claims:
            self.ok(self._file("code", name))
        args = ("code", "--dir", str(self.ledgers))
        self.ok(self._converge("find-run", *args, "--as", "finder", "--lens", "default", "--angle", "report-claim",
                               "--tell", "rows", "--searches", "scan", "--positive-control", "first", "--result", ",".join(claims)))
        for agent, batch, angle, extra in (("r1", "1", "reproduction-rerun", ()), ("r2", "fresh-eye", "retry", ("--last",))):
            for claim in claims:
                self.ok(self._attack("code", agent, batch, angle, *extra, claim=claim))
        for claim in claims:
            cut = (*args, "--claim", claim, "--when", "after", "--round", "1")
            choice = () if claim == "F003" else ("--choice", "skip or retry")
            reach = "unreachable" if claim == "F004" else "normal"
            self.ok(self._converge("cut", *cut, "--as", "cutter", "--impact", "wrong-output", "--size", "one",
                                   "--reach", reach, "--difficulty", "cross-cutting", *choice,
                                   *CUT_EVIDENCE))
            self.ok(self._converge("accept", *cut, "--as", "finder"))
        leave = ("--leave-arg", "slate=code", "--leave-arg", f"converge_dir={self.ledgers}")
        self.ok(self.record(mode="solo", summary=f"review slate code converge_dir={self.ledgers} snapshot=abc"))
        self.assertIn("cutoff", self._move("run", "fix", *leave).stderr)
        self.ok(self._converge("cutoff", *args))
        self.ok(self.record())
        before = ledger.read_bytes()
        denied = self._move("run", "fix", *leave)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("F001", denied.stderr)
        self.assertIn("F002", denied.stderr)
        self.assertIn("record-decision", denied.stderr)
        self.assertEqual(ledger.read_bytes(), before)
        self.ok(self.record("--claim", "other:F002"))
        self.ok(self.record("--claim", "code:F001"))
        self.ok(self._move("run", "review-debate"))
        denied = self._move("run", "fix", *leave)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("F002", denied.stderr)
        self.assertNotIn("F001", denied.stderr)
        question = ("--question", "q1")
        opening = "round 0, party 'main-agent': retry policy"
        self.assertNotEqual(self.record(*question, "--claim", "code:F002", mode="debate", summary=opening).returncode, 0)
        self.ok(self.record(*question, mode="debate", summary=opening))
        self.ok(self.record(*question, mode="scope-settled", summary="scope_settled: retry policy"))
        self.ok(self.record(*question, mode="debate", summary="round 1, party 'main-agent': retry"))
        self.ok(self.record(*question, "--claim", "code:F002", mode="debate", summary="unanimous_convergence: retry"))
        self.ok(self._task("session", "recall", "run", "--dir", str(self.session_dir)))
        self.ok(self._move("run", "fix", *leave))

    def test_cannot_substitute_another_finished_review(self):
        ledger = self.start("ticket-to-pr")
        self.ok(self._slate("other"))
        args = ("other", "--dir", str(self.ledgers))
        self.ok(self._converge("find-run", *args, "--as", "finder", "--lens", "default", "--angle", "report-claim",
                               "--tell", "rows", "--searches", "scan", "--positive-control", "first", "--result", "none"))
        self.ok(self._converge("cutoff", *args))
        leave = ("--leave-arg", "slate=other", "--leave-arg", f"converge_dir={self.ledgers}")
        self.assertNotEqual(self._move("run", "fix", *leave).returncode, 0)
        self.ok(self.record(mode="solo", summary="review slate other converge_dir=../ledgers snapshot=abc"))
        self.ok(self._move("run", "fix", *leave))
        self.ok(self._move("run", "review", "--force"))
        self.assertNotEqual(self._move("run", "fix", *leave).returncode, 0)
        self.ok(self.record(mode="solo", summary=f"review slate current converge_dir={self.ledgers} snapshot=def"))
        before = ledger.read_bytes()
        denied = self._move("run", "fix", *leave)
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("current", denied.stderr)
        self.assertEqual(ledger.read_bytes(), before)
        self.ok(self.record(mode="solo", summary=f"review slate other converge_dir={self.ledgers} snapshot=abc"))
        self.ok(self._move("run", "review-debate"))
        self.ok(self._move("run", "fix", *leave))

    def test_force_and_single_claim_shape(self):
        ledger = self.start()
        before = ledger.read_bytes()
        for args in (("code:F001,code:F002",), ("code:F001", "--claim", "code:F002")):
            self.assertNotEqual(self.record("--claim", *args).returncode, 0)
            self.assertEqual(ledger.read_bytes(), before)
        self.ok(self._move("run", "fix", "--force"))
        self.assertIn("exit-check", ledger.read_text().split("bypassed=")[-1])

    def test_repair_routes_share_the_check(self):
        for folder, prefix in ((MACHINES, ""), (OVERRIDES, "state-machine-")):
            for kind in ("ticket-to-pr", "change-review"):
                nodes = expand(yaml.safe_load((folder / f"{prefix}{kind}.yaml").read_text()))["nodes"]
                for node in ("review", "review-debate"):
                    check = nodes[node]["reminder"]["exit_checks"]["fix"]
                    self.assertEqual(check["argv"][:3], ["task", "session", "check-decisions"])
