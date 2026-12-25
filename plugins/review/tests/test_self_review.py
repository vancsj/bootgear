import json
import os
import subprocess
import unittest

from self_review_test_support import COMMAND, SelfReviewTestCase


class SelfReviewTest(SelfReviewTestCase):
    def test_empty_status_is_successful_and_creates_nothing(self):
        status = self.call("status")
        self.assertFalse(status["record_exists"])
        self.assertEqual(status["checkpoints"], [])
        self.assertFalse(self.task.exists())

    def test_checkpoint_result_identifies_author_record(self):
        self.assertEqual(self.open()["check_kind"], "author-record")
        self.assertEqual(self.record(1, "clean")["check_kind"], "author-record")
        result = subprocess.run([*COMMAND, "status", "--task-folder", str(self.task), "--prose"],
                                text=True, capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Outcome: clean (author-reported)", result.stdout)

    def test_writing_sentence_limits_include_the_boundary(self):
        sentence = ("Read the guide and check each setting before you start the service "
                    "on the shared test system for this task")
        description = ("The service shows the latest result and gives the author a clear next action "
                       "after each check of the selected files in the current task")
        linked = ("Read the [guide](https://example.com/a.long/path?section=setup) and check each setting "
                  "before you run `service.start --mode fast` on the shared test system for this new task")
        cases = [
            ("procedure-boundary", sentence + ".", "procedure", []),
            ("procedure-over", sentence + " today.", "procedure", [(1, 21, 20)]),
            ("description-boundary", description + ".", "description", []),
            ("description-over", description + " today.", "description", [(1, 26, 25)]),
            ("links-and-fences", "# " + "A heading with many words " * 8 + "\n\n"
             "```text\n" + "This is code with many words " * 8 + "\n```\n\n"
             "~~~shell\n" + "This is also code with many words " * 8 + "\n~~~\n\n" + linked + ".", "procedure", []),
            ("visible-link-text", linked + " today.", "procedure", [(1, 21, 20)]),
            ("hyphen", sentence.replace("shared test", "shared-test") + " today.", "procedure", []),
            ("short-parentheses", ("Read the guide and check each setting (if the service is ready) before you start "
             "the service on the shared system for this task."), "procedure", []),
            ("colon-list", sentence + ":\n- Read the report.", "procedure", []),
            ("long-parentheses", ("Read the guide (the service shows the latest result and gives the author "
             "a clear next action after each check of the selected files)."), "procedure", [(1, 21, 20)]),
            ("parentheses-over", ("Read the guide and check each setting (if ready) before you start the service "
             "on the shared test system for this task."), "procedure", [(1, 21, 20)]),
            ("colon-prose", sentence + ": read the report.", "procedure", [(1, 23, 20)]),
        ]
        first = "Read the guide and check each setting before you start."
        second = "Run the service on the shared test system for this task."
        for marker in ("*", "__"):
            cases += [("emphasis-pass-" + marker, f"{marker}{first}{marker} {second}", "procedure", []),
                      ("emphasis-over-" + marker, f"{marker}{sentence} today.{marker} Read it.", "procedure", [(1, 21, 20)])]
        for case, markdown, kind, expected in cases:
            with self.subTest(case=case):
                source = self.writing_file(markdown + "\n")
                report = self.writing_check([source], kind, expected=int(bool(expected)))
                self.assertEqual(report["outcome"], "needs-reading" if expected else "passed")
                self.assertEqual(report["diagnostics"], [])
                self.assertEqual([(item["line"], item["words"], item["limit"]) for item in report["findings"]], expected)
                for item in report["findings"]:
                    self.assertEqual(item["path"], str(source))
                    self.assertNotIn("https://", item["text"])
                if case in ("procedure-over", "description-over"):
                    self.assertEqual(report["findings"][0]["text"], markdown)

    def test_writing_preserves_wrapped_list_and_table_locations_and_groups_files(self):
        start = "Read the guide and check each setting before you start"
        end = "the service on the shared test system for this task today."
        sentence = start + " " + end
        source = self.writing_file("# Guide\n\n" + start + "\n" + end + "\n\n"
                                   "- " + start + "\n  " + end + "\n\n"
                                   "| Action | Note |\n| --- | --- |\n| " + sentence + " | Read it. |\n")
        other = self.writing_file(sentence + "\n", "notes.md")
        report = self.writing_check([source, other], expected=1)
        self.assertEqual(report["checked_files"], [str(source), str(other)])
        self.assertEqual([(item["path"], item["line"], item["words"], item["limit"])
                          for item in report["findings"]],
                         [(str(source), 3, 21, 20), (str(source), 6, 21, 20),
                          (str(source), 11, 21, 20), (str(other), 1, 21, 20)])
        self.assertEqual({item["text"] for item in report["findings"]}, {sentence})

        cases = (("single-column", "| Guide |\n| --- |\n| " + sentence + " |\n", 3),
                 ("wrapped-link", "[Read it.\n" + sentence + "](https://example.com/guide)\n", 2))
        for case, markdown, line in cases:
            with self.subTest(case=case):
                source = self.writing_file(markdown)
                report = self.writing_check([source], expected=1)
                self.assertEqual([(item["line"], item["words"]) for item in report["findings"]], [(line, 21)])

    def test_writing_excludes_list_fences_and_keeps_following_prose(self):
        sentence = ("Read the guide and check each setting before you start the service "
                    "on the shared test system for this task today.")
        sample = ("Run the service and inspect each new setting before you send the check result "
                  "to the team on the shared system for this task.")
        cases = []
        for fence in ("```", "~~~"):
            cases.append(("list-" + fence, "1. Read the report.\n\n    " + fence + "text\n    "
                          + sentence + "\n\n    " + fence + "\n", "\n    " + sentence + "\n", 8))
            for prefix in ("1. ", "- "):
                indent = " " * len(prefix)
                cases.append(("marker-" + prefix + fence, prefix + fence + "text\n" + indent + sentence
                              + "\n" + indent + fence + "\n", "\n" + indent + sentence + "\n", 5))
        cases += [
            ("checkbox", f"- [ ] Read the report.\n\n      ```text\n\n      {sample}\n\n      ```\n", "\n" + sentence + "\n", 9),
            ("lazy-continuation", "1. Read the report.\nContinue this list item.\n\n    ```text\n    "
             + sentence + "\n\n    ```\n", "\n    " + sentence + "\n", 9),
            ("root-fence", "1. Read the report.\n```text\n" + sentence + "\n\n```\n", "\n" + sentence + "\n", 7),
            ("indented-literal", "    ```text\n    Read it.\n", "\n" + sentence + "\n", 4),
        ]
        for case, code, following, line in cases:
            with self.subTest(case=case):
                source = self.writing_file(code)
                self.assertEqual(self.writing_check([source])["findings"], [])
                source.write_text(code + following)
                report = self.writing_check([source], expected=1)
                self.assertEqual([(item["line"], item["words"], item["text"]) for item in report["findings"]],
                                 [(line, 21, sentence)])

    def test_writing_checkbox_same_line_fence_is_prose_and_keeps_following_paragraph(self):
        sample = ("Run the service and inspect each new setting before you send the check result "
                  "to the team on the shared system for this task.")
        following = ("Read the guide and check each setting before you start the service "
                     "on the shared test system for this task today.")
        source = self.writing_file(f"- [ ] ```text\n  {sample}\n  ```\n\n{following}\n")
        report = self.writing_check([source], expected=1)
        self.assertEqual(len(report["findings"]), 2)
        self.assertIn(sample, report["findings"][0]["text"])
        self.assertEqual((report["findings"][1]["line"], report["findings"][1]["text"]), (5, following))

    def test_writing_inline_code_at_list_start_keeps_following_prose(self):
        sentence = ("Read the guide and check each setting before you start the service "
                    "on the shared test system for this task today.")
        lazy = ("Use ```shared settings``` and check each setting before you start the service "
                "on the shared test system for this new task today.")
        cases = [("inline-" + prefix, prefix + "```shared settings``` " + sentence
                  + "\n\n" + " " * len(prefix) + sentence + "\n", [(1, 22), (3, 21)])
                 for prefix in ("1. ", "- ")]
        cases.append(("lazy-inline", "1. Read the report.\n" + lazy + "\n\n   " + sentence + "\n", [(2, 21), (4, 21)]))
        for case, markdown, expected in cases:
            with self.subTest(case=case):
                source = self.writing_file(markdown)
                report = self.writing_check([source], expected=1)
                self.assertEqual([(item["line"], item["words"]) for item in report["findings"]], expected)

    def test_writing_reports_all_read_failures_and_keeps_text_findings(self):
        source = self.writing_file("Read the guide and check each setting before you start the service "
                                   "on the shared test system for this task today.\n")
        missing = self.root / "missing.md"
        directory = self.root / "notes"
        directory.mkdir()
        report = self.writing_check([missing, source, directory], expected=3)
        self.assertEqual(report["outcome"], "unavailable")
        self.assertEqual(report["checked_files"], [str(source)])
        self.assertEqual([item["path"] for item in report["diagnostics"]], [str(missing), str(directory)])
        self.assertTrue(all(item["message"] for item in report["diagnostics"]))
        self.assertEqual([(item["path"], item["words"]) for item in report["findings"]], [(str(source), 21)])
        self.assertFalse(self.task.exists())

    def test_writing_check_preserves_files_checkpoint_and_pass_budget(self):
        self.open()
        self.record(1)
        source = self.writing_file("Read the guide and check each setting before you start the service "
                                   "on the shared test system for this task today.\n")
        files_before = {path.relative_to(self.root): path.read_bytes()
                        for path in self.root.rglob("*") if path.is_file()}
        self.writing_check([source], expected=1)
        files_after = {path.relative_to(self.root): path.read_bytes()
                       for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(files_after, files_before)
        self.assertEqual(self.call("status")["passes"], 1)

    def test_writing_relative_paths_and_output_modes_report_scope(self):
        source = self.writing_file("Read the guide.\n")
        base_env = dict(os.environ, GEAR_CALLER_CWD=str(self.root))
        for setting, flags, json_output in ((None, [], False), ("json", [], True),
                                            ("prose", [], False), ("json", ["--prose"], False),
                                            ("prose", ["--json"], True)):
            with self.subTest(setting=setting, flags=flags):
                env = dict(base_env)
                env.pop("BOOTGEAR_OUTPUT", None)
                if setting is not None:
                    env["BOOTGEAR_OUTPUT"] = setting
                result = subprocess.run([*COMMAND, "check", "--kind", "procedure", "--files", source.name, *flags],
                                        text=True, capture_output=True, check=False, env=env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                if json_output:
                    report = json.loads(result.stdout)
                    self.assertEqual(report["checked_files"], [str(source)])
                    for field in ("checks", "counting_policy", "limitations", "next"):
                        self.assertTrue(report[field], field)
                else:
                    self.assertIn("passed", result.stdout)
                    self.assertIn("mechanical writing", result.stdout.lower())
                    self.assertTrue(result.stdout.splitlines()[-1].lower().startswith("next:"))

    def test_writing_usage_errors_give_check_example_and_supported_commands(self):
        source = self.writing_file("Read the guide.\n")
        for command, flags, kind, example in (
            ("open", (), "author-record", "open --task-folder TASK --stage spec"),
            ("check", ("--files", str(source)), "mechanical-writing", "check --kind procedure --files"),
            ("check", ("--kind", "procedure"), "mechanical-writing", "check --kind procedure --files"),
            ("check", ("--kind", "prose", "--files", str(source)), "mechanical-writing", "check --kind procedure --files"),
        ):
            with self.subTest(command=command, flags=flags):
                result = subprocess.run([*COMMAND, command, *flags], text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                output = result.stdout + result.stderr
                for fragment in ("Error:", "Example:", example, "Commands:", "status", "Next:"):
                    self.assertIn(fragment, output)
                result = subprocess.run([*COMMAND, command, *flags, "--json"],
                                        text=True, capture_output=True, check=False)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                report = json.loads(result.stdout + result.stderr)
                self.assertEqual(report["check_kind"], kind)
                self.assertEqual(report["outcome"], "refused")
                self.assertIn(example, report["example"])
                self.assertIn(command, report["commands"])
                self.assertTrue(report["diagnostic"])
                self.assertTrue(report["next"])
        self.assertFalse(self.task.exists())


if __name__ == "__main__":
    unittest.main()
