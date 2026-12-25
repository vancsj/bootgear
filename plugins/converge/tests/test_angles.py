"""Angle tables: built-in rows, caller files, config files/disable, validation."""
from __future__ import annotations

import json

import pytest
from converge import angles, model

from conftest import PLUGIN_DIR, Converge

ATTACK = {"evidence-sufficiency", "alternative-explanation", "independent-derivation", "source-authority",
          "cited-but-unread", "point-in-time", "provenance", "reachability", "absent-vs-default",
          "downstream-consumer", "inverse-reading", *(
              "intended-or-decided", "guarded-or-provided-elsewhere", "trigger-exists-today",
              "already-settled-or-old", "convention-or-preference", "existing-proof")}
EVALUATE = {"blast-radius": "impact", "reversibility": "impact", "who-notices": "impact",
            "affected-count": "size", "entry-points": "reach", "crafted-only": "reach",
            "call-site-count": "rate", "prod-traffic": "rate",
            "files-touched": "difficulty", "callers-affected": "difficulty",
            "migration": "difficulty", "test-cost": "difficulty"}
REVIEW_EVALUATE = (PLUGIN_DIR.parents[1] / "plugins" / "review" / "skills" / "review"
                   / "references" / "evaluate-angles.yaml")
DECIDE = {"reversibility", "blast-radius", "principle-fit", "cost-of-delay", "precedent",
          "stakeholder-view"}


def _rows(cv: Converge, *args: str, code: int = 0) -> list[list[str]]:
    out = cv("angles", "--project-root", str(cv.project), *args, code=code).stdout
    return [line.split(" — ")[0].split() for line in out.splitlines() if not line.startswith(" ")]


@pytest.mark.parametrize("layout", [
    pytest.param("caller", id="caller-list"),
    pytest.param("mapping", id="caller-mapping"),
    pytest.param("review", id="review-evaluate"),
    pytest.param("empty", id="empty-find"),
])
def test_tag_filter_and_caller_file(cv: Converge, layout: str) -> None:
    if layout == "empty":
        err = cv("angles", "--project-root", str(cv.project), "--tag", "find", code=2).stderr
        assert "no find angles" in err and "--angles <file>" in err
        return
    path, tag = cv.angles, "find"
    if layout == "mapping":
        path = cv.root / "mapped.yaml"
        path.write_text("angles:\n  - {id: stale-line, tag: find, tell: t, asks: a}\n")
    elif layout == "review":
        path, tag = REVIEW_EVALUATE, "evaluate"
    rows = _rows(cv, "--tag", tag, "--angles", str(path))
    if layout == "caller":
        assert [r[1] for r in rows] == ["broken-caller", "broken-write", "mixed-duties"]
        assert rows[2][2] == "lens=architecture"
        assert {r[1] for r in _rows(cv, "--tag", "decide")} == DECIDE
    elif layout == "mapping":
        assert [r[1] for r in rows] == ["stale-line"]
    else:
        assert ["evaluate", "file-churn", "field=rate", "lens=architecture"] in rows
        assert {r[1] for r in rows} == {*EVALUATE, "file-churn"}


def test_duplicate_within_tag_rejected_across_files(cv: Converge) -> None:
    dup = cv.root / "dup.yaml"
    dup.write_text("- {id: broken-caller, tag: find, tell: t, asks: a}\n")
    err = cv("angles", "--project-root", str(cv.project), "--angles", str(cv.angles), str(dup),
             code=2).stderr
    assert "duplicate find angle id 'broken-caller'" in err
    clash = cv.root / "clash.yaml"
    clash.write_text("- {id: intended-or-decided, tag: attack, tell: t, asks: a}\n")
    assert "duplicate attack angle id 'intended-or-decided'" in cv(
        "angles", "--project-root", str(cv.project), "--angles", str(clash), code=2).stderr


def test_repeated_path_and_builtin_load_once(cv: Converge) -> None:
    rows = _rows(cv, "--tag", "find", "--angles", str(cv.angles), str(cv.angles), str(cv.angles.parent / ".." / cv.angles.parent.name / cv.angles.name))
    assert [r[1] for r in rows] == ["broken-caller", "broken-write", "mixed-duties"]
    assert {r[1] for r in _rows(cv, "--angles", str(angles.BUILTIN))} == (
        ATTACK | set(EVALUATE) | DECIDE)


def test_unknown_disabled_id_warns(cv: Converge) -> None:
    config = cv.root / "disable.yaml"
    config.write_text("angles: {disable: [no-such-angle, broken-write, load-bearing-assertions, old-angle]}\n")
    args = ("--project-root", str(cv.project), "--angles", str(cv.angles), "--config", str(config))
    listed = cv("angles", *args).stdout
    init = cv.ok("init", "s1", "--as", "main", "--lenses", "correctness", *args).stdout
    for out in (listed, init):
        warning = next(line for line in out.splitlines() if line.startswith("WARN"))
        assert "no-such-angle, old-angle" in warning
        assert "broken-write" not in warning and "load-bearing-assertions" not in warning
    for out in (cv("angles", *args, "--json").stdout,
                cv.ok("init", "s2", "--as", "main", "--lenses", "correctness", "--json", *args).stdout):
        assert "no-such-angle, old-angle" in json.loads(out)["warnings"][0]


