# Quality checks

Run the locked quality gate from the repository root:

```text
uv run --project quality --locked python quality/check.py
```

It runs the content check, Ruff, BasedPyright, Pi extension tests and every plugin's test tree.
Use Node 22 for the Pi tests.
The Engine, Converge, spec, and review suites each run with
`BOOTGEAR_TEST_HOST=claude`, `BOOTGEAR_TEST_HOST=codex` and `BOOTGEAR_TEST_HOST=pi`.
Native adapter cases retain their distinct host contracts.

Synchronous tests can call the public Python entry point in the worker.
Use a real process for hooks, locks, concurrent calls, signals, shell parsing and process exit checks.

`conftest.py` replaces `subprocess.run` in tests. A test call of the repository `gear` then runs in a fork of one pre-imported process.
A test with the `real_gear` marker uses real processes. `BOOTGEAR_TEST_REAL_GEAR=1` selects real processes for all tests.
`Popen`, `cli setup`, other `gear` files and calls outside the main thread always use real processes.

The content check (`check_content.py`) rejects home-directory and scratchpad
paths, `docs/` pointers from code or skills, development-diary phrases,
sandbox-escalation phrases, and any term listed in the optional local denylist. The denylist lives outside the repo, at
`~/.bootgear/content-denylist.txt` or the path in
`BOOTGEAR_CONTENT_DENYLIST`, one term per line, so private terms are never
committed.

A failed check is reported as `BASELINE` only when its
normalized output matches `baseline.json` and its lock/config identity. New
failures, missing tools, malformed baselines, and stale identities return a
non-zero status.
