import os
import sys
from pathlib import Path

import pytest

os.environ["BOOTGEAR_HOST"] = os.environ.get("BOOTGEAR_TEST_HOST", "claude")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
