"""Pi signers preserve the full identity (test standard R004 and R006)."""
from pathlib import Path

import pytest
from ledgerlib.context import InvocationContext
from ledgerlib.identity import resolve_identity
from ledgerlib.nudge_activity import classify


@pytest.mark.parametrize("session,signer,problem", [
    pytest.param("full-native-id", None, None, id="full-native-session"),
    pytest.param("full-native-id", "other", "conflicts", id="conflicting-signer"),
    pytest.param("unsafe/id", None, "Pi session_id", id="unsafe-session"),
])
def test_pi_signer_uses_the_full_native_session(session, signer, problem):
    context = InvocationContext(Path.cwd(), "pi", session)
    if problem:
        with pytest.raises(SystemExit, match=problem):
            resolve_identity(context, signer)
    else:
        assert resolve_identity(context, signer) == "pi:full-native-id"


def test_pi_search_and_worker_lookup_count_as_native_activity():
    assert classify("grep", {"pattern": "term"}).investigation
    assert classify("bootgear_gear", {"argv": ["memory-ledger", "ledger", "resolve", "term"]}).lookup
