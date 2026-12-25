"""Output mode, refusals and `next` for ledger.py (clikit wiring).

Every run is a subprocess against temp ledger roots, so stdout is a real pipe;
prose is the default unless a test requests JSON explicitly.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "scripts"
LEDGER = SCRIPTS / "ledger.py"
GEAR = PLUGIN.parents[1] / "plugins" / "cli" / "bin" / "gear"

# `new` signs with this Claude id when the host did not set one, also in a Codex shell.
# Set before `PROGRAM` is built: the host adds `--host claude` to it.
os.environ.setdefault("CLAUDE_CODE_SESSION_ID", "output-test-session")
os.environ["BOOTGEAR_HOST"] = "claude"

sys.path.insert(0, str(SCRIPTS))
import ledger as ledger_cli
from bootgear_cli import clikit

PROGRAM = ledger_cli.CATALOG.prog


def _git_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)


class LedgerOutputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = Path(tempfile.mkdtemp(prefix="memory-ledger-output-"))
        self.home = self.temp / "home"
        self.home.mkdir()
        self.shared = self.temp / "shared"
        self.local = self.temp / "local"
        self.deputy = self.temp / "deputy"
        _git_repo(self.shared)
        _git_repo(self.local)
        _git_repo(self.deputy)

    def env(self, **extra: str) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items()
               if k not in (clikit.ENV_MODE, clikit.ENV_PROG, clikit.ENV_CALLER_CWD)}
        env.update(HOME=str(self.home), LEDGER_ROOT=str(self.shared),
                   LEDGER_LOCAL_ROOT=str(self.local), LEDGER_DEPUTY_ROOT=str(self.deputy))
        env.update(extra)
        return env

    def run_pipe(self, *args: str, entry: str = "direct", **env: str) -> subprocess.CompletedProcess[str]:
        command = [str(GEAR), "--host", "codex", "memory-ledger", "ledger"] if entry == "gear" else [sys.executable, str(LEDGER)]
        return subprocess.run([*command, *args], cwd=self.temp,
                              env=self.env(**env), capture_output=True, text=True, check=False)

    def run_file(self, *args: str) -> tuple[int, str, str]:
        out = self.temp / "stdout.txt"
        with out.open("w") as handle:
            result = subprocess.run([sys.executable, str(LEDGER), *args], cwd=self.temp,
                                    env=self.env(), stdout=handle, stderr=subprocess.PIPE,
                                    text=True, check=False)
        return result.returncode, out.read_text(), result.stderr

    def seed(self, slug: str = "tech/seeded", question: str = "Which colour is the sky?",
             *extra: str) -> None:
        result = self.run_pipe(
            "new", slug, "--local", "--q", question, "--claim", "The sky is blue.",
            "--because", "Look up.", "--evidence", "true", "--as", "author-a", *extra)
        self.assertEqual(result.returncode, 0, result.stderr)

    # -- pipe default -------------------------------------------------------

    def test_list_with_json_prints_lines_object(self) -> None:
        self.seed()
        result = self.run_pipe("list", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(set(data), {"lines"})
        self.assertTrue(any("tech/seeded" in line for line in data["lines"]))

    def test_sign_lifts_save_next(self) -> None:
        cases = (("direct-sign-json", "direct", "sign", "--json"),
                 ("direct-new-prose", "direct", "new", "--prose"),
                 ("gear-new-prose", "gear", "new", "--prose"))
        for case, entry, command, mode in cases:
            with self.subTest(case=case):
                slug = "tech/" + case
                if command == "sign":
                    self.seed(slug)
                    args = ("sign", slug, "a1", "--as", "verifier-b")
                else:
                    args = ("--host", "codex" if entry == "gear" else "claude", "--session-id", "author-fixture",
                            "new", slug, "--local", "--q", "Which save command handles " + case + "?", "--anyway",
                            "--claim", "The wrapper names itself in next.", "--because", "The CLI owns next.", "--evidence", "true")
                result = self.run_pipe(*args, mode, entry=entry)
                self.assertEqual(result.returncode, 0, result.stderr)
                prog = shlex.join([str(GEAR), "--host", "codex", "memory-ledger", "ledger"]) if entry == "gear" else PROGRAM
                if mode == "--json":
                    data = json.loads(result.stdout)
                    self.assertEqual(data["next"], f"{prog} save")
                    self.assertFalse(any(line.startswith("next:") for line in data["lines"]))
                else:
                    self.assertEqual(result.stdout.splitlines()[-1], f"next: {prog} save")

    def test_deputy_writes_print_a_scoped_save(self) -> None:
        for host in ("claude", "codex"):
            env = {"BOOTGEAR_HOST": host}
            slug = f"decisions/{host}-probe"
            seeded = self.run_pipe(
                "--session-id", "author-fixture", "new", slug, "--deputy",
                "--q", f"How should {host} run?", "--claim", "Use the fixture.",
                "--because", "The fixture supplies the config.", "--evidence", "true",
                "--json", **env)
            self.assertEqual(seeded.returncode, 0, seeded.stderr)
            signed = self.run_pipe(
                f"--deputy-root={self.deputy}", "--session-id", "verifier-fixture", "sign", slug, "a1",
                "--only", "deputy", "--json", **env)
            for command, result in (("new", seeded), ("sign", signed)):
                with self.subTest(host=host, command=command):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(shlex.split(json.loads(result.stdout)["next"])[-3:],
                                     ["save", "--only", "deputy"])
            self.assertIn(f"--deputy-root={self.deputy}", shlex.split(json.loads(signed.stdout)["next"]))

    def test_mint_hint_uses_the_explicit_deputy_root(self) -> None:
        override = self.temp / "deputy's override"
        _git_repo(override)
        for host in ("claude", "codex"):
            with self.subTest(host=host):
                result = self.run_pipe(f"--deputy-root={override}", "resolve",
                                       "What is the fixture policy?", BOOTGEAR_HOST=host)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"--deputy-root={shlex.quote(str(override))} rules --only deputy",
                              result.stdout)
                single = self.run_pipe(f"--deputy-root={override}", "resolve", "What is the fixture policy?",
                                       BOOTGEAR_HOST=host, LEDGER_ROOT=str(self.temp / "missing"))
                self.assertEqual(single.returncode, 0, single.stderr)
                self.assertIn(f"--deputy-root={shlex.quote(str(override))} before `new`", single.stdout)

    def test_resolve_exact_names_show_next(self) -> None:
        self.seed()
        cases = (("exact", "tech/seeded", True), ("fuzzy", "sky colour question", False))
        for case, query, exact in cases:
            with self.subTest(case=case):
                result = self.run_pipe("resolve", query, "--json")
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)
                if exact:
                    self.assertEqual(data["next"], f"{PROGRAM} show tech/seeded")
                    self.assertTrue(any(line.startswith("EXACT") for line in data["lines"]))
                else:
                    self.assertNotIn("next", data)

    def test_resolve_exact_follows_a_cached_redirect(self) -> None:
        self.seed()
        self.seed("tech/moved", "Where did the moved entry go?")
        path = self.local / "tech" / "moved.md"
        lines = path.read_text().splitlines()
        path.write_text("\n".join([*lines[:2], "USE: tech/seeded", *lines[2:]]) + "\n")
        self.assertEqual(self.run_pipe("list").returncode, 0)   # re-index into the cache
        result = self.run_pipe("resolve", "tech/moved", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["next"], f"{PROGRAM} show tech/seeded")
        redirect = next(line for line in data["lines"] if "USE-redirect" in line)
        self.assertIn("tech/moved", redirect)

    def test_list_without_flag_on_a_pipe_prints_prose(self) -> None:
        self.seed()
        for case, run in (("pipe", self.run_pipe), ("file", self.run_file)):
            with self.subTest(case=case):
                result = run("list")
                code, out, err = (result.returncode, result.stdout, result.stderr) if case == "pipe" else result
                self.assertEqual(code, 0, err)
                self.assertIn("tech/seeded", out)
                with self.assertRaises(json.JSONDecodeError):
                    json.loads(out)

    # -- own_json commands --------------------------------------------------

    def test_doctor_json_keeps_legacy_shape_and_exit_codes(self) -> None:
        cases = (("configured", (), 0),
                 ("unconfigured", ("--root", str(self.temp / "no-shared"), "--local-root", str(self.temp / "no-local")), 3))
        for entry in ("direct", "gear"):
            for status, args, code in cases:
                with self.subTest(entry=entry, status=status):
                    result = self.run_pipe(*args, "doctor", "--json", entry=entry)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["status"], status)

    def test_doctor_without_flag_on_a_pipe_prints_prose(self) -> None:
        self.assertTrue(os.access(GEAR, os.X_OK))
        cases = (("configured", (), 0, "failure(s)"),
                 ("unconfigured", ("--root", str(self.temp / "no-shared"), "--local-root", str(self.temp / "no-local")), 1, "FAIL  shared ledger"))
        for entry in ("direct", "gear"):
            for case, args, code, fragment in cases:
                with self.subTest(entry=entry, case=case):
                    result = self.run_pipe(*args, "doctor", entry=entry)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertIn(fragment, result.stdout)
                    with self.assertRaises(json.JSONDecodeError):
                        json.loads(result.stdout)

    # -- refusals -----------------------------------------------------------

    def test_already_asked_new_refusal_carries_existing_list(self) -> None:
        self.seed()
        result = self.run_pipe(
            "new", "tech/again", "--local", "--q", "Which colour is the sky?",
            "--claim", "Blue.", "--because", "Again.", "--evidence", "true",
            "--as", "author-a", "--json")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        error = json.loads(result.stderr)["error"]
        self.assertEqual(error["command"], "new")
        self.assertTrue(any(line.startswith("EXISTING") for line in error["lines"]))
        self.assertTrue(any("tech/seeded" in line for line in error["lines"]))
        kinds = [p["kind"] for p in error["problems"]]
        self.assertEqual(kinds, ["restates an existing question"])

    def test_new_without_ledger_flag_prints_example(self) -> None:
        args = ("new", "tech/x", "--q", "q?", "--claim", "c.", "--because", "b.",
                "--evidence", "true")
        piped = self.run_pipe(*args, "--json")
        self.assertEqual(piped.returncode, 1)
        error = json.loads(piped.stderr)["error"]
        self.assertIn("say which ledger", error["message"])
        self.assertEqual(error["example"], f"{PROGRAM} {ledger_cli.EXAMPLES['new']}")
        self.assertIn("resolve", error["examples"])

        code, _, err = self.run_file(*args)
        self.assertEqual(code, 1)
        lines = err.splitlines()
        self.assertEqual(lines[0], f"example: {PROGRAM} {ledger_cli.EXAMPLES['new']}")
        self.assertTrue(lines[-1].startswith("say which ledger"), err)
        self.assertTrue(any(line.startswith("commands: ") for line in lines))
        self.assertIn(f"  {PROGRAM} {ledger_cli.EXAMPLES['show']}", lines)

    def test_new_collects_every_problem_before_running_evidence(self) -> None:
        marker = self.temp / "ran"
        claim = " ".join(["word"] * 60)
        result = self.run_pipe(
            "new", "tech/bad", "--shared", "--q", "Does a bad new refuse once?",
            "--claim", claim, "--because", "b.",
            "--evidence", f"touch {marker}; ls /Users/someone/x", "--as", "author-a",
            "--prose")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(marker.exists(), "an Evidence line ran before the refusal")
        self.assertNotIn("ran, exit", result.stdout)
        self.assertIn("claim too long (1):", result.stderr)
        self.assertIn("hardcoded personal path (1):", result.stderr)
        self.assertIn("claim is 60 words", result.stderr)
        self.assertIn("/Users/someone/x", result.stderr)
        self.assertFalse((self.shared / "tech" / "bad.md").exists())

    # -- catalog drift ------------------------------------------------------

    def test_examples_cover_every_leaf_and_parse(self) -> None:
        parser = ledger_cli.build_parser()
        self.assertEqual(set(ledger_cli.EXAMPLES), set(clikit.leaf_commands(parser)))
        for command, example in ledger_cli.EXAMPLES.items():
            args, extra = parser.parse_known_args(shlex.split(example))
            self.assertEqual(extra, [], example)
            self.assertEqual(args.cmd, command)
        self.assertEqual(ledger_cli.CATALOG.capture, frozenset(ledger_cli.EXAMPLES))
        self.assertTrue(set(ledger_cli.CATALOG.frequent) <= set(ledger_cli.EXAMPLES))
        self.assertTrue(ledger_cli.SAVE_NEXT <= set(ledger_cli.EXAMPLES))


if __name__ == "__main__":
    unittest.main()
