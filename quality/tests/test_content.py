from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from quality import check_content

# Fixture paths are assembled at run time so this file never holds a literal
# home or scratchpad path for the repository scan to flag.
USERS = "/" + "Users" + "/"
HOME = "/" + "home" + "/"


class ContentTests(unittest.TestCase):

    def test_flags_real_home_directories(self) -> None:
        windows = "C:" + "\\" + "Users" + "\\" + "carol"
        tilde = "~" + "dave/"
        for text, expected in (
            (f"see {USERS}alice/x", [f"{USERS}alice"]),
            (f"cd {HOME}bob", [f"{HOME}bob"]),
            (windows, [windows]),
            (tilde + "notes", [tilde]),
            ("/private/tmp/" + "claude-501/p/s", ["/tmp/" + "claude-501/"]),
            ("/var/" + "folders/ab/T/x", ["/var/" + "folders/ab/"]),
            (f"{USERS}someone/x", []),
            (f"{HOME}<you>/x", []),
            ("~/.bootgear/session", []),
            ("$HOME/.bootgear", []),
        ):
            with self.subTest(text=text):
                self.assertEqual(check_content.line_violations(text), expected)

    def test_scans_untracked_files(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="content-test-"))
        subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
        (root / "new.md").write_text(f"see {USERS}alice/x\n")
        (root / ".gitignore").write_text("ignored.md\n")
        (root / "ignored.md").write_text(f"see {USERS}alice/x\n")
        violations = check_content.find_violations(root, denylist=[])
        self.assertEqual([v.path for v in violations], [Path("new.md")])

    def test_denylist_default_path_under_bootgear(self) -> None:
        self.assertEqual(check_content.DEFAULT_DENYLIST, Path.home() / ".bootgear" / "content-denylist.txt")
        with tempfile.TemporaryDirectory() as directory:
            default = Path(directory) / "default.txt"
            override = Path(directory) / "override.txt"
            default.write_text("# comment\n\nOne\n  Two  \n")
            override.write_text("Three\n")
            for path, expected in (("", ["one", "two"]), (str(override), ["three"])):
                with self.subTest(path=path), patch.object(check_content, "DEFAULT_DENYLIST", default), \
                        patch.dict(os.environ, {check_content.DENYLIST_ENV: path}):
                    self.assertEqual(check_content.load_denylist(), expected)

    def test_flags_denylisted_terms_case_insensitively(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="content-test-"))
        (root / "a.md").write_text("fine\nAcme Widgets rule\n")
        violations = check_content.find_violations(root, [Path("a.md")], denylist=["acme widgets"])
        self.assertEqual([(v.line, v.rule) for v in violations], [(2, "denylisted term")])


if __name__ == "__main__":
    unittest.main()
