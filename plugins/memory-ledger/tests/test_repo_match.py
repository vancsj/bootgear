"""`same_repo_name` and `on_mainline`: how `lint` decides two `Repo:` values, or a `Ref:` and the mainline, are the same.

Pure functions, no subprocess.
"""
from __future__ import annotations

import sys
import unittest

from rules_test_support import SCRIPTS

sys.path.insert(0, str(SCRIPTS))

from ledgerlib.model import on_mainline, same_repo_name


class SameRepoNameTests(unittest.TestCase):
    def test_values_naming_one_repo_match_whatever_their_form(self) -> None:
        cases = [(other, "widgets", other, True) for other in (
            "widgets", "Widgets", "widgets.git", "acme/widgets", "/srv/checkouts/widgets/",
            "git@github.com:acme/widgets.git")]
        cases += [("different", "widgets", "gadgets", False),
                  ("prefix", "widgets", "widgets-extra", False),
                  ("absent", None, None, True), ("empty", "", None, True),
                  ("one-absent", None, "widgets", False), ("one-empty", "widgets", "", False)]
        for case, left, right, expected in cases:
            with self.subTest(case=case):
                self.assertEqual(same_repo_name(left, right), expected)
                self.assertEqual(same_repo_name(right, left), expected)


class OnMainlineTests(unittest.TestCase):
    def test_a_leading_origin_is_ignored_on_either_side(self) -> None:
        cases = (("remote", "master", "origin/master", True),
                 ("remote-left", "origin/master", "master", True),
                 ("short", "main", "main", True), ("feature", "feature", "origin/main", False),
                 ("different", "main", "origin/master", False), ("absent", None, None, False),
                 ("missing-mainline", "main", None, False), ("missing-ref", None, "origin/main", False))
        for case, ref, mainline, expected in cases:
            with self.subTest(case=case):
                self.assertEqual(on_mainline(ref, mainline), expected)


if __name__ == "__main__":
    unittest.main()
