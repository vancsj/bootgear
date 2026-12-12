from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from bootgear_cli.native_process import SetupError
from bootgear_cli.native_setup import Setup
from bootgear_cli.pi_setup import BRIDGE, SOURCE


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "source"
    repo = Path(__file__).resolve().parents[3]
    for directory in (".claude-plugin", "pi", "plugins"):
        shutil.copytree(repo / directory, root / directory, ignore=shutil.ignore_patterns(
            "generated", ".venv", "__pycache__", ".pytest_cache", "node_modules"))
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(profile))
    return Setup("pi", tmp_path, root, True)


def test_selected_install_can_add_a_plugin_without_disabling_previous_skills(setup):
    settings = setup.profile / "settings.json"
    settings.write_text(json.dumps({"packages": ["npm:other"], "theme": "dark"}))
    records, _, _ = setup.packages("install", ("test",))
    assert set(records) == {"test", "cli"}
    records, _, _ = setup.packages("install", ("advisor",))
    assert set(records) == {"test", "cli", "advisor"}
    data = json.loads(settings.read_text())
    assert data["theme"] == "dark"
    other, entry = data["packages"]
    assert other == "npm:other"
    assert entry["extensions"] == ["+" + BRIDGE]
    assert entry["autoload"] is False
    assert len(entry["skills"]) == 4


def test_repair_same_revision_and_missing_dependencies(setup):
    setup.packages("install", ("test",))
    settings = setup.profile / "settings.json"
    data = json.loads(settings.read_text())
    entry = data["packages"][0]
    entry["skills"] = [path for path in entry["skills"] if "/test/" in path]
    settings.write_text(json.dumps(data))
    with pytest.raises(SetupError, match="dependencies"):
        setup.packages("configure", ())
    view = setup.source / entry["skills"][0][1:]
    original = view.read_bytes()
    view.write_text("stale")
    with pytest.raises(SetupError, match="stale"):
        setup.packages("configure", ())
    assert view.read_text() == "stale"
    assert setup.packages("repair", ())[1] == {"test", "cli"}
    assert view.read_bytes() == original
    view.unlink()
    setup.packages("repair", ())
    assert view.read_bytes() == original
    assert len(json.loads(settings.read_text())["packages"]) == 1


def test_git_pin_survives_repair_and_duplicate_sources_are_refused(setup):
    root = setup.profile / "git/github.com/vancsj/bootgear"
    root.parent.mkdir(parents=True)
    setup.source.rename(root)
    setup.source = None
    setup.local = False
    settings = setup.profile / "settings.json"
    pin = SOURCE + "@release"
    settings.write_text(json.dumps({"packages": [pin]}))
    assert len(setup.packages("repair", ())[1]) == 9
    assert json.loads(settings.read_text())["packages"] == [pin]
    bad = json.dumps({"packages": [pin, SOURCE]})
    settings.write_text(bad)
    with pytest.raises(SetupError, match="Multiple"):
        setup.packages("repair", ())
    assert settings.read_text() == bad


def test_configure_refuses_an_incomplete_skill_set_and_repair_restores_it(setup):
    setup.packages("install", ("cli",))
    settings = setup.profile / "settings.json"
    data = json.loads(settings.read_text())
    data["packages"][0]["skills"].pop()
    settings.write_text(json.dumps(data))
    with pytest.raises(SetupError, match="Repair"):
        setup.packages("configure", ())
    assert json.loads(settings.read_text()) == data
    setup.packages("repair", ())
    assert len(json.loads(settings.read_text())["packages"][0]["skills"]) == 2
