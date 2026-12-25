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

from .clikit_test_support import CATALOG, EXAMPLES, _noop, _parser, _Run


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
        self.assertEqual(clikit.resolve_mode(False, False, self.pipe), "prose")
        self.assertEqual(clikit.resolve_mode(False, False, self.file), "prose")

    def test_stream_without_fileno_is_prose(self):
        self.assertEqual(clikit.resolve_mode(False, False, io.StringIO()), "prose")

    def test_env_beats_stream(self):
        os.environ[clikit.ENV_MODE] = "prose"
        self.assertEqual(clikit.resolve_mode(False, False, self.pipe), "prose")
        os.environ[clikit.ENV_MODE] = "json"
        self.assertEqual(clikit.resolve_mode(False, False, self.file), "json")

    def test_bogus_env_is_ignored(self):
        os.environ[clikit.ENV_MODE] = "bogus"
        self.assertEqual(clikit.resolve_mode(False, False, self.pipe), "prose")
        self.assertEqual(clikit.resolve_mode(False, False, self.file), "prose")

    def test_flag_beats_env(self):
        os.environ[clikit.ENV_MODE] = "prose"
        self.assertEqual(clikit.resolve_mode(True, False, self.file), "json")
        os.environ[clikit.ENV_MODE] = "json"
        self.assertEqual(clikit.resolve_mode(False, True, self.pipe), "prose")

    def test_both_flags_refuse_with_exit_2(self):
        with self.assertRaises(clikit.Refusal) as ctx:
            clikit.resolve_mode(True, True, self.pipe)
        self.assertEqual(ctx.exception.code, 2)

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
        with mock.patch.dict(os.environ, {clikit.ENV_CALLER_CWD: "/caller"}):
            for value, expected in (("/abs/x", Path("/abs/x")), ("rel/x", Path("/caller/rel/x")),
                                    ("~/x", Path.home() / "x")):
                with self.subTest(value=value):
                    self.assertEqual(clikit.caller_path(value), expected)

    def test_relative_without_caller_cwd_joins_cwd(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(clikit.ENV_CALLER_CWD, None)
            self.assertEqual(clikit.caller_path("rel"), Path(os.getcwd()) / "rel")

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

    def test_leaf_help_includes_its_runnable_example(self):
        result = _Run(["a", "one", "--help"], _noop)
        self.assertEqual(result.code, 0)
        self.assertIn("example: tool a one <name> --flag x", result.out)
        self.assertIn("{x,y}", result.out)

    def test_group_help_uses_a_matching_leaf_example(self):
        result = _Run(["a", "--help"], _noop)
        self.assertEqual(result.code, 0)
        self.assertIn("example: tool a one <name> --flag x", result.out)

    def test_leaf_commands_walks_nested_subparsers(self):
        self.assertEqual(set(clikit.leaf_commands(_parser())), set(EXAMPLES))

    def test_mode_flags_added_and_own_json_kept(self):
        leaves = clikit.leaf_commands(_parser())
        for name, leaf in leaves.items():
            self.assertIn("--prose", leaf._option_string_actions, name)
            self.assertIn("--json", leaf._option_string_actions, name)
        self.assertEqual(leaves["b"]._option_string_actions["--json"].help, "own json")

    def test_display_prog_honours_env(self):
        with mock.patch.dict(os.environ, {clikit.ENV_PROG: "/p/scripts/tool"}):
            self.assertEqual(CATALOG.command("a two"), "/p/scripts/tool a two")


class RefusalRenderingTest(unittest.TestCase):
    def test_short_alternative_list_prefers_the_same_command_group(self):
        examples = {f"other c{index}": f"other c{index}" for index in range(8)}
        examples.update({"state transition": "state transition --to done", "state current": "state current"})
        catalog = clikit.Catalog(prog="tool", examples=examples)
        error = io.StringIO()
        with contextlib.redirect_stderr(error):
            clikit.render_refusal(catalog, "state transition", clikit.Refusal("bad destination"), "json")
        alternatives = json.loads(error.getvalue())["error"]["commands"]
        self.assertEqual(alternatives[0], "state current")
        self.assertLessEqual(len(alternatives), 5)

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

    def test_parse_error_prose(self):
        result = _Run(["a", "one", "n"], _noop, {clikit.ENV_MODE: "prose"})
        self.assertEqual(result.code, 2)
        lines = result.err.splitlines()
        self.assertEqual(lines[:3], [
            "example: tool a one <name> --flag x",
            "commands: a two, b",
            "  tool b --json",
        ])
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[-1].startswith("tool a one: error:"))
        for value in ("required", "--flag"):
            self.assertIn(value, lines[-1])
        self.assertNotIn("usage:", result.err)

    def test_parse_error_json_uses_run_argv(self):
        result = _Run(["a", "one", "n", "--flag", "z", "--json"], _noop,
                      {clikit.ENV_MODE: "prose"})
        self.assertEqual(result.code, 2)
        error = result.err_json()
        self.assertEqual(error["command"], "a one")
        for value in ("--flag", "'z'", "choice"):
            self.assertIn(value, error["message"])
        self.assertEqual(error["problems"], [])
        self.assertEqual(error["example"], "tool a one <name> --flag x")
        self.assertEqual(error["commands"], ["a two", "b"])
        self.assertEqual(error["examples"], {"b": "tool b --json"})
        self.assertNotIn("lines", error)

    def test_unrecognized_arguments_arrive_on_root(self):
        result = _Run(["a", "two", "--nope"], _noop, {clikit.ENV_MODE: "json"})
        self.assertEqual(result.code, 2)
        error = result.err_json()
        self.assertEqual(error["command"], "a two")
        self.assertTrue(error["message"].startswith("tool:"))
        for value in ("unrecognized", "--nope"):
            self.assertIn(value, error["message"])

    def test_shell_token_through_run_names_the_first_token_last(self):
        prose = _Run(["a", "two", "plain", ">out.txt", "|"], _noop, {clikit.ENV_MODE: "prose"})
        self.assertEqual(prose.code, 2)
        self.assertEqual(prose.err.splitlines()[-2], "  shell syntax (1):")
        self.assertTrue(prose.err.splitlines()[-1].startswith("    - "))
        self.assertIn(">out.txt", prose.err.splitlines()[-1])
        self.assertNotIn("|", prose.err.splitlines()[-1])
        error = _Run(["a", "two", ">out.txt", "--json"], _noop).err_json()
        [problem] = error["problems"]
        self.assertEqual(problem["kind"], "shell syntax")
        [item] = problem["items"]
        self.assertIn(">out.txt", item)

    def test_plain_extra_through_run_has_no_shell_problem(self):
        result = _Run(["a", "two", "plain"], _noop, {clikit.ENV_MODE: "prose"})
        self.assertEqual(result.code, 2)
        self.assertTrue(result.err.splitlines()[-1].startswith("tool:"))
        for value in ("unrecognized", "plain"):
            self.assertIn(value, result.err.splitlines()[-1])

    def test_shell_token_through_parse_args_uses_the_explicit_argv(self):
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["tool", "a", "two", ">elsewhere"]), \
                contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            _parser().parse_args(["a", "two", "|tail"])
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(err.getvalue().splitlines()[-2], "  shell syntax (1):")
        self.assertTrue(err.getvalue().splitlines()[-1].startswith("    - "))
        self.assertIn("|tail", err.getvalue().splitlines()[-1])
        self.assertNotIn(">elsewhere", err.getvalue().splitlines()[-1])

    def test_shell_token_of_one_parse_does_not_leak_into_the_next(self):
        parser = _parser()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(["a", "two", "|tail"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            parser.parse_args(["no-such-command"])
        self.assertNotIn("shell syntax", err.getvalue())

    def test_plain_extra_through_parse_args_has_no_shell_problem(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
            _parser().parse_args(["a", "two", "plain"])
        self.assertEqual(raised.exception.code, 2)
        self.assertTrue(err.getvalue().splitlines()[-1].startswith("tool:"))
        for value in ("unrecognized", "plain"):
            self.assertIn(value, err.getvalue().splitlines()[-1])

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

    def test_refusal_ends_with_the_message_and_its_problems(self):
        def dispatch(args):
            clikit.refuse("bad ledger", [("missing section", "## todos")])

        lines = _Run(["a", "two"], dispatch, {clikit.ENV_MODE: "prose"}).err.splitlines()
        self.assertEqual(lines[-3:], ["bad ledger", "  missing section (1):", "    - ## todos"])
        self.assertTrue(all(line.startswith(("example: ", "commands: ", "  tool ")) for line in lines[:-3]))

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

    def test_prose_mode_is_not_captured(self):
        result = _Run(["b"], lambda args: print("line"), {clikit.ENV_MODE: "prose"})
        self.assertEqual(result.out, "line\n")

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

    def test_sys_exit_str_carries_buffered_lines(self):
        def dispatch(args):
            print("context")
            sys.exit("refused")

        result = _Run(["b"], dispatch, {clikit.ENV_MODE: "json"})
        self.assertEqual(result.code, 1)
        self.assertEqual(result.err_json()["lines"], ["context"])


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
        self.assertEqual(self._emit("prose", {}, ["a", "b"], "go"), "a\nb\nnext: go\n")
        self.assertEqual(self._emit("prose", {}, "a"), "a\n")


if __name__ == "__main__":
    unittest.main()