def test_row_validation_lists_every_problem(cv: Converge) -> None:
    bad = cv.root / "bad.yaml"
    bad.write_text("- {id: Bad_Id, tag: smell, tell: t, asks: a, colour: red}\n"
                   "- {id: ok-one, tag: find, tell: '', asks: a, field: severity}\n"
                   "- {id: ev-one, tag: evaluate, tell: t, asks: a, field: severity}\n"
                   "- {tag: find}\n"
                   "- {id: ev-impact, tag: evaluate, field: impact, tell: t, asks: a, "
                   "values: {catastrophic: t, cosmetic: ''}}\n")
    err = cv("angles", "--project-root", str(cv.project), "--angles", str(bad), code=2).stderr
    for fragment in ("id must be kebab-case", "tag must be one of", "unknown key `colour`",
                     "`tell` must be a non-empty string", "`field` is only for evaluate angles",
                     "field must be one of", "missing `id`", "catastrophic", "values.cosmetic"):
        assert fragment in err


def test_config_files_and_disable(cv: Converge) -> None:
    cfg = cv.project / ".bootgear" / "config"
    cfg.mkdir(parents=True)
    (cv.project / "extra.yaml").write_text("- {id: flag-off, tag: find, tell: t, asks: a}\n")
    (cfg / "converge.yaml").write_text("angles: {files: [extra.yaml], disable: [intended-or-decided, precedent]}\n")
    rows = _rows(cv)
    ids = {(r[0], r[1]) for r in rows}
    assert ("find", "flag-off") in ids
    assert ("attack", "intended-or-decided") not in ids and ("decide", "precedent") not in ids
    assert [r[1] for r in _rows(cv, "--tag", "find")] == ["flag-off"]
    rows = _rows(cv, "--tag", "find", "--angles", str(cv.angles))
    assert {r[1] for r in rows} == {"flag-off", "broken-caller", "broken-write", "mixed-duties"}


@pytest.mark.parametrize("command", [
    pytest.param("file", id="file-angle"), pytest.param("find-run", id="coverage-angle"),
    pytest.param("angle-na", id="excluded-angle"),
])
def test_init_rejects_unknown_angle_use(cv: Converge, command: str) -> None:
    cv.init(lenses="correctness,architecture")
    before = cv.path().read_bytes()
    if command == "file":
        err = cv.file(angle="flag-off", code=2)
        assert "belongs to lens 'architecture'" in cv.file(angle="mixed-duties", code=2)
    elif command == "find-run":
        err = cv.refused(command, "s1", "--as", "finder", "--lens", "correctness", "--angle", "flag-off",
                         "--tell", "t", "--searches", "s", "--positive-control", "p", "--result", "none")
    else:
        err = cv.refused(command, "s1", "--as", "finder", "--lens", "correctness", "--angle", "flag-off",
                         "--phase", "find", "--reason", "not present")
    assert "unknown find angle 'flag-off'" in err
    assert cv.path().read_bytes() == before
    assert cv.file(agent="find-architecture-1", lens="architecture", angle="mixed-duties") == "F001"


# -- value tests -----------------------------------------------------------------------


def _value_lines(cv: Converge, *args: str) -> dict[str, list[str]]:
    """Per evaluate angle, its indented `<value>: <test>` lines."""
    out = cv("angles", "--project-root", str(cv.project), "--tag", "evaluate", *args).stdout
    lines: dict[str, list[str]] = {}
    current = ""
    for line in out.splitlines():
        if line.startswith("  "):
            lines[current].append(line.strip())
        else:
            current = line.split()[1]
            lines[current] = []
    return lines


def test_value_tests_cover_every_enum_value(cv: Converge) -> None:
    lines = _value_lines(cv)
    covered: dict[str, set[str]] = {}
    for angle, field in EVALUATE.items():
        covered.setdefault(field, set()).update(line.split(":")[0] for line in lines[angle])
    for field, enum in model.FIELD_ENUMS.items():
        assert covered[field] == set(enum), field
    cfg = cv.project / ".bootgear" / "config"
    cfg.mkdir(parents=True)
    (cfg / "converge.yaml").write_text("angles: {disable: [who-notices, crafted-only]}\n")
    err = cv("angles", "--project-root", str(cv.project), code=2).stderr
    assert all(part in err for part in ('impact', 'wrong-output', 'clarity', 'cosmetic'))
    assert all(part in err for part in ('reach', 'crafted'))
