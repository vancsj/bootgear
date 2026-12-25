"""Retry a truncated invitation (test-standard R004, R006)."""

from __future__ import annotations

import os
import subprocess

from .gear_test_support import GEAR, REPO
from .test_coordination import coordination, include_pi

__all__ = ["coordination"]


@include_pi
def test_truncated_invitation_is_a_usage_error_and_keeps_the_reservation(coordination):
    root, call, host = coordination
    call("main-a", "init")
    invitation = call("main-a", "reserve", "worker", "finder")["invitation"]
    state = root / "main-a" / "store.json"
    before = state.read_bytes()
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(root), BOOTGEAR_SESSION_ID="unseated",
               BOOTGEAR_COORDINATION_PARTICIPANT=":host")
    result = subprocess.run([str(GEAR), "--root", str(REPO), "--host", host,
                             "cli", "coordination", "join", invitation[:-1], "--json"],
                            env=env, text=True, capture_output=True, check=False)
    assert result.returncode == 2, result.stderr
    assert state.read_bytes() == before
    call("advisor-a", "join", invitation)
