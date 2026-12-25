"""Confidence from independent verdicts through both host entrypoints."""
from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from quality.git_test_support import git_repo

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parents[1]
GEAR = REPO / "plugins" / "cli" / "bin" / "gear"
SLUG = "tech/confidence"
Ledger = Callable[..., subprocess.CompletedProcess[str]]


@pytest.fixture(params=("claude", "codex"))
def host(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture
def ledger(tmp_path: Path, host: str) -> Ledger:
    shared, local = tmp_path / "shared", tmp_path / "local"
    for root in (shared, local):
        git_repo(root)
    home = tmp_path / "home"
    home.mkdir()
    command = [str(GEAR), "--host", host, "--root", str(REPO),
               "memory-ledger", "ledger"]
    env = {k: v for k, v in os.environ.items()
           if k not in ("BOOTGEAR_OUTPUT", "BOOTGEAR_PROG", "GEAR_CALLER_CWD")}
    env.update(HOME=str(home), BOOTGEAR_OUTPUT="prose")

    def run(*args: str, session: str = "author", code: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [*command, "--root", str(shared), "--local-root", str(local),
             "--host", host, "--session-id", session, *args],
            cwd=tmp_path, env=env, capture_output=True, text=True, check=False,
        )
        assert result.returncode == code, result.stdout + result.stderr
        return result

    run("new", SLUG, "--local", "--q", "How much independent support exists?",
        "--claim", "Confidence counts independent verdicts.",
        "--because", "The author does not corroborate its own answer.", "--evidence", "true")
    return run


@pytest.mark.parametrize("passes,before,after,tally", [
    pytest.param(0, "0.30", 0.24, (1, 1, 1), id="first-failure"),
    pytest.param(2, "0.79", 0.63, (3, 1, 3), id="mixed-verdicts"),
])
def test_mixed_verdicts_match_the_documented_confidence(ledger: Ledger, passes, before, after, tally) -> None:
    for index in range(passes):
        ledger("sign", SLUG, "a1", session=f"verifier{index}")
    result = ledger("sign", SLUG, "a1", "--fail", "--output", "Controlled opposing verdict.",
                    session="opposing-verifier")
    assert f"conf {before} → {after:.2f}" in result.stdout
    [answer] = json.loads(ledger("show", SLUG, "--data").stdout)["answers"]
    assert answer["conf"] == after
    assert (answer["yes"], answer["no"], answer["independent"]) == tally
    for args in (("show", SLUG), ("list",), ("resolve", "How much independent support exists?")):
        assert f"{after:.2f}" in ledger(*args).stdout
    assert "DRIFT" not in ledger("lint", code=1).stdout


@pytest.mark.parametrize("session,before,after,tally", [
    pytest.param("verifier", "0.61", 0.24, (1, 1, 1), id="independent-correction"),
    pytest.param("author", "0.30", 0.30, (0, 1, 0), id="author-correction"),
])
def test_correcting_a_pass_to_a_failure_removes_its_support(ledger: Ledger, session, before, after, tally) -> None:
    if session != "author":
        ledger("sign", SLUG, "a1", session=session)
    result = ledger("sign", SLUG, "a1", "--fail", "--output", "Controlled corrected verdict.", session=session)
    assert f"conf {before} → {after:.2f}" in result.stdout
    [answer] = json.loads(ledger("show", SLUG, "--data").stdout)["answers"]
    assert answer["conf"] == after
    assert (answer["yes"], answer["no"], answer["independent"]) == tally


def test_refutation_penalizes_confidence(ledger: Ledger, host: str) -> None:
    for session in ("verifierone", "verifiertwo"):
        ledger("sign", SLUG, "a1", session=session)
    signer = "codex:verifierone" if host == "codex" else "verifierone"
    result = ledger("refute", SLUG, "a1", signer, "--output", "Controlled opposing verdict.",
                    session="refuter")
    assert "conf 0.63" in result.stdout
    [answer] = json.loads(ledger("show", SLUG, "--data").stdout)["answers"]
    assert answer["conf"] == 0.63
    assert (answer["yes"], answer["no"], answer["independent"]) == (3, 1, 3)
