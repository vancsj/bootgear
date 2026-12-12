"""Bind native Pi sessions before provider state can be read or changed."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from bootgear_cli import clikit, hook_loader
from bootgear_cli.registrations import GearError


def _header(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        value = json.loads(handle.readline(1024 * 1024))
    if not isinstance(value, dict) or value.get("type") != "session":
        raise ValueError("Pi session file must start with a session header")
    return value


def bind_session(session: str, session_file: Path, header: dict | None = None) -> None:
    """Bind one persistent ID globally. Refuse copied fork identities before registration."""
    if hook_loader.safe_session(session) is None:
        raise ValueError("Pi session identity is missing or unsafe")
    path = session_file.expanduser().resolve()
    data = os.environ.get("XDG_DATA_HOME")
    base = Path(data).expanduser() / "bootgear" if data else Path.home() / ".bootgear"
    target = base / "pi-sessions" / f"{session}.json"
    with hook_loader._inventory_lock(target):
        registered = target.exists()
        if target.exists():
            value = json.loads(target.read_text(encoding="utf-8"))
            if value != {"session_file": str(path)}:
                raise ValueError(f"Pi session ID {session} is already bound to another session file")
        header = _header(path) if path.exists() else header
        if header is None and registered:
            return
        if not isinstance(header, dict):
            raise TypeError("Pi session header is unavailable")
        if header.get("id") != session:
            raise ValueError("Pi session header does not match the active session ID")
        parent = header.get("parentSession")
        if parent and _header(Path(parent)).get("id") == session:
            raise ValueError("Pi fork must have an ID distinct from its parent")
        if not registered:
            from bootgear_cli.coordination_store import write_json
            write_json(target, {"session_file": str(path)})


def validate_environment() -> None:
    path = os.environ.get("PI_SESSION_FILE")
    if path:
        try:
            bind_session(clikit.session_id() or "", Path(path))
        except (OSError, TypeError, ValueError) as error:
            raise GearError(str(error)) from error


def active_inventory() -> bool:
    return bool(os.environ.get("PI_SESSION_FILE")
                or hook_loader._read_entry(hook_loader.store_path(
                    "pi", None, clikit.caller_cwd())))


def write_inventory(payload: dict) -> None:
    if not isinstance(payload.get("cwd"), str) or not payload["cwd"]:
        raise ValueError("Pi inventory needs cwd")
    session = payload.get("session_id")
    session_file = payload.get("session_file")
    inventory = payload.get("inventory")
    if not isinstance(session, str) or hook_loader.safe_session(session) is None:
        raise ValueError("Pi session identity is missing or unsafe")
    if not isinstance(inventory, dict) or not isinstance(inventory.get("plugins"), list):
        raise TypeError("Pi inventory must contain a plugins list")
    problems = []
    for record in inventory["plugins"]:
        if (not isinstance(record, dict) or not isinstance(record.get("name"), str)
                or not isinstance(record.get("root"), str)
                or not Path(record["root"]).is_absolute()
                or type(record.get("enabled")) is not bool):
            problems.append(repr(record))
    if problems:
        raise ValueError("Invalid Pi providers: " + ", ".join(problems))
    if isinstance(session_file, str):
        bind_session(session, Path(session_file), payload.get("header"))
    activation = Path(payload["cwd"]).resolve()
    hook_loader._write_entry(hook_loader.store_path("pi", session), inventory, activation)
    hook_loader.write_profile_inventory("pi", activation, inventory)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, epilog="example: gear --host pi cli pi-context inventory < event.json")
    parser.add_argument("operation", choices=("inventory", "event", "obligations"))
    args = parser.parse_args()
    try:
        data = sys.stdin.buffer.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError("Pi event exceeds one megabyte")
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise TypeError("Pi event must be an object")
        if args.operation == "inventory":
            write_inventory(payload)
            print(json.dumps({"status": "ready"}))
        elif args.operation == "event":
            validate_environment()
            from bootgear_cli.pi_events import dispatch
            print(json.dumps(dispatch(payload)))
        else:
            from bootgear_cli import coordination
            caller = coordination.Caller.from_host_event(payload.get("participant"))
            try:
                with coordination.transaction(caller) as store:
                    assignments = [item["assignment_id"] for item in store.state["assignments"].values()
                                   if item["executor_seat"] == store.seat and item["status"] == "open"]
                    deliveries = [item["body"]["message_id"] for item in store.state["deliveries"]
                                  if item["recipient"] == store.seat and not item["ack"]]
                    print(json.dumps({"can_complete": not assignments and not deliveries,
                                      "assignments": assignments, "deliveries": deliveries}))
            except clikit.Refusal as error:
                if "no coordination store" not in error.message:
                    raise
                print(json.dumps({"can_complete": True}))
        return 0
    except (OSError, TypeError, ValueError, GearError) as error:
        print(f"Pi context: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
