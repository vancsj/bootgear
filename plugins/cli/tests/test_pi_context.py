"""Pi identity and enabled-provider boundaries."""
import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest
from bootgear_cli import clikit, hook_loader, host_context


def test_pi_context_never_borrows_another_host_identity():
    with patch.dict(os.environ, {"BOOTGEAR_HOST": "pi", "CODEX_SESSION_ID": "other"}, clear=True):
        assert host_context.session_id() is None
        os.environ["PI_SESSION_ID"] = "native-id"
        assert host_context.session_id() == "native-id"
        assert host_context.session_id("explicit") == "explicit"
        assert "--host pi" in clikit.gear_command("cli", "coordination")


def test_pi_profile_uses_native_agent_directory(tmp_path):
    with patch.dict(os.environ, {"PI_CODING_AGENT_DIR": str(tmp_path)}):
        assert hook_loader.profile_root("pi") == tmp_path


@pytest.mark.parametrize("command", ["list", "reconcile"])
def test_missing_pi_inventory_points_to_setup_repair(tmp_path, capsys, command):
    from bootgear_cli import gear
    path = tmp_path / "session.jsonl"
    path.write_text(json.dumps({"type": "session", "id": "unregistered"}) + "\n")
    with patch.dict(os.environ, {"PI_SESSION_ID": "unregistered", "PI_SESSION_FILE": str(path),
                                 "PI_CODING_AGENT_DIR": str(tmp_path),
                                 "XDG_DATA_HOME": str(tmp_path)}, clear=True):
        assert gear.main(["--host", "pi", command]) == 2
    error = capsys.readouterr().err
    assert "--host pi cli setup --operation repair" in error
    assert "/reload" in error


def test_missing_inventory_cwd_is_refused_before_writes(tmp_path, monkeypatch):
    from bootgear_cli import pi_context
    data = tmp_path / "inventory"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    with pytest.raises(ValueError, match="Pi inventory needs cwd"):
        pi_context.write_inventory({"session_id": "missing-cwd", "inventory": {"plugins": []}})
    assert not data.exists()


@pytest.mark.parametrize("bound", [True, False], ids=["duplicate", "parent-id"])
def test_binding_refuses_duplicate_id_before_replacing_inventory(tmp_path, bound):
    from bootgear_cli import pi_context
    with patch.dict(os.environ, {"XDG_DATA_HOME": str(tmp_path)}):
        first = tmp_path / "first.jsonl"
        second = tmp_path / "second.jsonl"
        first.write_text(json.dumps({"type": "session", "id": "same"}) + "\n")
        second.write_text(json.dumps({"type": "session", "id": "same", "parentSession": str(first)}) + "\n")
        if bound:
            pi_context.bind_session("same", first)
            pi_context.bind_session("same", first)
        with pytest.raises(ValueError, match="already bound|parent" if bound else "parent"):
            pi_context.bind_session("same", second)


def test_binding_supports_native_lazy_session_files(tmp_path):
    from bootgear_cli import pi_context
    path = tmp_path / "lazy.jsonl"
    with patch.dict(os.environ, {"XDG_DATA_HOME": str(tmp_path), "BOOTGEAR_HOST": "pi",
                                "BOOTGEAR_SESSION_ID": "lazy", "PI_SESSION_FILE": str(path)}):
        pi_context.bind_session("lazy", path, {"type": "session", "id": "lazy"})
        pi_context.validate_environment()


def test_public_gear_refuses_a_duplicate_id_before_reading_workflow(tmp_path, capsys):
    from bootgear_cli import gear, pi_context
    first, copied = tmp_path / "first.jsonl", tmp_path / "copied.jsonl"
    header = json.dumps({"type": "session", "id": "public-duplicate"}) + "\n"
    first.write_text(header)
    copied.write_text(header)
    state = tmp_path / "parent.md"
    state.write_text("parent workflow remains unchanged")
    with patch.dict(os.environ, {"XDG_DATA_HOME": str(tmp_path), "BOOTGEAR_HOST": "pi",
                                "BOOTGEAR_SESSION_ID": "public-duplicate", "PI_SESSION_FILE": str(copied)}):
        pi_context.bind_session("public-duplicate", first)
        assert gear.main(["--host", "pi", "engine", "task", "session", "read"]) == 2
    assert "already bound" in capsys.readouterr().err
    assert state.read_text() == "parent workflow remains unchanged"


@pytest.mark.parametrize("session", [None, "standalone"], ids=["checkout", "standalone"])
def test_pi_discovery_excludes_unselected_checkout_providers(tmp_path, session):
    from bootgear_cli import gear
    root = Path(__file__).resolve().parents[3]
    inventory = {"plugins": [{"name": "cli", "root": str(root / "plugins/cli"), "enabled": True}]}
    with patch.dict(os.environ, {"BOOTGEAR_HOST": "pi", "PI_CODING_AGENT_DIR": str(tmp_path),
                                "XDG_DATA_HOME": str(tmp_path), "GEAR_CALLER_CWD": str(root)}, clear=True):
        if session:
            os.environ["BOOTGEAR_SESSION_ID"] = session
        hook_loader.write_profile_inventory("pi", root, inventory)
        assert set(gear.reconcile(root).plugins) == {"cli"}


def test_managed_activation_survives_reconcile_with_duplicate_ephemeral_id(tmp_path, monkeypatch, capsys):
    from bootgear_cli import gear, pi_context
    root = Path(__file__).resolve().parents[3]
    monkeypatch.setenv("BOOTGEAR_PI_MANAGED", "1")
    monkeypatch.setenv("BOOTGEAR_HOST", "pi")
    monkeypatch.setenv("PI_SESSION_ID", "example")
    monkeypatch.setenv("GEAR_CALLER_CWD", str(tmp_path))
    providers = [{"name": "cli", "root": str(root / "plugins/cli"), "enabled": True}]
    for instance, records in [("first", providers), ("other", [])]:
        monkeypatch.setenv("BOOTGEAR_PI_INSTANCE", instance)
        pi_context.write_inventory({"cwd": str(tmp_path), "session_id": "example", "inventory": {"plugins": records}})
    for instance, expected in [("first", {"cli"}), ("other", set())]:
        monkeypatch.setenv("BOOTGEAR_PI_INSTANCE", instance)
        for command in ["list", "reconcile", "list"]:
            assert gear.main(["--host", "pi", command, "--json"]) == 0
            assert set(json.loads(capsys.readouterr().out)["plugins"]) == expected
    assert not hook_loader.store_path("pi", None, tmp_path).exists()
    hook_loader.store_path("pi", "example").unlink()
    assert gear.main(["--host", "pi", "list"]) == 2
    assert "/reload" in capsys.readouterr().err
