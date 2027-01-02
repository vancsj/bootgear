#!/usr/bin/env python3
"""Run the repository's locked Python quality checks."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from collections.abc import MutableMapping
from typing import Callable, Sequence


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
QUALITY_ROOT = REPOSITORY_ROOT / "quality"
CLI_SOURCE = REPOSITORY_ROOT / "plugins" / "cli" / "src"
BASELINE_PATH = QUALITY_ROOT / "baseline.json"
IDENTITY_PATHS = (
    QUALITY_ROOT / "pyproject.toml",
    QUALITY_ROOT / "uv.lock",
    QUALITY_ROOT / "ruff.toml",
    QUALITY_ROOT / "pyrightconfig.json",
)
TEMP_PATH_PATTERN = re.compile(
    r"(?:(?:/private)?/var/folders|/private/tmp|/tmp)/[^\s:]+"
)


@dataclass(frozen=True)
class Check:
    name: str
    command: tuple[str, ...]
    host: str | None = None


@dataclass(frozen=True)
class Result:
    check: Check
    returncode: int
    output: str
    fingerprint: str


# Limit concurrent checks to one per CPU. Split xdist capacity across the
# three host runs of a plugin, and skip the controller for a single worker.
HOSTS = ("claude", "codex", "pi")
CPUS = os.cpu_count() or 1
WORKERS_PER_CHECK = max(1, CPUS // len(HOSTS))
XDIST = ("-n", "auto", "--maxprocesses", str(WORKERS_PER_CHECK)) if WORKERS_PER_CHECK > 1 else ()


CHECKS = (
    Check("pi-extension", ("node", "--test", "plugins/cli/pi/runtime.test.mjs", "plugins/cli/pi/workers.test.mjs")),
    Check(
        "content",
        ("python", "quality/check_content.py"),
    ),
    Check(
        "ruff",
        (
            "ruff",
            "check",
            "--config",
            "quality/ruff.toml",
            "plugins/cli",
            "plugins/engine",
            "plugins/converge",
            "plugins/review",
            "plugins/spec",
            "plugins/deputy",
            "plugins/memory-ledger",
        ),
    ),
    Check(
        "basedpyright",
        ("basedpyright", "--project", "quality/pyrightconfig.json"),
    ),
    Check(
        "pytest-cli",
        ("python", "-m", "pytest", *XDIST, "plugins/cli/tests"),
    ),
    Check(
        "pytest-quality",
        ("python", "-m", "pytest", "quality/tests"),
    ),
    *(Check(
        f"pytest-{provider}-{host}",
        ("python", "-m", "pytest",
         *(XDIST if provider in ("engine", "converge") else ()),
         f"plugins/{provider}/tests"),
        host=host,
    ) for provider in ("engine", "converge", "review", "spec")
      for host in HOSTS),
    Check(
        "pytest-memory-ledger",
        ("python", "-m", "pytest", *XDIST, "plugins/memory-ledger/tests"),
    ),
    Check(
        "pytest-advisor",
        ("python", "-m", "pytest", "plugins/advisor/tests"),
    ),
    Check(
        "pytest-deputy",
        ("python", "-m", "pytest", "plugins/deputy/tests"),
    ),
)


def _identity() -> str:
    digest = hashlib.sha256()
    for path in IDENTITY_PATHS:
        digest.update(path.name.encode())
        digest.update(b"\0")
        if path.is_file():
            digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _normalise(output: str) -> str:
    output = output.replace(str(REPOSITORY_ROOT), "<repo>")
    output = output.replace(str(Path(tempfile.gettempdir())), "<tmp>")
    output = TEMP_PATH_PATTERN.sub("<tmp>", output)
    return output


def _fingerprint(output: str) -> str:
    return hashlib.sha256(_normalise(output).encode()).hexdigest()


def clear_host_environment(env: MutableMapping[str, str]) -> None:
    """Keep explicit test controls and remove the launching agent's session and routes."""
    for name in (
        "PI_SESSION_FILE", "PI_SESSION_ID", "PI_CODING_AGENT_DIR", "CODEX_SESSION_ID", "CODEX_HOME",
        "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "CLAUDE_CONFIG_DIR", "CLAUDE_PROJECT_DIR",
        "CLAUDE_PLUGIN_ROOT", "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "PLUGIN_ROOT",
        "BOOTGEAR_HOST", "BOOTGEAR_SESSION_ID", "BOOTGEAR_HOOK_ACTIVE", "BOOTGEAR_PROG", "BOOTGEAR_OUTPUT",
        "BOOTGEAR_HOST_ADAPTER_TRACE_FILE", "BOOTGEAR_PI_INSTANCE", "BOOTGEAR_PI_MANAGED", "BOOTGEAR_PI_LISTENER", "BOOTGEAR_PI_MAX_WORKERS",
        "BOOTGEAR_COORDINATION_DIR", "BOOTGEAR_COORDINATION_PARTICIPANT", "BOOTGEAR_COORDINATION_ROOT_SESSION_ID",
        "BOOTGEAR_SETUP_SOURCE", "BOOTGEAR_SETUP_LOCAL", "BOOTGEAR_SETUP_UV",
        "GEAR_CALLER_CWD", "GEAR_PLUGIN", "GEAR_COMMAND", "GEAR_ROOT",
    ):
        env.pop(name, None)


