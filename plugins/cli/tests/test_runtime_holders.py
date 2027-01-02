"""Verify the provider's real runtime lock through the host command."""
import json
import os
import subprocess
import time

import pytest
from bootgear_cli import runtime

from .gear_test_support import GEAR


@pytest.mark.real_gear
@pytest.mark.parametrize("host", ["pi", "claude", "codex"])
@pytest.mark.parametrize("command", ["heartbeat", "poll"])
def test_repair_identifies_live_listener(host, command, monkeypatch, tmp_path):
    session = "fixture-" + host
    env = dict(os.environ, BOOTGEAR_COORDINATION_DIR=str(tmp_path / "coordination"),
               BOOTGEAR_COORDINATION_PARTICIPANT=":host", BOOTGEAR_SESSION_ID=session)
    gear = [str(GEAR), "--host", host, "cli", "coordination"]
    subprocess.run([*gear, "init"], env=env, check=True, capture_output=True)
    if command == "poll":
        reservation = subprocess.run([*gear, "reserve", "finder", "finder", "--json"], env=env,
                                     check=True, capture_output=True)
        invitation = json.loads(reservation.stdout)["invitation"]
        subprocess.run([*gear, "launched", invitation], env=env, check=True, capture_output=True)
    monkeypatch.setattr(runtime, "REPAIR_WAIT_SECONDS", 0)
    with subprocess.Popen([*gear, command, "--wait", "20"], env=env, text=True,
                          stderr=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            deadline = time.monotonic() + 4
            while process.poll() is None and time.monotonic() < deadline:
                if list(runtime.environment_path().with_suffix(".holders").glob(f"{process.pid}-*.json")):
                    break
                try:
                    process.wait(timeout=0.05)
                except subprocess.TimeoutExpired:
                    pass
            assert process.poll() is None, process.communicate()
            with pytest.raises(runtime.RuntimeNotReady) as raised:
                runtime.setup(repair=True)
            message = str(raised.value)
            assert all(value in message for value in [session, str(process.pid), host, command]), message
        finally:
            process.terminate()
            process.wait(timeout=5)
