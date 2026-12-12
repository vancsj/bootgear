"""Pi signers preserve the full identity (test standard R004 and R006)."""
from pathlib import Path

import pytest
from ledgerlib.context import InvocationContext
from ledgerlib.identity import resolve_identity
from ledgerlib.nudge_activity import classify


def test_pi_signer_uses_the_full_native_session():
    assert resolve_identity(InvocationContext(Path.cwd(), "pi", "full-native-id")) == "pi:full-native-id"


def test_pi_refuses_a_conflicting_signer():
    with pytest.raises(SystemExit, match="conflicts"):
        resolve_identity(InvocationContext(Path.cwd(), "pi", "full-native-id"), "other")


def test_pi_rejects_unsafe_session_with_host_diagnostic():
    with pytest.raises(SystemExit, match="Pi session_id"):
        resolve_identity(InvocationContext(Path.cwd(), "pi", "unsafe/id"))


def test_pi_search_and_worker_lookup_count_as_native_activity():
    assert classify("grep", {"pattern": "term"}).investigation
    assert classify("bootgear_gear", {"argv": ["memory-ledger", "ledger", "resolve", "term"]}).lookup
