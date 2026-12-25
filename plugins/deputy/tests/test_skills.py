"""The deputy skills use the shared Gear route on each host."""
from __future__ import annotations

import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SKILLS = {name: PLUGIN / "skills" / name / "SKILL.md" for name in ("ask", "record")}


def section(text: str, heading: str) -> str:
    start = text.index(heading + "\n")
    end = text.find("\n## ", start + 1)
    return text[start:] if end == -1 else text[start:end]


class SkillTests(unittest.TestCase):
    def text(self, name: str) -> str:
        return SKILLS[name].read_text(encoding="utf-8")

    def test_host_mechanics_uses_the_shared_gear_handback(self) -> None:
        for name in SKILLS:
            with self.subTest(skill=name):
                mechanics = section(self.text(name), "## Host mechanics")
                self.assertIn("cli:gear", mechanics)
                self.assertIn("<gear> --host <host> deputy deputy", self.text(name))
                self.assertNotIn("${PLUGIN_ROOT}", self.text(name))


if __name__ == "__main__":
    unittest.main()