def _check_environment(check: Check) -> dict[str, str] | None:
    if not check.name.startswith("pytest-") and check.name != "pi-extension":
        return None
    env = os.environ.copy()
    clear_host_environment(env)
    if check.name == "pi-extension":
        return env
    if check.host is not None:
        env["BOOTGEAR_TEST_HOST"] = check.host
    paths = [str(CLI_SOURCE)]
    existing = env.get("PYTHONPATH")
    if existing:
        paths.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(paths)
    return env


def _load_baseline(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    try:
        document = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read baseline {path}: {exc}") from exc
    failures = document.get("failures")
    if not isinstance(failures, list):
        raise ValueError(f"{path}: failures must be a list")
    return failures


def _run_checks(
    execute: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[Result]:
    def run_one(check: Check) -> Result:
        try:
            completed = execute(
                check.command,
                cwd=REPOSITORY_ROOT,
                env=_check_environment(check),
                capture_output=True,
                text=True,
                check=False,
            )
            output = f"{completed.stdout}{completed.stderr}"
            returncode = completed.returncode
        except OSError as exc:
            output = f"{type(exc).__name__}: {exc}"
            returncode = 127
        return Result(check, returncode, output, _fingerprint(output))

    with ThreadPoolExecutor(max_workers=CPUS) as pool:
        return list(pool.map(run_one, CHECKS))


def _report(results: Sequence[Result], baseline: Sequence[dict[str, str]]) -> int:
    identity = _identity()
    baseline_keys = {
        (entry.get("check"), entry.get("fingerprint"))
        for entry in baseline
        if entry.get("identity") == identity
    }
    stale = [entry for entry in baseline if entry.get("identity") != identity]
    failures = 0

    for result in results:
        if result.returncode == 0:
            print(f"PASS {result.check.name}")
            continue
        key = (result.check.name, result.fingerprint)
        if key in baseline_keys:
            print(f"BASELINE {result.check.name}: {_normalise(result.output).strip()}")
        else:
            failures += 1
            print(f"NEW {result.check.name}: {_normalise(result.output).strip()}")

    if stale:
        failures += len(stale)
        print(f"STALE-BASELINE {len(stale)} entr{'y' if len(stale) == 1 else 'ies'}")
    return failures


def main() -> int:
    if Path.cwd().resolve() != REPOSITORY_ROOT:
        print(f"quality check must run from {REPOSITORY_ROOT}", file=sys.stderr)
        return 2
    try:
        baseline = _load_baseline(BASELINE_PATH)
        failures = _report(_run_checks(), baseline)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
