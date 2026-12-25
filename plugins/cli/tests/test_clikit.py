import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from bootgear_cli import clikit

from .clikit_test_support import _noop, _Run


class ResolveModeTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(clikit.ENV_MODE, None)
        r, w = os.pipe()
        self.pipe = os.fdopen(w, "w")
        self.addCleanup(self.pipe.close)
        self.addCleanup(os.close, r)
        self.file = self.enterContext(tempfile.TemporaryFile("w"))

    def test_all_sinks_default_to_prose(self):
        for env, flag, expected in (
            (None, None, "prose"), ("bogus", None, "prose"),
            ("json", None, "json"), ("prose", None, "prose"),
            ("prose", "json", "json"), ("json", "prose", "prose"),
        ):
            for stream in (self.pipe, self.file):
                with self.subTest(env=env, flag=flag, stream=stream), mock.patch.dict(os.environ):
                    if env is not None:
                        os.environ[clikit.ENV_MODE] = env
                    self.assertEqual(clikit.resolve_mode(flag == "json", flag == "prose", stream), expected)

    def test_argv_mode(self):
        os.environ[clikit.ENV_MODE] = "prose"
        self.assertEqual(clikit.argv_mode(["a", "--json"]), "json")
        os.environ[clikit.ENV_MODE] = "json"
        self.assertEqual(clikit.argv_mode(["a", "--prose"]), "prose")
        self.assertEqual(clikit.argv_mode(["a", "--json", "--prose"]), "json")

    def test_both_flags_through_run_exit_2(self):
        result = _Run(["a", "two", "--json", "--prose"], _noop)
        self.assertEqual(result.code, 2)
        self.assertEqual(result.err.splitlines()[0], "example: tool a two")
        for value in ("--json", "--prose", "exclusive"):
            self.assertIn(value, result.err.splitlines()[-1])


class CallerPathTest(unittest.TestCase):
    def test_caller_paths_expand_and_resolve(self):
        for cwd, value, expected in (
            ("/caller", "/abs/x", Path("/abs/x")), ("/caller", "rel/x", Path("/caller/rel/x")),
            ("/caller", "~/x", Path.home() / "x"), (None, "rel", Path.cwd() / "rel"),
        ):
            with self.subTest(cwd=cwd, value=value), mock.patch.dict(os.environ):
                os.environ.pop(clikit.ENV_CALLER_CWD, None)
                if cwd:
                    os.environ[clikit.ENV_CALLER_CWD] = cwd
                self.assertEqual(clikit.caller_path(value), expected)


class ParserWiringTest(unittest.TestCase):
    def test_related_bad_values_are_grouped_before_dispatch(self):
        catalog = clikit.Catalog(prog="tool", examples={"check": "check --role r1 --kind clean"})
        parser = clikit.parser_class(catalog)(prog="tool")
        leaf = parser.add_subparsers(dest="command", required=True).add_parser("check")
        leaf.add_argument("--role", choices=("r1", "r2"), required=True)
        leaf.add_argument("--kind", choices=("clean", "refuted"), required=True)
        dispatch = mock.Mock()
        error = io.StringIO()
        with contextlib.redirect_stderr(error), self.assertRaises(SystemExit):
            clikit.run(parser, catalog, lambda a: a.command,
                       ["check", "--role", "finder", "--kind", "agree"], dispatch)
        dispatch.assert_not_called()
        self.assertIn("finder", error.getvalue())
        self.assertIn("agree", error.getvalue())


