from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from bootgear_cli import native_setup, pi_setup, runtime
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
    shutil.copyfile(repo / "package.json", root / "package.json")
    profile = tmp_path / "profile"
    profile.mkdir()
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(profile))
    # Pi reports the selection. These tests supply the report and never start Pi.
    monkeypatch.setattr(pi_setup, "_selection", lambda *args: {"active": ["cli"], "issues": []})
    return Setup("pi", tmp_path, root, True)


def test_pi_startup_refreshes_generated_skills_without_setup(setup):
    setup.packages("install", ("cli",))
    source = setup.source / "plugins/cli/skills/gear/SKILL.md"
    view = setup.source / "pi/generated/cli/skills/bootgear-cli-gear/SKILL.md"
    source.write_text(source.read_text().replace("description: ", "description: Updated "))
    check = ["node", "--input-type=module", "-e",
             "import {verifyViews} from './pi/generate-views.mjs'; verifyViews(process.cwd(), {repair:true})"]
    subprocess.run(check, cwd=setup.source, check=True)
    assert "description: Updated " in view.read_text()
    before = view.stat()
    subprocess.run(check, cwd=setup.source, check=True)
    assert view.stat().st_ino == before.st_ino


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
    assert entry["skills"] == [f"pi/generated/{name}/skills/*/SKILL.md" for name in ("advisor", "cli", "test")]


@pytest.mark.parametrize("package", ["test", "cli"], ids=["dependency", "incomplete-skills"])
def test_repair_same_revision_and_missing_dependencies(setup, package, monkeypatch):
    setup.packages("install", (package,))
    settings = setup.profile / "settings.json"
    data = json.loads(settings.read_text())
    if package == "cli":
        data["packages"][0]["skills"] = ["+pi/generated/cli/skills/bootgear-cli-gear/SKILL.md"]
        settings.write_text(json.dumps(data))
        assert setup.packages("configure", ())[1] == {"cli"}
        assert json.loads(settings.read_text()) == data
        setup.packages("repair", ())
        assert json.loads(settings.read_text()) == data
        return
    entry = data["packages"][0]
    entry["skills"] = [path for path in entry["skills"] if "/test/" in path]
    settings.write_text(json.dumps(data))
    monkeypatch.setattr(pi_setup, "_selection", lambda *args: {"active": [], "issues": ["test needs cli"]})
    with pytest.raises(SetupError, match="dependencies"):
        setup.packages("configure", ())
    view = next(setup.source.glob("pi/generated/test/skills/*/SKILL.md"))
    original = view.read_bytes()
    view.write_text("stale")
    with pytest.raises(SetupError, match="stale"):
        setup.packages("configure", ())
    assert view.read_text() == "stale"
    _, active, pending = setup.packages("repair", ())
    assert not active and "cli" in pending[0] and "pi config" in pending[0]
    assert json.loads(settings.read_text()) == data
    assert view.read_bytes() == original
    view.unlink()
    setup.packages("repair", ())
    assert view.read_bytes() == original
    assert setup.packages("install", ("cli",))[1] == {"test", "cli"}
    assert len(json.loads(settings.read_text())["packages"]) == 1


def test_busy_runtime_leaves_pi_selection_unchanged(setup, monkeypatch, tmp_path):
    setup.packages("install", ("cli",))
    settings = setup.profile / "settings.json"
    data = json.loads(settings.read_text())
    data["packages"][0]["skills"] = ["+pi/generated/cli/skills/bootgear-cli-gear/SKILL.md"]
    settings.write_text(json.dumps(data))
    monkeypatch.setattr(native_setup, "_installer", lambda host: setup)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    environment = runtime.environment_path(setup.source / "plugins/cli")
    environment.parent.mkdir(parents=True)
    with environment.with_suffix(".lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        with pytest.raises(runtime.RuntimeNotReady, match="using the runtime"):
            native_setup.execute_setup("pi", "repair", ())
    assert json.loads(settings.read_text()) == data


def test_git_pin_survives_repair_and_duplicate_sources_are_refused(setup):
    root = setup.profile / "git/github.com/vancsj/bootgear"
    root.parent.mkdir(parents=True)
    setup.source.rename(root)
    setup.source = None
    setup.local = False
    settings = setup.profile / "settings.json"
    pin = SOURCE + "@release"
    settings.write_text(json.dumps({"packages": [pin]}))
    assert setup.packages("repair", ())[1] == {"cli"}
    assert json.loads(settings.read_text())["packages"] == [pin]
    bad = json.dumps({"packages": [pin, SOURCE]})
    settings.write_text(bad)
    with pytest.raises(SetupError, match="Multiple"):
        setup.packages("repair", ())
    assert settings.read_text() == bad


@pytest.mark.parametrize("autoload", [True, False])
def test_repair_keeps_exact_selection_and_legacy_data(setup, autoload):
    setup.packages("install", ("cli",))
    settings = setup.profile / "settings.json"
    data = json.loads(settings.read_text())
    data["apiKeys"] = {"fixture": "placeholder"}
    data["packages"][0].update(autoload=autoload, skills=["+pi/generated/cli/skills/bootgear-cli-gear/SKILL.md"])
    settings.write_text(json.dumps(data))
    original = settings.read_bytes()
    legacy = setup.profile / "commands"
    legacy.mkdir()
    project_commands = setup.caller / ".pi/commands"
    project_commands.mkdir(parents=True)
    assert setup.packages("repair", ())[1] == setup.packages("configure", ())[1] == {"cli"}
    assert project_commands.exists() and not (setup.profile / "auth.json").exists()
    assert legacy.exists() and settings.read_bytes() == original


@pytest.mark.parametrize("failure", ["settings", "interpreter", "inventory", "defaults"])
def test_repair_preserves_profile_on_failure(setup, monkeypatch, tmp_path, failure):
    from bootgear_cli import hook_loader
    active = setup.packages("install", ("engine",))[1]
    monkeypatch.setattr(pi_setup, "_selection", lambda *args: {"active": sorted(active), "issues": []})
    monkeypatch.setattr(native_setup, "_installer", lambda host: setup)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "private"))
    profile = hook_loader.store_path("pi", None, setup.caller)
    profile.parent.mkdir(parents=True)
    profile.write_bytes(b"old inventory")
    python = runtime.data_root() / "python"
    python.write_bytes(b"old interpreter")
    settings = setup.profile / "settings.json"
    original = settings.read_bytes()

    def prepare(*args, **kwargs):
        if failure == "settings":
            settings.write_bytes(original + b"\n")
        return tmp_path

    monkeypatch.setattr(runtime, "setup", prepare)
    replace, link = os.replace, os.link

    def fail(operation, source, destination, **kwargs):
        blocked = {"interpreter": python, "inventory": profile, "defaults": setup.profile / "debate-parties.yaml"}
        if destination == blocked.get(failure):
            raise OSError("publication failed")
        return operation(source, destination, **kwargs)

    monkeypatch.setattr(os, "replace", lambda src, dst, **kw: fail(replace, src, dst, **kw))
    monkeypatch.setattr(os, "link", lambda src, dst, **kw: fail(link, src, dst, **kw))
    with pytest.raises((OSError, SetupError)):
        native_setup.execute_setup("pi", "repair", ())
    assert settings.read_bytes() == original + (b"\n" if failure == "settings" else b"")
    assert profile.read_bytes() == b"old inventory"
    assert python.read_bytes() == b"old interpreter"
    assert not list(setup.profile.glob("*.yaml"))
