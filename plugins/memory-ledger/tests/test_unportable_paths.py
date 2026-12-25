"""`unportable_paths` and the shared-write gate built on it: which paths in an `Evidence:` line count as personal.

Pure functions, no subprocess.
"""
from __future__ import annotations

import sys
import unittest

from rules_test_support import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

from ledgerlib.audit import unportable_paths
from ledgerlib.gates import portability_problem

FOLDER_CHECK = 'test -d "${LEDGER_ROOT:-$HOME/.memory-ledger/shared}/tech/browser"'


class ExpansionTailTests(unittest.TestCase):
    def test_a_folder_after_a_braced_expansion_is_not_a_path(self) -> None:
        cases = (("braced-default", FOLDER_CHECK), ("braced-home", "ls ${HOME}/Code/x/"),
                 ("bare-home", "ls $HOME/Code/x/"), ("tool-cache", "ls ~/.gradle/x/"),
                 ("system", "ls /usr/local/bin/"))
        for case, evidence in cases:
            with self.subTest(case=case):
                self.assertEqual(unportable_paths(evidence), [])
                self.assertIsNone(portability_problem([evidence], kind="shared"))


class PersonalPathPins(unittest.TestCase):
    """What must stay flagged or accepted whatever the expansion rule does."""

    def test_home_and_scratchpad_paths_are_flagged(self) -> None:
        scratchpad = "/private/tmp/claude-" + "501/x/y/"
        cases = (("home", "ls /Users/someone/y/", "/Users/someone/y/"),
                 ("tilde", "ls ~/work/x/", "~/work/x/"),
                 ("scratchpad", f"ls {scratchpad}", scratchpad),
                 ("quoted-expansion", 'ls "${LEDGER_ROOT}"/tech/browser/', "/tech/browser/"))
        for case, evidence, expected in cases:
            with self.subTest(case=case):
                self.assertEqual(unportable_paths(evidence), [expected])


if __name__ == "__main__":
    unittest.main()
