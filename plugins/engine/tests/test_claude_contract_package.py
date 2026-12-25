import json
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parents[1]


class ClaudePackageContractTest(unittest.TestCase):
    def test_manifest_declares_required_peer_dependencies(self):
        manifest = json.loads(
            (PLUGIN_DIR / ".claude-plugin" / "plugin.json").read_text()
        )
        self.assertEqual(manifest["dependencies"],
                         ["cli", "converge", "spec", "test", "review", "advisor", "memory-ledger", "deputy"])

    def test_session_recall_runs_on_startup_clear_and_compact(self):
        hooks = json.loads((PLUGIN_DIR / "hooks" / "hooks.json").read_text())["hooks"]
        question_hook = hooks["PreToolUse"][0]
        self.assertEqual(question_hook["matcher"], "^AskUserQuestion$")
        self.assertEqual(question_hook["hooks"][0]["onFailure"], "block")
        self.assertIn("--handler question_boundary", question_hook["hooks"][0]["command"])
        self.assertEqual(
            [(entry["matcher"], [h["command"] for h in entry["hooks"]])
             for entry in hooks["SessionStart"]],
            [("startup|clear|compact",
              ['"${CLAUDE_PLUGIN_ROOT}/hooks/gear" --host claude adapter --handler session_recall --matcher-pattern \'startup|clear|compact\''])],
        )
        self.assertIn("PreCompact", hooks)
        self.assertIn("PostCompact", hooks)
        for event in ("PreCompact", "PostCompact"):
            self.assertEqual(hooks[event][0]["matcher"], "manual|auto")
            self.assertIn(
                "--handler compaction_observe --matcher-pattern 'manual|auto'",
                hooks[event][0]["hooks"][0]["command"],
            )
        self.assertEqual(
            hooks["Stop"][0]["hooks"][0]["command"],
            '"${CLAUDE_PLUGIN_ROOT}/hooks/gear" --host claude adapter --handler stop_reminder --matcher-pattern ""',
        )
        post_tool_commands = [
            hook["command"]
            for group in hooks["PostToolUse"]
            for hook in group["hooks"]
        ]
        self.assertEqual(
            post_tool_commands,
            ['"${CLAUDE_PLUGIN_ROOT}/hooks/gear" --host claude adapter --handler state_nudge --matcher-pattern \'.*\''],
        )
        self.assertEqual(
            [entry["matcher"] for entry in hooks["PostToolUse"]],
            [".*"],
        )
