"""The deputy's round trip: record, then find the entry again, verbatim and by paraphrase.

Commands use an isolated temporary Deputy root. The test checks the candidate list.
"""
from __future__ import annotations

import io
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))

import deputy
from deputy_test_support import git_root, in_process_ledger

QUESTION = "Should new scripts run with uv?"
PARAPHRASE = "Should I run scripts with uv?"
CLAIM = "Scripts run with uv run --script"
CANDIDATE = re.compile(r"^CANDIDATE (\S+)$", re.MULTILINE)


class RoundTripTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = git_root(Path(self._tmp.name) / "deputy")
        self.ledger_calls = in_process_ledger()
        self.ledger_calls.__enter__()
        self.addCleanup(self.ledger_calls.__exit__, None, None, None)
        out = io.StringIO()
        with redirect_stdout(out):
            code = deputy.main(["--deputy-root", str(self.root), "record",
                                "--question", QUESTION, "--claim", CLAIM,
                                "--confirmed-by-user"])
        self.assertEqual(code, 0)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def candidates(self, question: str) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            code = deputy.main(["--deputy-root", str(self.root), "candidates", question])
        self.assertEqual(code, 0)
        return out.getvalue()

    def test_paraphrase_lists_the_entry(self) -> None:
        for case, question in (("exact", QUESTION), ("paraphrase", PARAPHRASE)):
            with self.subTest(case=case):
                listed = CANDIDATE.findall(self.candidates(question))
                self.assertTrue(listed, "no candidates for " + case)
                for slug in listed:
                    self.assertTrue((self.root / f"{slug}.md").is_file(), slug)


if __name__ == "__main__":
    unittest.main()
