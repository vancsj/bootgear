"""Lint reuses Git reads within a command and refreshes them on the next call."""
from __future__ import annotations

import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from rules_test_support import ledger_cli


@pytest.fixture
def ledger_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("BOOTGEAR_OUTPUT", "prose")
    for variable in ("LEDGER_REPO", "LEDGER_REF", "MEMORY_LEDGER_CWD", "GEAR_CALLER_CWD"):
        monkeypatch.delenv(variable, raising=False)
    for variable in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(variable, "Test")
    for variable in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(variable, "test@example.invalid")
    for variable, kind in (("LEDGER_ROOT", "shared"), ("LEDGER_LOCAL_ROOT", "local"),
                           ("LEDGER_DEPUTY_ROOT", "deputy")):
        root = tmp_path / kind
        root.mkdir()
        monkeypatch.setenv(variable, str(root))
        git(root, "init", "-q", "-b", "main")
    return tmp_path


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, check=True).stdout


def checkout(root: Path, name: str = "widgets") -> Path:
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "commit", "-q", "--allow-empty", "-m", "Initial")
    git(root, "branch", "feature")
    git(root, "remote", "add", "origin", f"https://example.invalid/{name}.git")
    return root


def entries(root: Path, count: int = 6, *, confidence: str = "0.30") -> None:
    for index in range(count):
        (root / f"question-{index}.md").write_text(
            f"# question-{index}\nQ: Which state does question {index} use?\n\n"
            f"## a1 · The state is tracked.  conf {confidence} · checked 2026-01-01\n"
            "Because: Git holds the state.\nEvidence: true\nRepo: widgets\nRef: feature\n\n"
            f"## a2 · The old branch is absent.  conf {confidence} · checked 2026-01-01\n"
            "Because: Git holds the state.\nEvidence: true\nRepo: widgets\nRef: absent\n",
            encoding="utf-8",
        )


def run_command(monkeypatch: pytest.MonkeyPatch, host: str, command: str,
                *extra: str) -> int:
    argv = ["ledger", "--host", host, command, "--only", "local", *extra]
    if command == "save":
        argv.append("--no-push")
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as result:
        ledger_cli.main()
    code = result.value.code
    assert isinstance(code, int)
    return code


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
@pytest.mark.parametrize("command", ["lint", "save"])
def test_git_queries_run_once_per_command(
    ledger_tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    host: str, command: str,
) -> None:
    repo = checkout(ledger_tree / "checkout")
    entries(ledger_tree / "local")
    monkeypatch.chdir(repo)
    calls: Counter[tuple[str, ...]] = Counter()
    real_run = subprocess.run

    def counted_run(argv, *args, **kwargs):
        if argv[0] == "git":
            calls[tuple(argv)] += 1
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", counted_run)
    assert run_command(monkeypatch, host, command) == (1 if command == "lint" else 0)
    out = capsys.readouterr().out
    assert "REF-LANDED" in out and "REF-GONE" in out
    if command == "save":
        assert "lint:" in out
        assert "conf 0.30" in (ledger_tree / "local/question-0.md").read_text()
    assert calls, "The count must include real Git processes."
    duplicates = {argv: count for argv, count in calls.items() if count > 1}
    assert duplicates == {}, duplicates


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_next_command_refreshes_remote_and_mainline(
    ledger_tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    host: str,
) -> None:
    repo = checkout(ledger_tree / "checkout")
    entries(ledger_tree / "local", count=1)
    monkeypatch.chdir(repo)
    run_command(monkeypatch, host, "lint")
    assert "feature is now in main" in capsys.readouterr().out

    git(repo, "branch", "-m", "main", "master")
    run_command(monkeypatch, host, "lint")
    assert "feature is now in master" in capsys.readouterr().out

    git(repo, "remote", "set-url", "origin", "https://example.invalid/other.git")
    run_command(monkeypatch, host, "lint")
    assert "REF-" not in capsys.readouterr().out


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_next_command_uses_its_own_directory(
    ledger_tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    host: str,
) -> None:
    first = checkout(ledger_tree / "first")
    second = checkout(ledger_tree / "second", name="other")
    entries(ledger_tree / "local", count=1)
    monkeypatch.chdir(first)
    run_command(monkeypatch, host, "lint")
    assert "REF-GONE" in capsys.readouterr().out
    monkeypatch.chdir(second)
    run_command(monkeypatch, host, "lint")
    assert "REF-" not in capsys.readouterr().out


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_save_rewrites_confidence_and_keeps_the_full_summary(
    ledger_tree: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    host: str,
) -> None:
    repo = checkout(ledger_tree / "checkout")
    entries(ledger_tree / "local", count=1, confidence="0.99")
    monkeypatch.chdir(repo)
    assert run_command(monkeypatch, host, "save") == 0
    out = capsys.readouterr().out
    assert "lint: 4 problem(s)" in out
    assert "DRIFT 2" in out and "REF-GONE 1" in out and "REF-LANDED 1" in out
    assert "conf 0.99" not in (ledger_tree / "local/question-0.md").read_text()
    assert "conf 0.30" in (ledger_tree / "local/question-0.md").read_text()
    assert git(ledger_tree / "local", "status", "--porcelain") == ""


def test_one_cache_keeps_repositories_separate(ledger_tree: Path) -> None:
    from ledgerlib.git_reads import cached_git_reads
    from ledgerlib.model import mainline_ref, repo_name

    first = checkout(ledger_tree / "first")
    second = checkout(ledger_tree / "second", name="other")
    git(second, "branch", "-m", "main", "master")
    with cached_git_reads():
        assert repo_name(first) == "widgets"
        assert repo_name(second) == "other"
        assert mainline_ref(first) == "main"
        assert mainline_ref(second) == "master"


def test_failed_scope_discards_cached_results(ledger_tree: Path) -> None:
    from ledgerlib.git_reads import cached_git_reads
    from ledgerlib.model import repo_name

    repo = checkout(ledger_tree / "checkout")
    with pytest.raises(RuntimeError), cached_git_reads():
        assert repo_name(repo) == "widgets"
        raise RuntimeError("Lint could not finish")
    git(repo, "remote", "set-url", "origin", "https://example.invalid/other.git")
    assert repo_name(repo) == "other"