class RefusalRenderingTest(unittest.TestCase):

    def test_restricted_leaves_are_omitted_from_the_footer_of_other_commands(self):
        examples = {"open": "open", "join": "join x", "send": "send x", "poll": "poll"}
        catalog = clikit.Catalog(prog="tool", examples=examples, restricted=frozenset({"open"}))
        for mode in ("json", "prose"):
            error = io.StringIO()
            with contextlib.redirect_stderr(error):
                clikit.render_refusal(catalog, "send", clikit.Refusal("bad"), mode)
            listed = (json.loads(error.getvalue())["error"]["commands"] if mode == "json" else
                      error.getvalue().splitlines()[1].removeprefix("commands: ").split(", "))
            self.assertEqual(sorted(listed), ["join", "poll"])
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            clikit.render_refusal(catalog, "open", clikit.Refusal("bad"), "json")
        self.assertEqual(sorted(json.loads(error.getvalue())["error"]["commands"]), ["join", "poll", "send"])

    def test_parse_error_json_uses_run_argv(self):
        for argv, command, values in (
            (["a", "one", "n", "--flag", "z"], "a one", ("--flag", "'z'", "choice")),
            (["a", "two", "--nope"], "a two", ("tool:", "unrecognized", "--nope")),
        ):
            with self.subTest(command=command):
                result = _Run([*argv, "--json"], _noop, {clikit.ENV_MODE: "prose"})
                self.assertEqual(result.code, 2)
                error = result.err_json()
                self.assertEqual(error["command"], command)
                for value in values:
                    self.assertIn(value, error["message"])
                self.assertEqual(error["problems"], [])
                self.assertIn("tool " + command, error["example"])
                self.assertIn("b", error["commands"])
                self.assertEqual(error["examples"]["b"], "tool b --json")
                self.assertNotIn("lines", error)

    def test_shell_token_through_run_names_the_first_token_last(self):
        for extra, token in ((["plain", ">out.txt", "|"], ">out.txt"), (["plain"], None)):
            with self.subTest(extra=extra):
                prose = _Run(["a", "two", *extra], _noop, {clikit.ENV_MODE: "prose"})
                self.assertEqual(prose.code, 2)
                last = prose.err.splitlines()[-1]
                if token:
                    self.assertIn("shell syntax", prose.err)
                    self.assertIn(token, last)
                    self.assertNotIn("|", last)
                else:
                    self.assertIn("unrecognized", last)
                    self.assertIn("plain", last)
                    self.assertNotIn("shell syntax", prose.err)
        error = _Run(["a", "two", ">out.txt", "--json"], _noop).err_json()
        [problem] = error["problems"]
        self.assertEqual(problem["kind"], "shell syntax")
        [item] = problem["items"]
        self.assertIn(">out.txt", item)

    def test_non_leaf_command_has_a_matching_example(self):
        prose = _Run(["a"], _noop, {clikit.ENV_MODE: "prose"})
        self.assertEqual(prose.code, 2)
        self.assertTrue(prose.err.splitlines()[-1].startswith("tool a: error: "))
        self.assertIn("example: tool a one <name> --flag x", prose.err)
        self.assertIn("commands: a one, a two, b", prose.err)
        self.assertIn("  tool a one <name> --flag x", prose.err)
        error = _Run(["a"], _noop, {clikit.ENV_MODE: "json"}).err_json()
        self.assertEqual(error["command"], "a")
        self.assertEqual(error["example"], "tool a one <name> --flag x")
        self.assertEqual(error["commands"], ["a one", "a two", "b"])

    def test_sys_exit_str_prose_and_json(self):
        def dispatch(args):
            sys.exit("bad ledger at /x")

        prose = _Run(["a", "two"], dispatch, {clikit.ENV_MODE: "prose"})
        self.assertEqual(prose.code, 1)
        self.assertEqual(prose.err.splitlines(), [
            "example: tool a two",
            "commands: a one, b",
            "  tool a one <name> --flag x",
            "  tool b --json",
            "bad ledger at /x",
        ])
        def buffered(args):
            print("context")
            dispatch(args)

        result = _Run(["b"], buffered, {clikit.ENV_MODE: "json"})
        self.assertEqual(result.code, 1)
        self.assertEqual(result.err_json()["lines"], ["context"])
        error = _Run(["a", "two"], dispatch, {clikit.ENV_MODE: "json"}).err_json()
        self.assertEqual(error["message"], "bad ledger at /x")
        self.assertEqual(error["command"], "a two")

    def test_grouped_refusal_prose_and_json(self):
        problems = [("", "loose"), ("missing section", "## todos"),
                    ("bad todo", "- [?] a"), ("missing section", "## pitches")]

        def dispatch(args):
            clikit.refuse("malformed ledger at /x: 4 problem(s)", problems, code=3)

        prose = _Run(["a", "two"], dispatch, {clikit.ENV_MODE: "prose"})
        self.assertEqual(prose.code, 3)
        self.assertEqual(prose.err.splitlines(), [
            "example: tool a two",
            "commands: a one, b",
            "  tool a one <name> --flag x",
            "  tool b --json",
            "malformed ledger at /x: 4 problem(s)",
            "  - loose",
            "  missing section (2):",
            "    - ## todos",
            "    - ## pitches",
            "  bad todo (1):",
            "    - - [?] a",
        ])
        json_run = _Run(["a", "two"], dispatch, {clikit.ENV_MODE: "json"})
        self.assertEqual(json_run.code, 3)
        self.assertEqual(json_run.err_json()["problems"], [
            {"kind": "", "items": ["loose"]},
            {"kind": "missing section", "items": ["## todos", "## pitches"]},
            {"kind": "bad todo", "items": ["- [?] a"]},
        ])

    def test_int_exit_passes_through_silently(self):
        result = _Run(["a", "two"], lambda args: sys.exit(4), {clikit.ENV_MODE: "json"})
        self.assertEqual(result.code, 4)
        self.assertEqual(result.err, "")


