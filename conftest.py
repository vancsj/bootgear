from __future__ import annotations

import os
import shlex
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "plugins/cli/src"))

from bootgear_cli import runtime

from quality import check, fork_gear

# Direct pytest runs need the same isolation before plugin conftests choose a host.
check.clear_host_environment(os.environ)

_forks = fork_gear.ForkGear()
_forks.enabled = False  # only a test that allows forks gets one
subprocess.run = _forks.run


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", f"{fork_gear.MARKER}: run gear calls in real processes")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_protocol(item: pytest.Item) -> Iterator[None]:
    _forks.enabled = fork_gear.allows_fork(item)
    try:
        return (yield)
    finally:
        _forks.enabled = False


@pytest.fixture(scope="session")
def shared_runtimes(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("gear-runtimes")
    environment = root / runtime.environment_path().name
    (environment / "bin").mkdir(parents=True)
    interpreter = environment / "bin/python"
    interpreter.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} \"$@\"\n")
    interpreter.chmod(0o755)
    (environment / ".ready").touch()
    environment.with_suffix(".lock").touch()
    return root


@pytest.fixture(autouse=True)
def isolated_host_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shared_runtimes: Path) -> None:
    data = tmp_path / "data"
    (data / "bootgear").mkdir(parents=True)
    (data / "bootgear/python").write_text(f"{sys.executable}\n")
    (data / "bootgear/runtimes").symlink_to(shared_runtimes, target_is_directory=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
