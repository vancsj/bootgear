from quality import check


def test_test_processes_start_without_the_callers_session(monkeypatch):
    inherited = {"PI_SESSION_ID", "PI_SESSION_FILE", "BOOTGEAR_PI_MANAGED", "BOOTGEAR_PI_INSTANCE", "BOOTGEAR_PI_LISTENER",
                 "CODEX_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "BOOTGEAR_SESSION_ID", "BOOTGEAR_HOST",
                 "BOOTGEAR_COORDINATION_PARTICIPANT", "BOOTGEAR_COORDINATION_ROOT_SESSION_ID", "GEAR_CALLER_CWD"}
    for key in inherited:
        monkeypatch.setenv(key, "parent")
    monkeypatch.setenv("BOOTGEAR_TEST_REAL_GEAR", "1")
    for name, host in (("pytest-cli", None), ("pytest-engine-pi", "pi"), ("pi-extension", None)):
        env = check._check_environment(check.Check(name, (), host))
        assert env is not None
        assert not inherited.intersection(env)
        assert env["BOOTGEAR_TEST_REAL_GEAR"] == "1"
        if host:
            assert env["BOOTGEAR_TEST_HOST"] == host