class ModeWiringTest(unittest.TestCase):
    def test_output_mode_and_legacy_json(self):
        seen = {}

        def dispatch(args):
            seen.update(mode=args.output_mode, json=args.json)

        _Run(["a", "two"], dispatch, {clikit.ENV_MODE: "json"})
        self.assertEqual(seen, {"mode": "json", "json": True})
        _Run(["a", "two"], dispatch, {clikit.ENV_MODE: "prose"})
        self.assertEqual(seen, {"mode": "prose", "json": False})

    def test_own_json_flag_is_not_the_mode_flag(self):
        seen = {}

        def dispatch(args):
            seen.update(mode=args.output_mode, json=args.json)
            print("own shape")

        result = _Run(["b", "--json"], dispatch, {clikit.ENV_MODE: "prose"})
        self.assertEqual(seen, {"mode": "prose", "json": True})
        self.assertEqual(result.out, "own shape\n")

    def test_own_json_flag_skips_capture_in_json_mode(self):
        result = _Run(["b", "--json"], lambda args: print('{"own":1}'),
                      {clikit.ENV_MODE: "json"})
        self.assertEqual(result.out, '{"own":1}\n')


class CaptureTest(unittest.TestCase):
    def test_lines_captured_and_next_lifted(self):
        def dispatch(args):
            print("line one")
            print("line two")
            print("next: tool save")

        result = _Run(["b"], dispatch, {clikit.ENV_MODE: "json"})
        self.assertIsNone(result.code)
        self.assertEqual(json.loads(result.out),
                         {"lines": ["line one", "line two"], "next": "tool save"})

    def test_int_exit_reraised_after_json(self):
        def dispatch(args):
            print("status: degraded")
            sys.exit(3)

        result = _Run(["b"], dispatch, {clikit.ENV_MODE: "json"})
        self.assertEqual(result.code, 3)
        self.assertEqual(json.loads(result.out), {"lines": ["status: degraded"]})

    def test_refusal_carries_buffered_lines(self):
        def dispatch(args):
            print("EXISTING")
            print("  q1 -> slug-a")
            clikit.refuse("restates an existing question")

        result = _Run(["b"], dispatch, {clikit.ENV_MODE: "json"})
        self.assertEqual(result.code, 1)
        self.assertEqual(result.out, "")
        error = result.err_json()
        self.assertEqual(error["message"], "restates an existing question")
        self.assertEqual(error["lines"], ["EXISTING", "  q1 -> slug-a"])


class EmitTest(unittest.TestCase):
    def _emit(self, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            clikit.emit(*args, **kwargs)
        return out.getvalue()

    def test_json_with_next(self):
        self.assertEqual(self._emit("json", {"id": "F1", "é": 1}, "FILE F1", "go"),
                         '{"id":"F1","é":1,"next":"go"}\n')

    def test_json_text_verbatim(self):
        self.assertEqual(self._emit("json", {}, "x", json_text='{\n  "a": 1\n}'),
                         '{\n  "a": 1\n}\n')

    def test_prose_lines_then_next(self):
        for lines, step, expected in ((["a", "b"], "go", "a\nb\nnext: go\n"), ("a", None, "a\n")):
            with self.subTest(lines=lines):
                self.assertEqual(self._emit("prose", {}, lines, step), expected)
                result = _Run(["b"], lambda args, text=expected: print(text, end=""), {clikit.ENV_MODE: "prose"})
                self.assertEqual(result.out, expected)


if __name__ == "__main__":
    unittest.main()
