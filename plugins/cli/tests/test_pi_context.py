"""Pi identity and enabled-provider boundaries (test standard R004 and R006)."""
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


def test_missing_inventory_cwd_is_refused_before_writes(tmp_path, monkeypatch):
    from bootgear_cli import pi_context
    data = tmp_path / "inventory"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    with pytest.raises(ValueError, match="Pi inventory needs cwd"):
        pi_context.write_inventory({"session_id": "missing-cwd", "inventory": {"plugins": []}})
    assert not data.exists()


def test_binding_refuses_duplicate_id_before_replacing_inventory(tmp_path):
    from bootgear_cli import pi_context
    with patch.dict(os.environ, {"XDG_DATA_HOME": str(tmp_path)}):
        first = tmp_path / "first.jsonl"
        second = tmp_path / "second.jsonl"
        first.write_text(json.dumps({"type": "session", "id": "same"}) + "\n")
        second.write_text(json.dumps({"type": "session", "id": "same", "parentSession": str(first)}) + "\n")
        pi_context.bind_session("same", first)
        pi_context.bind_session("same", first)
        with pytest.raises(ValueError, match="already bound|parent"):
            pi_context.bind_session("same", second)


def test_binding_rejects_unregistered_fork_reusing_parent_id(tmp_path):
    from bootgear_cli import pi_context
    parent, child = tmp_path / "parent.jsonl", tmp_path / "child.jsonl"
    parent.write_text(json.dumps({"type": "session", "id": "copied"}) + "\n")
    child.write_text(json.dumps({"type": "session", "id": "copied", "parentSession": str(parent)}) + "\n")
    with patch.dict(os.environ, {"XDG_DATA_HOME": str(tmp_path)}), pytest.raises(ValueError, match="parent"):
        pi_context.bind_session("copied", child)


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


def test_pi_discovery_excludes_unselected_checkout_providers(tmp_path):
    from bootgear_cli import gear
    root = Path(__file__).resolve().parents[3]
    inventory = {"plugins": [{"name": "cli", "root": str(root / "plugins/cli"), "enabled": True}]}
    with patch.dict(os.environ, {"BOOTGEAR_HOST": "pi", "PI_CODING_AGENT_DIR": str(tmp_path),
                                "XDG_DATA_HOME": str(tmp_path), "GEAR_CALLER_CWD": str(root)}, clear=True):
        hook_loader.write_profile_inventory("pi", root, inventory)
        assert set(gear.reconcile(root).plugins) == {"cli"}


def test_standalone_pi_context_uses_the_selected_profile_inventory(tmp_path):
    from bootgear_cli import gear
    root = Path(__file__).resolve().parents[3]
    inventory = {"plugins": [{"name": "cli", "root": str(root / "plugins/cli"), "enabled": True}]}
    with patch.dict(os.environ, {"BOOTGEAR_HOST": "pi", "BOOTGEAR_SESSION_ID": "standalone",
                                "PI_CODING_AGENT_DIR": str(tmp_path), "XDG_DATA_HOME": str(tmp_path),
                                "GEAR_CALLER_CWD": str(root)}, clear=True):
        hook_loader.write_profile_inventory("pi", root, inventory)
        assert set(gear.reconcile(root).plugins) == {"cli"}
