"""`init --snapshot/--pass/--since` pin a temp-index work-tree commit; `prune` drops refs."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest
from converge import config as config_mod

from conftest import GEAR_COMMAND, Converge

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
STRICT = [{"impact": ["security"]}]


def git(cv: Converge, *args: str, check: bool = True) -> str:
    out = subprocess.run(["git", "-C", str(cv.project), "-c", "user.name=t",
                          "-c", "user.email=t@example.com", *args],
                         capture_output=True, text=True, env=cv.env, check=False)
    if check:
        assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def repo(cv: Converge, commit: bool = True) -> None:
    git(cv, "init", "-q")
    if commit:
        (cv.project / "a.py").write_text("x = 1\n")
        git(cv, "add", "a.py")
        git(cv, "commit", "-q", "-m", "base")


def init_args(cv: Converge, slate: str, *extra: str) -> list[str]:
    return ["init", slate, "--dir", str(cv.dir), "--as", "orch",
            "--lenses", "correctness", "--project-root", str(cv.project),
            "--angles", str(cv.angles), *extra]


def rereview_layer(cv: Converge, extra: str = "") -> str:
    """A task layer whose pass-2 overlay makes the default lens report security only."""
    path = cv.root / "rereview.yaml"
    path.write_text("cutoff: {rereview: {lenses: {default: {report_if: [{impact: [security]}]}}}"
                    f"{extra}}}\n")
    return str(path)


def ref(cv: Converge, slate: str) -> str | None:
    out = git(cv, "rev-parse", "--verify", "--quiet", f"refs/converge/{slate}", check=False)
    return out or None


def pinned(cv: Converge, slate: str) -> str:
    sha = ref(cv, slate)
    assert sha is not None, f"refs/converge/{slate} is missing"
    return sha


def init_event(cv: Converge, slate: str) -> dict:
    return json.loads(cv.path(slate).read_text().splitlines()[0])


def test_snapshot_captures_untracked_without_touching_index(cv: Converge) -> None:
    repo(cv)
    git(cv, "checkout", "-q", "--detach")
    (cv.project / "new.py").write_text("y = 2\n")
    (cv.project / "a.py").write_text("x = 3\n")
    index = cv.project / ".git" / "index"
    status = git(cv, "status", "--porcelain")  # refreshes the index's stat data first
    before = index.read_bytes()
    head = git(cv, "rev-parse", "HEAD")
    out = cv(*init_args(cv, "s1", "--snapshot", "--pass", "1")).stdout
    sha = pinned(cv, "s1")
    assert f"pass=1 snapshot={sha}" in out
    assert index.read_bytes() == before
    assert git(cv, "status", "--porcelain") == status
    assert git(cv, "rev-parse", "HEAD") == head
    assert git(cv, "rev-parse", f"{sha}^") == head
    assert git(cv, "show", f"{sha}:new.py") == "y = 2"
    assert git(cv, "show", f"{sha}:a.py") == "x = 3"
    event = init_event(cv, "s1")
    assert (event["snapshot"], event["pass"]) == (sha, 1)
    assert "since" not in event
    assert git(cv, "log", "-1", "--format=%an <%ae>", sha) == "converge <converge@localhost>"


def test_snapshot_on_unborn_head_is_empty_tree_without_parent(cv: Converge) -> None:
    repo(cv, commit=False)
    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1"))
    sha = pinned(cv, "s1")
    assert git(cv, "rev-parse", f"{sha}^{{tree}}") == EMPTY_TREE
    assert git(cv, "rev-list", "--parents", "-n", "1", sha) == sha


def test_pin_failure_refuses_before_any_event(cv: Converge) -> None:
    repo(cv)
    # A valid slate id that is not a valid ref name, so update-ref fails.
    err = cv(*init_args(cv, "bad..id", "--snapshot", "--pass", "1"), code=2).stderr
    assert "pin: git update-ref refs/converge/bad..id" in err
    assert not cv.path("bad..id").exists()


@pytest.mark.parametrize("cleanup_fails", [pytest.param(False, id="cleanup-success"), pytest.param(True, id="cleanup-failure")])
def test_append_failure_removes_the_ref(cv: Converge, cleanup_fails: bool) -> None:
    repo(cv)
    if cleanup_fails:
        real = shutil.which("git")
        assert real is not None
        wrap = cv.root / "bin"
        wrap.mkdir()
        (wrap / "git").write_text(f'#!/bin/sh\ncase " $* " in *" update-ref -d "*) exit 1;; esac\nexec "{real}" "$@"\n')
        (wrap / "git").chmod(0o755)
        cv.env["PATH"] = f"{wrap}:{cv.env['PATH']}"
    args = init_args(cv, "s1", "--snapshot", "--pass", "1")
    args[args.index("correctness")] = "Not_A_Lens"
    err = cv(*args, code=2).stderr
    assert "`lenses` must be a list of ids" in err
    assert not cv.path("s1").exists()
    if cleanup_fails:
        assert "remove refs/converge/s1 failed (exit 1)" in err
        assert f"{GEAR_COMMAND} prune s1 --project-root {cv.project}" in err
        assert ref(cv, "s1") is not None
    else:
        assert "removed refs/converge/s1" in err
        assert ref(cv, "s1") is None


def test_retry_overwrites_an_orphan_ref(cv: Converge) -> None:
    repo(cv)
    head = git(cv, "rev-parse", "HEAD")
    git(cv, "update-ref", "refs/converge/s1", head)
    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1"))
    assert ref(cv, "s1") == init_event(cv, "s1")["snapshot"] != head


def test_snapshot_refuses_without_git_or_pass(cv: Converge) -> None:
    err = cv(*init_args(cv, "s1", "--snapshot", "--since", "s0"), code=2).stderr
    assert "--snapshot requires --pass <n>" in err
    assert "--snapshot requires a git --project-root" in err
    err = cv(*init_args(cv, "s1", "--pass", "2", "--since", "s0"), code=2).stderr
    assert "--since requires --snapshot" in err
    assert not cv.path("s1").exists()

    assert "--pass must be >= 1; got 0" in cv(*init_args(cv, "s1", "--pass", "0"), code=2).stderr
    assert not cv.path().exists()


@pytest.mark.parametrize("base", ["--all", "HEAD:a.py", "missing-base"])
def test_snapshot_base_refusal_keeps_index_and_refs(cv: Converge, base: str) -> None:
    repo(cv)
    index = cv.project / ".git" / "index"
    before = index.read_bytes()
    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1", f"--base={base}"), code=2)
    assert index.read_bytes() == before
    assert not cv.path("s1").exists()
    assert ref(cv, "s1") is None


def test_missing_snapshot_pass_in_git_is_a_usage_refusal(cv: Converge) -> None:
    repo(cv)
    refused = cv(*init_args(cv, "s1", "--snapshot"), code=2)
    assert "--snapshot requires --pass" in refused.stderr
    assert "Traceback" not in refused.stderr
    assert not cv.path("s1").exists()
    assert ref(cv, "s1") is None


def test_snapshot_refuses_an_initialised_slate_and_keeps_its_ref(cv: Converge) -> None:
    repo(cv)
    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1"))
    sha = ref(cv, "s1")
    err = cv(*init_args(cv, "s1", "--snapshot", "--pass", "1"), code=2).stderr
    assert "slate 's1' is already initialised" in err
    assert ref(cv, "s1") == sha


def test_second_pass_keeps_full_cutoff_and_prints_separate_previous_diff(cv: Converge) -> None:
    repo(cv)
    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1", "--config", rereview_layer(cv, ", report_rules: [R002]")))
    first = init_event(cv, "s1")
    assert first["config"]["cutoff"]["lenses"] == config_mod.DEFAULTS["cutoff"]["lenses"]
    (cv.project / "a.py").write_text("x = 4\n")
    out = cv(*init_args(cv, "s2", "--snapshot", "--pass", "2", "--since", "s1",
                        "--config", rereview_layer(cv, ", report_rules: [R002]"))).stdout
    prev, this = pinned(cv, "s1"), pinned(cv, "s2")
    assert f"PREVIOUS since s1: git diff {prev} {this}" in out
    event = init_event(cv, "s2")
    assert event["since"] == {"slate": "s1", "snapshot": prev}
    assert event["config"]["cutoff"]["lenses"] == first["config"]["cutoff"]["lenses"]
    render = cv.ok("render", "s2", "--full").stdout
    assert f"pass: 2 · snapshot: {this}" in render
    assert f"previous snapshot `s1`: `git diff {prev} {this}`" in render
    assert "a.py" in git(cv, "diff", "--stat", prev, this)

    assert event["config"]["cutoff"]["report_rules"] == ["R002"]


def test_since_refusals_name_the_failed_check(cv: Converge) -> None:
    repo(cv)
    err = cv(*init_args(cv, "s2", "--snapshot", "--pass", "2", "--since", "s1"), code=2).stderr
    assert "--since: prev exists: no slate 's1'" in err

    cv(*init_args(cv, "plain"))
    err = cv(*init_args(cv, "s2", "--snapshot", "--pass", "2", "--since", "plain"),
             code=2).stderr
    assert "--since: prev has a snapshot sha: 'plain' was not started with --snapshot" in err

    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1"))
    err = cv(*init_args(cv, "s2", "--snapshot", "--pass", "3", "--since", "s1"), code=2).stderr
    assert "--since: --pass must equal 's1''s pass + 1 (2); got 3" in err

    fake = "0" * 40
    path = cv.path("s1")
    event = json.loads(path.read_text())
    path.write_text(json.dumps({**event, "snapshot": fake}) + "\n")
    err = cv(*init_args(cv, "s2", "--snapshot", "--pass", "2", "--since", "s1"), code=2).stderr
    assert f"--since: git cat-file -e {fake}^{{commit}} failed" in err
    assert not cv.path("s2").exists() and ref(cv, "s2") is None


def test_prune_removes_exactly_the_named_refs(cv: Converge) -> None:
    # Through the shipped wrapper: the only subcommand the every-command JSON test skips.
    repo(cv)
    head = git(cv, "rev-parse", "HEAD")
    for slate in ("slate-1", "slate-2", "slate-10", "other"):
        git(cv, "update-ref", f"refs/converge/{slate}", head)
    out = cv("prune", "slate-1", "slate-2", "slate-9",
             "--project-root", str(cv.project)).stdout
    assert out.splitlines() == ["PRUNED refs/converge/slate-1",
                                "PRUNED refs/converge/slate-2",
                                "WARN no ref refs/converge/slate-9"]
    left = git(cv, "for-each-ref", "--format=%(refname)", "refs/converge/").splitlines()
    assert left == ["refs/converge/other", "refs/converge/slate-10"]


def test_prune_refuses_bad_ids_before_deleting(cv: Converge) -> None:
    assert "is not a git work tree" in cv("prune", "s1", "--project-root", str(cv.project), code=2).stderr
    repo(cv)
    git(cv, "update-ref", "refs/converge/s1", git(cv, "rev-parse", "HEAD"))
    err = cv("prune", "s1", "Bad/Id", "--project-root", str(cv.project), code=2).stderr
    assert "slate id must match" in err and "'Bad/Id'" in err
    assert ref(cv, "s1") is not None


def test_first_two_review_passes_keep_full_base_and_prior_repair_link(cv: Converge) -> None:
    repo(cv)
    base = git(cv, "rev-parse", "HEAD")
    (cv.project / "a.py").write_text("x = 2\n")
    git(cv, "add", "a.py")
    git(cv, "commit", "-q", "-m", "feature")
    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1", "--base", base,
                  "--config", rereview_layer(cv)))
    first = pinned(cv, "s1")
    assert "a.py" in git(cv, "diff", "--stat", base, first)
    (cv.project / "a.py").write_text("x = 3\n")
    second = json.loads(cv(*init_args(cv, "s2", "--snapshot", "--pass", "2", "--since", "s1",
                                      "--config", rereview_layer(cv), "--json")).stdout)
    assert second["review_scope"] == "full"
    assert second["diff"] == f"git diff {base} {second['snapshot']}"
    assert second["previous_diff"] == f"git diff {first} {second['snapshot']}"
    assert init_event(cv, "s2")["config"]["cutoff"]["lenses"] == config_mod.DEFAULTS["cutoff"]["lenses"]
    third = json.loads(cv(*init_args(cv, "s3", "--snapshot", "--pass", "3", "--since", "s2",
                                     "--config", rereview_layer(cv), "--json")).stdout)
    assert third["review_scope"] == "patch"
    assert third["diff"] == f"git diff {second['snapshot']} {third['snapshot']}"
    assert init_event(cv, "s3")["config"]["cutoff"]["lenses"]["default"]["report_if"] == STRICT
    fourth = json.loads(cv(*init_args(cv, "s4", "--snapshot", "--pass", "4", "--since", "s3",
                                      "--full-scope", "--config", rereview_layer(cv), "--json")).stdout)
    assert fourth["review_scope"] == "full"
    assert fourth["diff"] == f"git diff {base} {fourth['snapshot']}"
    assert init_event(cv, "s4")["config"]["cutoff"]["lenses"] == config_mod.DEFAULTS["cutoff"]["lenses"]


def test_later_snapshot_keeps_original_request_and_open_requirement_rows(cv: Converge) -> None:
    repo(cv)
    cv(*init_args(cv, "s1", "--snapshot", "--pass", "1", "--request", "Handle saved state. Handle live state."))
    cv.ok("review-check", "s1", "--as", "finder", "--input", str(_requirement_input(cv)))
    cv("init", "s2", "--dir", str(cv.dir), "--as", "orch", "--project-root", str(cv.project),
       "--lenses", "example", "--snapshot", "--pass", "2", "--since", "s1", code=2)
    assert not cv.path("s2").exists() and ref(cv, "s2") is None
    cv(*init_args(cv, "s2", "--snapshot", "--pass", "2", "--since", "s1"))
    result = json.loads(cv.ok("status", "s2", "--full", "--json").stdout)
    assert result["requirements"]["request"] == "Handle saved state. Handle live state."
    assert result["requirements"]["passed"] == 0
    assert result["requirements"]["open"] == 2
    assert result["requirements"]["previous"]["slate"] == "s1"


def _requirement_input(cv: Converge):
    path = cv.root / "requirements.json"
    path.write_text(json.dumps({"requirements": {"quotes": ["Handle saved state.", "Handle live state."], "complete": True,
                                               "results": {"C1": {"check": "saved state check",
                                                                  "result": "saved state passed", "pass": ["Q1"]}}}}))
    return path


def test_patch_review_reuses_only_untouched_passes_and_keeps_original_pass_numbers(cv: Converge) -> None:
    repo(cv)
    request = cv.root / "request.txt"
    request.write_bytes(b"Keep saved\r\nstate. Keep live state. Keep empty state.")
    quotes = request.read_text().split(". ")
    quotes = [quote if quote.endswith(".") else quote + "." for quote in quotes]
    path = cv.root / "checks.json"

    def record(slate: str, evidence: dict, code: int = 0) -> None:
        path.write_text(json.dumps({"requirements": evidence}))
        cv.ok("review-check", slate, "--as", "finder", "--input", str(path), code=code)

    for number in (1, 2):
        slate = f"s{number}"
        cv(*init_args(cv, slate, "--snapshot", "--pass", str(number),
                      *(("--since", "s1") if number == 2 else ("--request-file", str(request)))))
        assert json.loads(cv.ok("status", slate, "--json").stdout)["requirements"]["open"] == (0 if number == 1 else 3)
        cv.file(slate=slate)
        record(slate, {"complete": True, "quotes": quotes, "results": {"C1": {
            "check": "run state probe", "result": "saved and live retained, empty lost",
            "pass": ["Q1", "Q2"], "fail": {"Q3": "F001"}}}})
    cv(*init_args(cv, "s3", "--snapshot", "--pass", "3", "--since", "s2"))
    coverage = json.loads(cv.ok("status", "s3", "--json").stdout)["requirements"]
    assert coverage["passed"] == 2 and coverage["open"] == 1
    before = cv.path("s3").read_bytes()
    record("s3", {"affected": ["Unknown state.", "Other state."]}, code=2)
    assert cv.path("s3").read_bytes() == before
    record("s3", {"affected": [quotes[1]], "complete": True})
    coverage = json.loads(cv.ok("status", "s3", "--json").stdout)["requirements"]
    assert coverage["passed"] == 1 and coverage["open"] == 2
    record("s3", {"quotes": quotes[1:], "results": {"C1": {
        "check": "rerun affected state probe", "result": "both retained", "pass": ["Q1", "Q2"]}}})
    coverage = json.loads(cv.ok("status", "s3", "--full", "--json").stdout)["requirements"]
    assert coverage["passed"] == 3
    assert coverage["quotes"] == quotes
    assert {row["checked_pass"]: row["pass"] for row in coverage["results"].values()} == {2: ["Q1"], 3: ["Q2", "Q3"]}
    cv(*init_args(cv, "s4", "--snapshot", "--pass", "4", "--since", "s3", "--full-scope"))
    assert json.loads(cv.ok("status", "s4", "--json").stdout)["requirements"]["open"] == 3


def test_an_older_prior_pass_starts_a_full_review_from_the_original_base(cv: Converge, monkeypatch) -> None:
    from converge import model

    repo(cv)
    original = git(cv, "rev-parse", "HEAD")
    (cv.project / "a.py").write_text("x = 2\n")
    git(cv, "add", "a.py")
    git(cv, "commit", "-q", "-m", "feature")
    assert original != git(cv, "rev-parse", "HEAD")
    request = "Handle saved state. Handle live state."
    source = cv.root / "request.txt"
    source.write_text(request)
    with monkeypatch.context() as earlier:
        earlier.setattr(model, "SEAT_MODEL", model.SEAT_MODEL - 1)
        cv(*init_args(cv, "s2", "--snapshot", "--pass", "2", "--base", original, "--request-file", str(source)))
        cv.ok("review-check", "s2", "--as", "finder", "--input", str(_requirement_input(cv)))
    before = cv.path("s2").read_bytes()
    cv(*init_args(cv, "wrong-pass", "--snapshot", "--pass", "2", "--since", "s2"), code=2)
    assert not cv.path("wrong-pass").exists()
    source.write_text("A different request.")
    changed = cv(*init_args(cv, "s3", "--snapshot", "--pass", "3", "--since", "s2"), code=1)
    assert "original request changed" in changed.stderr
    assert not cv.path("s3").exists() and ref(cv, "s3") is None
    source.write_text(request)
    result = json.loads(cv(*init_args(cv, "s3", "--snapshot", "--pass", "3", "--since", "s2",
                                      "--config", rereview_layer(cv), "--json")).stdout)
    assert result["review_scope"] == "full" and result["base"] == original
    assert "+x = 2" in git(cv, "diff", original, result["snapshot"])
    event = init_event(cv, "s3")
    assert "since" not in event and "requirement_basis" not in event
    assert event["request"] == request
    assert event["request_source"] == init_event(cv, "s2")["request_source"]
    assert event["config"]["cutoff"]["lenses"] == config_mod.DEFAULTS["cutoff"]["lenses"]
    assert not json.loads(cv.ok("status", "s3", "--json").stdout)["requirements"]["inventory_complete"]
    assert cv.path("s2").read_bytes() == before


def test_snapshot_accepts_a_tree_base(cv: Converge) -> None:
    repo(cv)
    base = git(cv, "rev-parse", "HEAD^{tree}")
    (cv.project / "a.py").write_text("x = 2\n")
    result = json.loads(cv(*init_args(cv, "s1", "--snapshot", "--pass", "1", "--base", "HEAD^{tree}", "--json")).stdout)
    assert result["base"] == base
    assert "a.py" in git(cv, "diff", "--stat", base, result["snapshot"])
