from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

from quality import check


class QualityCheckTests(unittest.TestCase):
    def test_shared_provider_suites_run_on_all_hosts(self) -> None:
        for provider in ("engine", "converge", "review", "spec"):
            with self.subTest(provider=provider):
                hosts = {
                    (check._check_environment(item) or {}).get("BOOTGEAR_TEST_HOST")
                    for item in check.CHECKS
                    if f"plugins/{provider}/tests" in item.command
                }
                self.assertEqual({"claude", "codex", "pi"}, hosts)

    def test_run_checks_runs_every_check_and_reports_in_check_order(self) -> None:
        calls: list[tuple[str, ...]] = []

        def execute(command: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        results = check._run_checks(execute)

        self.assertEqual([item.name for item in check.CHECKS], [item.check.name for item in results])
        self.assertCountEqual([item.command for item in check.CHECKS], calls)

    def test_run_checks_runs_the_checks_concurrently(self) -> None:
        # Every call waits until all checks are in flight; run one at a time,
        # the first call times out and breaks the barrier.
        barrier = threading.Barrier(len(check.CHECKS), timeout=5)
        broken: list[tuple[str, ...]] = []

        def execute(command: tuple[str, ...], **_: object) -> subprocess.CompletedProcess[str]:
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                broken.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")

        check._run_checks(execute)

        self.assertEqual([], broken)

    def test_pytest_checks_use_the_shared_cli_source(self) -> None:
        pytest_check = next(item for item in check.CHECKS if item.name == "pytest-cli")
        env = check._check_environment(pytest_check)

        self.assertIsNotNone(env)
        assert env is not None
        self.assertIn(str(check.CLI_SOURCE), env["PYTHONPATH"].split(os.pathsep))
        self.assertIsNone(check._check_environment(next(item for item in check.CHECKS
                                                         if item.name == "ruff")))

    def test_run_checks_reports_missing_tool(self) -> None:
        def execute(*_: object, **__: object) -> subprocess.CompletedProcess[str]:
            raise FileNotFoundError("ruff")

        results = check._run_checks(execute)

        self.assertEqual(127, results[0].returncode)
        self.assertIn("FileNotFoundError", results[0].output)

    def test_report_accepts_matching_baseline(self) -> None:
        ruff = next(item for item in check.CHECKS if item.name == "ruff")
        result = check.Result(ruff, 1, "failure", check._fingerprint("failure"))
        baseline = [
            {
                "check": "ruff",
                "fingerprint": result.fingerprint,
                "identity": check._identity(),
            }
        ]

        self.assertEqual(0, check._report([result], baseline))

    def test_report_rejects_stale_baseline(self) -> None:
        result = check.Result(check.CHECKS[0], 0, "", check._fingerprint(""))
        baseline = [{"check": "ruff", "fingerprint": "old", "identity": "old"}]

        self.assertEqual(1, check._report([result], baseline))

    def test_main_rejects_wrong_repository_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            old = Path.cwd()
            try:
                os.chdir(directory)
                self.assertEqual(2, check.main())
            finally:
                os.chdir(old)


if __name__ == "__main__":
    unittest.main()
