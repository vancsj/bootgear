from __future__ import annotations

import pytest
from bootgear_cli import hook_loader


@pytest.mark.parametrize("host", ["claude", "codex", "pi"])
def test_cli_tests_resolve_each_host_profile_under_tmp_path(host: str, tmp_path) -> None:
    assert hook_loader.profile_root(host).is_relative_to(tmp_path.resolve())
