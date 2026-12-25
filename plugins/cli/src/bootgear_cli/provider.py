"""Run a registered Python command in the Gear process, as its own interpreter would."""

from __future__ import annotations

import gc
import os
import runpy
import site
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

_caller_environment: dict[str, str] | None = None


def caller_environment() -> dict[str, str]:
    """Return a copy of the environment before Gear selected the provider runtime."""
    return dict(_caller_environment if _caller_environment is not None else os.environ)


def runs_in_process(arguments: Sequence[str]) -> bool:
    """Whether the arguments name a script or `-m <module>`; a form that starts with another flag
    keeps its own process."""
    if arguments[:1] == ("-m",):
        return len(arguments) > 1
    return bool(arguments) and not arguments[0].startswith("-")


@dataclass(frozen=True)
class Provider:
    """A prepared Python command."""

    arguments: tuple[str, ...]  # a script or `-m <module>`, then the command's arguments
    cwd: Path
    env: dict[str, str]
    interpreter: Path  # of the prepared runtime
    lock: IO[bytes]  # the held shared runtime lock

    def run(self) -> None:
        """Run the provider as `__main__`. This changes the process for good: call it last."""
        os.dup(self.lock.fileno())  # never closed: locked until the process ends, atexit included
        gc.freeze()  # Gear's own objects stay to the end, so no later collection scans them
        global _caller_environment
        _caller_environment = dict(os.environ)
        os.environ.clear()
        os.environ.update(self.env)
        os.chdir(self.cwd)
        sys.executable = str(self.interpreter)
        if self.arguments[0] == "-m":
            target = self.arguments[1]
            sys.argv = ["-m", *self.arguments[2:]]
            self._set_path(os.getcwd())
            runpy.run_module(target, run_name="__main__", alter_sys=True)
        else:
            target = self.arguments[0]
            sys.argv = list(self.arguments)
            self._set_path(os.path.dirname(os.path.realpath(target)))
            runpy.run_path(target, run_name="__main__")

    def _set_path(self, start: str) -> None:
        """`start`, the `PYTHONPATH` entries, the interpreter's own entries, the runtime packages."""
        prefixes = tuple({os.path.realpath(prefix) + os.sep for prefix in
                          (sys.prefix, sys.exec_prefix, sys.base_prefix, sys.base_exec_prefix)})
        # The base interpreter's packages would hide the locked ones. A test interpreter is a virtual
        # environment, and its packages are the locked ones.
        own = [entry for entry in sys.path if os.path.realpath(entry).startswith(prefixes)
               and (sys.prefix != sys.base_prefix or Path(entry).name != "site-packages")]
        configured = [os.path.abspath(entry) for entry in self.env["PYTHONPATH"].split(os.pathsep)]
        sys.path[:] = dict.fromkeys([start, *configured, *own])
        version = f"python{sys.version_info[0]}.{sys.version_info[1]}"
        site.addsitedir(str(self.interpreter.parent.parent / "lib" / version / "site-packages"))
