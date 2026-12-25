"""`gate` needs an absolute --dir holding the slate; refusals change nothing."""
from __future__ import annotations

import os

import pytest

from conftest import Converge


def _snapshot(cv: Converge) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in cv.dir.iterdir()}


@pytest.mark.parametrize("destination", [
    pytest.param("relative", id="relative-dir"), pytest.param("tilde", id="unexpanded-home"),
    pytest.param("empty", id="missing-slate"), pytest.param("missing", id="missing-dir-option"),
])
def test_gate_refuses_relative_dir(cv: Converge, destination: str) -> None:
    cv.init()
    before = _snapshot(cv)
    other = cv.root / "empty"
    other.mkdir()
    paths = {"relative": os.path.relpath(cv.dir, cv.project), "tilde": "~/ledgers", "empty": str(other)}
    args = ["--dir", paths[destination]] if destination != "missing" else []
    err = cv("gate", "s1", *args, code=2).stderr
    assert ("no slate 's1' in" if destination == "empty" else "--dir") in err
    if destination in ("relative", "tilde"):
        assert "absolute" in err
    assert list(other.iterdir()) == []
    assert _snapshot(cv) == before
