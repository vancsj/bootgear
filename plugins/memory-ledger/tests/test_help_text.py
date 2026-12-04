"""Ledger help names the entry parts the CLI really writes."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
LEDGER = PLUGIN / "scripts" / "ledger.py"


class HelpTextTest(unittest.TestCase):
    def help_of(self, *command: str) -> str:
        result = subprocess.run([sys.executable, str(LEDGER), *command, "--help"],
                                capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return " ".join(result.stdout.split())

    def test_sign_fail_help_names_the_inline_output_block(self) -> None:
        text = self.help_of("sign")
        self.assertNotIn("debate", text.lower())
        self.assertIn("under the signature", text)

    def test_top_level_help_names_no_debate_part(self) -> None:
        result = subprocess.run([sys.executable, str(LEDGER), "--help"],
                                capture_output=True, text=True, check=False, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("debate", result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
