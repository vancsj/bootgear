import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PLUGIN_DIR.parents[1]
from host_adapter_test_support import clean_env

IDENTITY = (
    "Codex session_id: fixture-codex. It is the engine run id. Engine commands read it "
    "from the session environment; omit <run-id> and never generate a replacement."
)
ACTIVE_LEDGER = "## settlement\ngoal: the goal text\n"
GOAL_AND_PRINCIPLES = (
    "This run's goal:\nthe goal text\n\n"
    "Merged principles (user/project/task):\n[project]\n- project rule"
)
RECALL = f"{IDENTITY}\n\n{GOAL_AND_PRINCIPLES}"
STANDARDS_BLOCK = (
    "Standards (read each file in full before you judge or write):\n"
    "[review-standard] .bootgear/config/review-standard.md: R001 [must], R002 [should]\n"
    "[test-standard] .bootgear/config/test-standard.md: R001 [must]"
)


class CodexSessionRecallAdapterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="codex-host-adapter-session-recall-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.cwd = Path(tmp.name) / "project"
        self.session_dir = self.home / ".bootgear" / "session"
        self.session_dir.mkdir(parents=True)
        (self.cwd / ".bootgear" / "config").mkdir(parents=True)
        (self.cwd / ".bootgear" / "config" / "principles.md").write_text("- project rule\n")
        self.ledger = self.session_dir / "fixture-codex.md"
        self.extra_env: dict[str, str] = {}

    def _context(self, source: str, cwd: Path | None = None) -> str:
        result = subprocess.run(
            [
                sys.executable,
                str(PLUGIN_DIR / "hooks" / "adapter.py"),
                "--handler",
                "session_recall",
                "--matcher-pattern",
                "^(startup|resume|clear|compact|fork)$",
            ],
            input=json.dumps({
                "session_id": self.ledger.stem,
                "cwd": str(cwd or self.cwd),
                "hook_event_name": "SessionStart",
                "source": source,
            }),
            capture_output=True,
            text=True,
            env={**clean_env(), "HOME": str(self.home), "PLUGIN_ROOT": str(PLUGIN_DIR), "BOOTGEAR_HOST": "codex", **self.extra_env},
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]

    def test_codex_home_principles_win_and_fall_back_to_home(self):
        self.ledger.write_text(ACTIVE_LEDGER)
        base = self.home / '.codex'
        base.mkdir(parents=True, exist_ok=True)
        (base / 'principles.md').write_text('- home rule\n')
        profile = self.home / 'profile'
        profile.mkdir()
        for case, contents, configured, expected in (
            ('profile', b'- profile rule\n', True, '[user]\n- profile rule'),
            ('blank', b'  \n', True, None),
            ('unreadable', b'\xff\xfe', True, '[user]\n- home rule'),
            ('missing', None, True, '[user]\n- home rule'),
            ('home', None, False, '[user]\n- home rule'),
        ):
            with self.subTest(case=case):
                path = profile / 'principles.md'
                path.unlink(missing_ok=True)
                if contents is not None:
                    path.write_bytes(contents)
                self.extra_env = {'CODEX_HOME': str(profile)} if configured else {}
                context = self._context('startup')
                self.assertIn('the goal text', context)
                if expected:
                    self.assertIn(expected, context)
                else:
                    self.assertNotIn('[user]', context)
                if case in ('profile', 'blank'):
                    self.assertNotIn('home rule', context)

    def _write_standards(self):
        config = self.cwd / ".bootgear" / "config"
        (config / "review-standard.md").write_text(
            "    ```text\n    Literal code example.\n    ```\n\n"
            "# review-standard\n\nseverities: [must, should]\ncutoff: must\n\n"
            "## R001 [must]\nFirst review rule.\n\n## R002 [should]\nSecond review rule.\n"
            "\n```md\n## R003 [must]\nExample rule.\n```\n"
            "\n<!--\n## R004 [must]\nCommented rule.\n-->\n"
        )
        (config / "test-standard.md").write_text(
            "# test-standard\n\nseverities: [must, should]\ncutoff: must\n\n"
            "## R001 [must]\nFirst test rule.\n"
        )

    def test_standard_files_add_the_standards_block_after_the_principles(self):
        self.ledger.write_text(ACTIVE_LEDGER)
        config = self.cwd / '.bootgear/config'
        cases = {
            'full': (None, None, STANDARDS_BLOCK),
            'review-only': ('test-standard.md', None, STANDARDS_BLOCK.rsplit('\n', 1)[0]),
            'test-only': ('review-standard.md', None, STANDARDS_BLOCK.split('\n', 1)[0] + '\n' + STANDARDS_BLOCK.rsplit('\n', 1)[1]),
            'empty': ('test-standard.md', '', STANDARDS_BLOCK.rsplit('\n', 1)[0]),
            'unreadable': ('test-standard.md', b'\xff\xfe', STANDARDS_BLOCK.rsplit('\n', 1)[0]),
            'heading-only': ('test-standard.md', '# test-standard\n', STANDARDS_BLOCK.rsplit('\n', 1)[0] + '\n[test-standard] .bootgear/config/test-standard.md'),
        }
        for case, (name, text, block) in cases.items():
            with self.subTest(case=case):
                self._write_standards()
                if name is not None:
                    if text is None:
                        (config / name).unlink()
                    elif isinstance(text, bytes):
                        (config / name).write_bytes(text)
                    else:
                        (config / name).write_text(text)
                expected = f'{RECALL}\n\n{block}'
                for source in ('startup', 'resume'):
                    self.assertEqual(self._context(source), expected)
                self.assertTrue(self._context('compact').endswith(expected))

    def test_active_ledger_adds_nudge_on_compact_with_goal_and_principles(self):
        self.ledger.write_text(ACTIVE_LEDGER)
        for source in ('startup', 'resume', 'compact'):
            with self.subTest(source=source):
                context = self._context(source)
                self.assertEqual('This session just compacted' in context, source == 'compact')
                self.assertTrue(context.endswith(RECALL), context)
                self.assertNotIn('Standards', context)

    def test_no_ledger_emits_identity_only(self):
        self._write_standards()
        for case, contents in (
            ('missing', None),
            ('closed', (ACTIVE_LEDGER + '\n## closed\nsucceeded\n').encode()),
            ('unreadable', b'\xff\xfe\x00bad-utf8'),
        ):
            with self.subTest(case=case):
                self.ledger.unlink(missing_ok=True)
                if contents is not None:
                    self.ledger.write_bytes(contents)
                for source in ('startup', 'resume', 'compact'):
                    with self.subTest(source=source):
                        self.assertEqual(self._context(source), IDENTITY)

    def test_closed_text_that_is_not_a_heading_keeps_the_ledger_active(self):
        self.ledger.write_text("## settlement\ngoal: the goal text\n\n## notes\nnot ## closed yet\n## closed-loop notes\n")
        context = self._context("compact")
        self.assertIn("This session just compacted", context)
        self.assertIn("the goal text", context)
