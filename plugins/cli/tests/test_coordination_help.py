"""Coordination help names the conditions for replacement."""
import pytest
from bootgear_cli import coordination_cli


def test_replace_help_names_required_conditions(capsys: pytest.CaptureFixture[str], monkeypatch) -> None:
    monkeypatch.setattr("sys.argv", ["coordination", "replace", "--help"])
    with pytest.raises(SystemExit) as raised:
        coordination_cli.main()
    assert raised.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    for condition in ("occupant", "not live", "status", "grace"):
        assert condition in text
