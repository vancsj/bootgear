"""Shared package layout and active-host behavior contracts."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "plugins" / "engine" / "src"))

from engine import config


def test_marketplaces_use_one_source_for_every_plugin() -> None:
    populations = []
    for marketplace in (REPO / ".claude-plugin/marketplace.json",
                        REPO / ".agents/plugins/marketplace.json"):
        entries = json.loads(marketplace.read_text())["plugins"]
        names = [entry["name"] for entry in entries]
        assert len(names) == len(set(names)), marketplace
        populations.append(set(names))
        for entry in entries:
            assert entry["source"] == f"./plugins/{entry['name']}", entry
            root = REPO / 'plugins' / entry['name']
            manifests = [root / host / 'plugin.json' for host in ('.claude-plugin', '.codex-plugin')]
            for path in manifests:
                assert path.is_file(), path
            claude, codex = (json.loads(path.read_text()) for path in manifests)
            assert claude['version'] == codex['version'], entry['name']
    assert populations[0] == populations[1]


def test_independent_engine_and_converge_use_the_same_seat_rules() -> None:
    engine = REPO / "plugins/engine/src/engine/seats.py"
    converge = REPO / "plugins/converge/src/converge/seats.py"
    assert converge.read_bytes() == engine.read_bytes()


@pytest.mark.parametrize("host", ("claude", "codex"))
def test_config_uses_the_active_host_session_context(tmp_path: Path, host: str) -> None:
    for name in ("claude", "codex"):
        folder = tmp_path / f".{name}"
        folder.mkdir()
        (folder / "profile.yaml").write_text(f"source: {name}\n")
    with patch.dict(os.environ, {"HOME": str(tmp_path)}, clear=True):
        os.environ[{"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_SESSION_ID"}[host]] = "fixture"
        data = config.resolve("profile", tmp_path, None, None, None, False)
    assert data["effective"] == {"source": host}
