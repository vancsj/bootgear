"""Copy a pristine Git directory for each test that needs a repository."""
from __future__ import annotations

import atexit
import shutil
import subprocess
import tempfile
from functools import cache
from pathlib import Path


@cache
def _template(identity: tuple[str, str] | None, branch: str | None) -> Path:
    root = Path(tempfile.mkdtemp(prefix="git-template-"))
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    initial_branch = ["-b", branch] if branch else []
    subprocess.run(["git", "init", "-q", *initial_branch, str(root)], check=True)
    if identity:
        for key, value in zip(("user.name", "user.email"), identity, strict=True):
            subprocess.run(["git", "-C", str(root), "config", key, value], check=True)
    return root / ".git"


def git_repo(path: Path, *, identity: tuple[str, str] | None = None, branch: str | None = None) -> Path:
    """Initialize a test repository without sharing writable files with other tests."""
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        shutil.copytree(_template(identity, branch), path / ".git")
    return path
