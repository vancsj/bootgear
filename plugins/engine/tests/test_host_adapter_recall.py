import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from host_adapter_test_support import PLUGIN_DIR, REPO_ROOT, clean_env


class SessionRecallAdapterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="host-adapter-session-recall-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "home"
        self.cwd = Path(tmp.name) / "project"
        self.session_dir = self.home / ".bootgear" / "session"
        self.session_dir.mkdir(parents=True)
        (self.cwd / ".bootgear" / "config").mkdir(parents=True)
        (self.cwd / ".bootgear" / "config" / "principles.md").write_text("- project rule\n")
        self.ledger = self.session_dir / "fixture-claude.md"
        self.extra_env: dict[str, str] = {}

    def _invoke(self, source: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                str(PLUGIN_DIR / "hooks" / "adapter.py"),
                "--handler",
                "session_recall",
                "--matcher-pattern",
                "startup|clear|compact",
            ],
            input=json.dumps({
                "session_id": "fixture-claude",
                "cwd": str(cwd or self.cwd),
                "hook_event_name": "SessionStart",
                "source": source,
            }),
            capture_output=True,
            text=True,
            env={**clean_env(), "HOME": str(self.home), "CLAUDE_PLUGIN_ROOT": str(PLUGIN_DIR), "BOOTGEAR_HOST": "claude", **self.extra_env},
            check=False,
        )

    def _run(self, source: str = "compact") -> str:
        result = self._invoke(source)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def _context(self, source: str = "compact") -> str:
        return json.loads(self._run(source))["hookSpecificOutput"]["additionalContext"]

    ACTIVE_LEDGER = "## settlement\ngoal: the goal text\n"
    GOAL_AND_PRINCIPLES = (
        "This run's /goal:\nthe goal text\n\n"
        "Merged principles (user/project/task):\n[project]\n- project rule"
    )
    STANDARDS_BLOCK = (
        "Standards (read each file in full before you judge or write):\n"
        "[review-standard] .bootgear/config/review-standard.md: R001 [must], R002 [should]\n"
        "[test-standard] .bootgear/config/test-standard.md: R001 [must]"
    )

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

    def _user_principles(self, folder: Path, text: str) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "principles.md").write_text(text)

    def test_config_dir_principles_win_over_home(self):
        self.ledger.write_text(self.ACTIVE_LEDGER)
        base = self.home / '.claude'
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
                self.extra_env = {'CLAUDE_CONFIG_DIR': str(profile)} if configured else {}
                context = self._context('startup')
                self.assertIn('the goal text', context)
                if expected:
                    self.assertIn(expected, context)
                else:
                    self.assertNotIn('[user]', context)
                if case in ('profile', 'blank'):
                    self.assertNotIn('home rule', context)

    def test_standard_files_add_the_standards_block_after_the_principles(self):
        self.ledger.write_text(self.ACTIVE_LEDGER)
        config = self.cwd / '.bootgear/config'
        cases = {
            'full': (None, None, self.STANDARDS_BLOCK),
            'review-only': ('test-standard.md', None, self.STANDARDS_BLOCK.rsplit('\n', 1)[0]),
            'test-only': ('review-standard.md', None, self.STANDARDS_BLOCK.split('\n', 1)[0] + '\n' + self.STANDARDS_BLOCK.rsplit('\n', 1)[1]),
            'empty': ('test-standard.md', '', self.STANDARDS_BLOCK.rsplit('\n', 1)[0]),
            'unreadable': ('test-standard.md', b'\xff\xfe', self.STANDARDS_BLOCK.rsplit('\n', 1)[0]),
            'heading-only': ('test-standard.md', '# test-standard\n', self.STANDARDS_BLOCK.rsplit('\n', 1)[0] + '\n[test-standard] .bootgear/config/test-standard.md'),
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
                expected = f'{self.GOAL_AND_PRINCIPLES}\n\n{block}'
                for source in ('startup', 'clear'):
                    self.assertEqual(self._context(source), expected)
                self.assertTrue(self._context('compact').endswith(expected))

    def test_active_ledger_adds_the_nudge_on_compact_only(self):
        self.ledger.write_text(self.ACTIVE_LEDGER)
        for source in ('startup', 'clear', 'compact'):
            with self.subTest(source=source):
                context = self._context(source)
                self.assertEqual('This session just compacted' in context, source == 'compact')
                self.assertTrue(context.endswith(self.GOAL_AND_PRINCIPLES), context)
                self.assertNotIn('Standards', context)

    def test_repo_hook_output_fits_the_limit(self):
        for host, session, matcher, root_variable in (
            ('claude', 'fixture-claude', 'startup|clear|compact', 'CLAUDE_PLUGIN_ROOT'),
            ('codex', '00000000-0000-4000-8000-000000000001',
             '^(startup|resume|clear|compact|fork)$', 'PLUGIN_ROOT'),
        ):
            with self.subTest(host=host):
                (self.session_dir / f'{session}.md').write_text(self.ACTIVE_LEDGER)
                result = subprocess.run(
                    [sys.executable, str(PLUGIN_DIR / 'hooks/adapter.py'), '--handler', 'session_recall',
                     '--matcher-pattern', matcher],
                    input=json.dumps({'session_id': session, 'cwd': str(REPO_ROOT),
                                      'hook_event_name': 'SessionStart', 'source': 'startup'}),
                    capture_output=True, text=True, check=False,
                    env={**clean_env(), 'HOME': str(self.home), root_variable: str(PLUGIN_DIR),
                         'BOOTGEAR_HOST': host})
                self.assertEqual(result.returncode, 0, result.stderr)
                context = json.loads(result.stdout)['hookSpecificOutput']['additionalContext']
                self.assertIn('Standards (read each file in full before you judge or write):', context)
                self.assertLess(len(context), 10000)

    def test_no_ledger_prints_nothing(self):
        self._write_standards()
        for case, contents in (
            ('missing', None),
            ('closed', (self.ACTIVE_LEDGER + '\n## closed\nsucceeded\n').encode()),
            ('unreadable', b'\xff\xfe\x00bad-utf8'),
        ):
            with self.subTest(case=case):
                self.ledger.unlink(missing_ok=True)
                if contents is not None:
                    self.ledger.write_bytes(contents)
                for source in ('startup', 'clear', 'compact'):
                    with self.subTest(source=source):
                        self.assertEqual(self._run(source), '')

    def test_closed_text_that_is_not_a_heading_keeps_the_ledger_active(self):
        self.ledger.write_text("## settlement\ngoal: the goal text\n\n## notes\nnot ## closed yet\n## closed-loop notes\n")
        context = self._context()
        self.assertIn("This session just compacted", context)
        self.assertIn("the goal text", context)
