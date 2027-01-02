"""Select Bootgear resources in the active Pi user profile."""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from bootgear_cli.native_process import SetupError, run

if TYPE_CHECKING:
    from bootgear_cli.native_setup import Setup

SOURCE = "git:github.com/vancsj/bootgear"
BRIDGE = "plugins/cli/pi/index.ts"
REMOTE = re.compile(r"(?:git:(?:git@)?|https://|ssh://git@)github\.com[/:]vancsj/bootgear(?:\.git)?(?:[@#].+)?$")


def _settings(profile: Path) -> dict:
    path = profile / "settings.json"
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict) or not isinstance(data.setdefault("packages", []), list):
        raise SetupError(f"Invalid Pi settings at {path}. Expected an object with a packages list.")
    return data


def _entry(profile: Path, data: dict, source: Path | None, local: bool) -> tuple[int, str, Path] | None:
    found = []
    for i, item in enumerate(data["packages"]):
        value = item.get("source") if isinstance(item, dict) else item
        if not isinstance(value, str) or not value:
            raise SetupError(f"Invalid Pi package at index {i}.")
        if REMOTE.fullmatch(value):
            root = (profile / "git/github.com/vancsj/bootgear").resolve()
        elif not value.startswith(("npm:", "git:", "https://", "ssh://")):
            root = (profile / Path(value).expanduser()).resolve()
            if root != source and not (root / BRIDGE).is_file():
                continue
        else:
            continue
        if local and source and root != source:
            raise SetupError(f"Pi already uses Bootgear at {root}. Select that source or remove it in Pi.")
        found.append((i, value, root))
    if len(found) > 1:
        raise SetupError("Multiple Bootgear sources in Pi settings. Keep one source and retry setup.")
    return found[0] if found else None


def registered_root(profile: Path, source: Path | None, local: bool) -> Path | None:
    entry = _entry(profile, _settings(profile), source, local)
    return entry[2] if entry else None


