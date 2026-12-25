"""Run a public Python CLI in the test worker with isolated caller state."""
from __future__ import annotations

import io
import os
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch


def run_cli(main: Callable[[], int | None], argv: Sequence[str], *,
            env: Mapping[str, str], cwd: Path, stdin: str = "") -> subprocess.CompletedProcess[str]:
    """Capture one synchronous call. Use a process for concurrent and process-boundary tests."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with (patch.dict(os.environ, env, clear=True), chdir(cwd),
          patch.object(sys, "argv", list(argv)), patch.object(sys, "stdin", io.StringIO(stdin)),
          redirect_stdout(stdout), redirect_stderr(stderr)):
        try:
            code = main() or 0
        except SystemExit as exc:
            if exc.code is None or isinstance(exc.code, int):
                code = exc.code or 0
            else:
                print(exc.code, file=stderr)
                code = 1
    return subprocess.CompletedProcess(argv, code, stdout.getvalue(), stderr.getvalue())
