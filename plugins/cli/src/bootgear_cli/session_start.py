"""Accept SessionStart after the hook prepared session inventory."""

from bootgear_cli import clikit, coordination_hook


def main() -> int:
    if clikit.event_help("cli", "session-start", "stdin JSON from a native SessionStart hook.",
                         {"session_id": "example-session", "hook_event_name": "SessionStart"}):
        return 0
    coordination_hook.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
