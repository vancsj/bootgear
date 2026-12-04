"""Coordination help describes only states the store really has."""
import pytest
from bootgear_cli import coordination_cli


def test_replace_help_names_no_stale_state(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        coordination_cli._parser().parse_args(["replace", "--help"])
    assert raised.value.code == 0
    text = " ".join(capsys.readouterr().out.split())
    assert "stale" not in text
    assert "participant is not live" in text
