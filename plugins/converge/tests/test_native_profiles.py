"""Public native judging profile cases cover test-standard R001, R004, and R006."""
from __future__ import annotations

import json

import pytest
from converge import ledger
from converge import work as work_model

from conftest import HOST, MAIN, Converge


def _profile() -> dict:
    models = {"codex": "gpt-5.6-luna", "claude": "haiku", "pi": "fixture/model"}
    return {"model": models[HOST], "effort": "xhigh"}


def test_pi_profile_requires_provider_and_native_effort() -> None:
    from converge.finder_routing import validate

    def check(model: str, effort: str) -> list[str]:
        return validate({"default": {"model": model, "effort": effort}}, "pi", "routing", complete=True)

    assert not check("local/vendor/model", "off")
    assert not check("local/model", "max")
    assert check("model", "high")
    assert check("local/", "high")
    assert check("local/model", "none")


def _work(cv: Converge, actor: str = MAIN, host: str = HOST,
         role: str | None = None) -> dict:
    return work_model.package(ledger.read(cv.path(), "s1"), actor, host, requested=role)


def test_profile_layers_null_clear_and_saved_host(cv: Converge) -> None:
    personal = cv.home / f".{HOST}" / "converge.yaml"
    personal.parent.mkdir()
    personal.write_text(json.dumps({"native_profiles": {"cutter": _profile(), "r1": _profile()}}))
    cv.init(config={"native_profiles": {"cutter": {"effort": "high"}, "r1": None}})
    assert cv.events()[0]["native_host"] == HOST
    assert cv.events()[0]["config"]["native_profiles"]["cutter"] == {**_profile(), "effort": "high"}
    personal.write_text('{"native_profiles":null}')
    assert _work(cv, "cutter")["profile"] == {"host": HOST, **_profile(), "effort": "high"}
    cv.init("s2")
    assert "native_host" not in cv.events("s2")[0]


def test_unused_judges_do_not_block_empty_review(cv: Converge) -> None:
    cv.init(config={"steps": {"gap_hunt": False},
                    "native_profiles": {seat: _profile() for seat in ("r1", "r2", "cutter")}})
    workers = {row["id"]: row for row in _work(cv)["workers"]}
    assert workers["finder"]["ready"]
    assert all(not workers[actor]["ready"] for actor in ("r1", "r2", "cutter"))
    cv.cover()
    assert cv.status()["phase"] == "cutoff"
    cv.ok("cutoff", "s1")
    cv.ok("gate", "s1")


DEFAULT_GAP_HUNTER = {"model": "opus", "effort": "high"}


def _resolved(cv: Converge) -> dict:
    result = cv("config", "resolve", "--project-root", str(cv.project), "--json")
    return json.loads(result.stdout)["effective"]


@pytest.mark.parametrize("profile", [pytest.param("default", id="host-default"), pytest.param("custom", id="custom-gap"), pytest.param("clear", id="cleared-gap"), pytest.param("r2", id="separate-refuter")])
def test_only_claude_has_a_default_gap_hunter_profile(cv: Converge, profile: str) -> None:
    default = DEFAULT_GAP_HUNTER if HOST == "claude" else None
    assert _resolved(cv).get("native_profiles") == ({"gap-hunter": default, "cutter": default} if default else None)
    if profile in ("custom", "clear"):
        layer = cv.project / ".bootgear" / "config" / "converge.yaml"
        layer.parent.mkdir(parents=True)
        layer.write_text(json.dumps({"native_profiles": {"gap-hunter": _profile()}}))
        assert _resolved(cv)["native_profiles"] == {"gap-hunter": _profile(), **({"cutter": default} if default else {})}
        if profile == "clear":
            layer.write_text('{"native_profiles": {"gap-hunter": null}}')
    cv.init(config={"native_profiles": {"r2": _profile()}} if profile == "r2" else None)
    cv.cover()
    expected = _profile() if profile == "custom" else None if profile == "clear" else default
    assert _work(cv, "gap-hunter", role="gap-hunter").get("profile") == ({"host": HOST, **expected} if expected else None)
    assert _work(cv, "r2", role="r2").get("profile") == ({"host": HOST, **_profile()} if profile == "r2" else None)
