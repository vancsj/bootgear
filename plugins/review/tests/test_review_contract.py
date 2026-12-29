import re
import unittest
from pathlib import Path

import yaml

PLUGIN_DIR = Path(__file__).resolve().parents[1]
SKILL_DIR = PLUGIN_DIR / "skills" / "review"
REFERENCES = SKILL_DIR / "references"
ANGLE_KEYS = {"id", "tag", "tell", "asks", "lens", "cost"}
PROJECT_WORDS = ("kotlin", "java", "spring", "angular", "jpa", "hibernate", "flyway", "mockk",
                 "rxjs", "ngrx", "webclient", "jackson", "jurisdiction")


def _rows(name: str) -> list[dict]:
    return yaml.safe_load((REFERENCES / name).read_text())


def _full_depth_lenses() -> list[str]:
    skill = (SKILL_DIR / "SKILL.md").read_text()
    match = re.search(r"^- `full`: lenses `([^`]+)`", skill, re.MULTILINE)
    assert match, "SKILL.md has no `full` depth line"
    return match.group(1).split(",")


class ReviewContractTest(unittest.TestCase):
    def test_find_angles_follow_converge_schema(self):
        rows = _rows("find-angles.yaml")
        ids = []
        for row in rows:
            self.assertLessEqual(set(row), ANGLE_KEYS, row)
            self.assertRegex(row["id"], r"\A[a-z0-9]+(-[a-z0-9]+)*\Z")
            self.assertEqual(row["tag"], "find", row)
            self.assertTrue(row["tell"].strip(), row)
            self.assertTrue(row["asks"].strip(), row)
            if row["lens"] == "architecture":
                self.assertTrue(row["cost"].strip(), row)
            ids.append(row["id"])
        self.assertEqual(len(ids), len(set(ids)))

    def test_each_full_depth_lens_has_a_find_angle(self):
        full = set(_full_depth_lenses())
        self.assertEqual(full, {"correctness", "security", "architecture", "tests", "contract", "consistency"})
        self.assertEqual({row["lens"] for row in _rows("find-angles.yaml")}, full | {"simplicity"})

    def test_angle_text_is_project_free(self):
        words = re.compile(r"\b(" + "|".join(PROJECT_WORDS) + r")\b", re.IGNORECASE)
        for row in _rows("find-angles.yaml"):
            for key in ("tell", "asks", "cost"):
                self.assertIsNone(words.search(row.get(key, "")), (row["id"], key))


if __name__ == "__main__":
    unittest.main()
