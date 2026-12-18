from __future__ import annotations

import pytest
from bootgear_cli import hook_loader


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_cli_tests_resolve_each_host_profile_under_tmp_path(host: str, tmp_path) -> None:
    assert hook_loader.profile_root(host).is_relative_to(tmp_path.resolve())


@pytest.mark.parametrize(("host", "variable", "folder"), [
    ("claude", "CLAUDE_CONFIG_DIR", ".claude"),
    ("codex", "CODEX_HOME", ".codex"),
    ("pi", "PI_CODING_AGENT_DIR", ".pi/agent"),
])
def test_unset_profile_variable_uses_the_default_folder(host, variable, folder, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv(variable)
    assert hook_loader.profile_root(host).resolve() == (tmp_path / folder).resolve()
    assert hook_loader.default_profile_root(host).resolve() == (tmp_path / folder).resolve()