def _save(profile: Path, settings: dict, original: dict) -> None:
    if settings == original:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=profile, delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(settings, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
            stream.close()
            if _settings(profile) != original:
                raise SetupError("Pi settings changed during setup. Retry with the current settings.")
            os.replace(temp, profile / "settings.json")
        finally:
            temp.unlink(missing_ok=True)


def _sdk() -> Path | None:
    """Locate the SDK next to the native npm entry or the managed Pi launcher."""
    entry = shutil.which("pi")
    if not entry:
        raise SetupError("Install Pi and retry setup.")
    executable = Path(entry).resolve()
    managed = executable.parent.parent / "install"
    version = managed / "current-version"
    if version.is_file():
        package = managed / "releases" / version.read_text().strip() / "node_modules/@earendil-works/pi-coding-agent"
        executable = package / "dist/cli.js"
    for parent in executable.parents:
        if parent.name == "dist" and (parent / "index.js").is_file():
            return parent / "index.js"
    return None


def _selection(setup: Setup, root: Path, scope: str) -> dict:
    directory = Path(__file__).resolve().parents[2] / "pi"
    env = {**setup.env, "PI_OFFLINE": "1"}
    sdk = _sdk()
    if sdk:
        probe = ["node", str(directory / "setup-selection.mjs"), str(sdk), str(root), str(setup.profile), scope]
        return json.loads(run(probe, cwd=setup.caller, env=env))

    # Wrappers and compiled Pi expose the SDK to extensions. Isolate both migration targets.
    with tempfile.TemporaryDirectory() as temporary:
        workspace = Path(temporary)
        env["PI_CODING_AGENT_DIR"] = str(workspace / "profile")
        env["BOOTGEAR_PI_PROBE"] = json.dumps([str(root), str(setup.caller), str(setup.profile), scope])
        command = ["pi", "--offline", "--mode", "rpc", "--no-session", "--no-approve", "--no-extensions",
                   "--no-skills", "--no-context-files", "--no-mcp", "-e", str(directory / "setup-extension.ts")]
        run(command, cwd=workspace, env=env)
        result = workspace / "selection.json"
        if not result.is_file():
            raise SetupError("Pi could not load the setup extension. Check the Pi installation and retry.")
        data = json.loads(result.read_text())
        if "error" in data:
            raise SetupError(data["error"])
        return data


@contextmanager
def packages(setup: Setup, operation: str, selected: tuple[str, ...]) -> Iterator[tuple[dict[str, dict], set[str], list[str]]]:
    """Publish the selection only after runtime preparation succeeds."""
    from bootgear_cli.native_setup import Catalog, _catalog_entries, _closure

    profile = setup.caller / ".pi" if setup.pi_project else setup.profile
    original = _settings(profile)
    entry = _entry(profile, original, setup.source, setup.local)
    registered = entry is not None
    if not entry:
        if operation != "install" or not setup.source:
            raise SetupError("Bootgear is absent from this Pi profile. Choose Install first.")
        _closure(Catalog(setup.source, setup.local), "pi", selected or ("cli",))
        profile.mkdir(parents=True, exist_ok=True)
        if setup.local:
            entry = (len(original["packages"]), str(setup.source), setup.source)
        else:
            run(["pi", "install", SOURCE, "--no-approve"], cwd=setup.caller, env=setup.env)
            original = _settings(profile)
            entry = _entry(profile, original, None, False)
            if not entry:
                raise SetupError("Pi did not register the Bootgear package.")
    index, source, root = entry
    if setup.pi_project and root != Path(__file__).resolve().parents[4]:
        raise SetupError("Run the project package's own Gear from the trusted project folder.")
    setup.pi_root = root
    catalog = Catalog(root, setup.local)
    all_names = tuple(_catalog_entries(catalog, "pi"))
    previous = original["packages"][index] if index < len(original["packages"]) else None
    existing = previous if isinstance(previous, dict) else {}
    script = root / "pi/generate-views.mjs"
    if not script.is_file():
        raise SetupError(f"Missing Pi generator at {script}. Update the Bootgear source.")
    cmd = ["node", str(script)]
    run(cmd + (["--check"] if operation == "configure" else []), cwd=root, env=setup.env)
    if operation != "install":
        scope = "project" if setup.pi_project else "user"
        result = _selection(setup, root, scope)
        active = set(result["active"])
        issues = result["issues"]
        pending = []
        if issues or (not active and operation == "configure") or set(selected) - active:
            detail = "Missing dependencies. " + ". ".join(issues) if issues else "No matching active selection."
            message = f"{detail} Enable the required skills for {source} in {scope} pi config. Then run /reload."
            if operation == "configure" or set(selected) - active:
                raise SetupError(message)
            pending.append(message)
        closure = _closure(catalog, "pi", tuple(active))
        records = {name: {"name": name, "root": package.root, "enabled": True, "version": package.version}
                   for name, package in closure.items()}
        yield records, active, pending
        return
    manifest = json.loads((root / "pi/generated/catalog.json").read_text())["plugins"]
    patterns = {name: f"pi/generated/{name}/skills/*/SKILL.md" for name in all_names}
    filters = existing.get("skills")
    if filters is None:
        active = () if existing.get("autoload") is False or not previous else all_names
    else:
        paths = {"+" + path: name for name in all_names for path in manifest[name]["skills"].values()}
        paths.update({pattern: name for name, pattern in patterns.items()})
        if not isinstance(filters, list) or any(not isinstance(p, str) or p not in paths for p in filters):
            raise SetupError("Custom Pi skill filters detected. Resolve the selection in Pi before setup.")
        active = tuple(dict.fromkeys(paths[p] for p in filters))
    targets = selected or active or ("cli",)
    if registered and selected:
        targets = tuple(dict.fromkeys((*active, *selected)))
    closure = _closure(catalog, "pi", targets)
    skills = [patterns[name] for name in sorted(closure)]
    records = {name: {"name": name, "root": package.root, "enabled": True, "version": package.version}
               for name, package in closure.items()}
    yield records, set(records), []
    if selected or existing or not previous:
        item = {**existing, "source": source, "autoload": False, "extensions": ["+" + BRIDGE],
                "skills": skills,
                "prompts": [], "themes": []}
        entries = original["packages"].copy()
        entries[index:index + 1] = [item]
        _save(profile, {**original, "packages": entries}, original)
