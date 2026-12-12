"""Select Bootgear resources in the active Pi user profile."""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from bootgear_cli.native_process import SetupError, run

if TYPE_CHECKING:
    from bootgear_cli.native_setup import Setup

SOURCE = "git:github.com/vancsj/bootgear"
BRIDGE = "plugins/cli/pi/index.ts"
REMOTE = re.compile(r"(?:git:|https://|git@|ssh://git@)github\.com[/:]vancsj/bootgear(?:\.git)?(?:[@#].+)?$")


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
        elif value.startswith(("/", "./", "../", "~/")):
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


def packages(setup: Setup, operation: str, selected: tuple[str, ...]) -> tuple[dict[str, dict], set[str], list[str]]:
    from bootgear_cli.native_setup import Catalog, _catalog_entries, _closure

    profile = setup.profile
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
    catalog = Catalog(root, setup.local)
    all_names = tuple(_catalog_entries(catalog, "pi"))
    previous = original["packages"][index] if index < len(original["packages"]) else None
    existing = previous if isinstance(previous, dict) else {}
    script = root / "pi/generate-views.mjs"
    if not script.is_file():
        raise SetupError(f"Missing Pi generator at {script}. Update the Bootgear source.")
    cmd = ["node", str(script)]
    run(cmd + (["--check"] if operation == "configure" else []), cwd=root, env=setup.env)
    manifest = json.loads((root / "pi/generated/catalog.json").read_text())["plugins"]
    filters = existing.get("skills")
    if filters is None:
        active = () if existing.get("autoload") is False or not previous else all_names
    else:
        paths = {"+" + path: name for name in all_names for path in manifest[name]["skills"].values()}
        if not isinstance(filters, list) or any(not isinstance(p, str) or p not in paths for p in filters):
            raise SetupError("Custom Pi skill filters detected. Resolve the selection in Pi before setup.")
        active = tuple(dict.fromkeys(paths[p] for p in filters))
    targets = selected or active or ("cli",)
    if operation == "install" and registered and selected:
        targets = tuple(dict.fromkeys((*active, *selected)))
    if operation != "install":
        if not active or set(selected) - set(active):
            raise SetupError("Select installed Pi plugins or run Install first.")
        targets = active
    closure = _closure(catalog, "pi", targets)
    skills = ["+" + path for name in sorted(closure) for path in manifest[name]["skills"].values()]
    if operation == "configure":
        if set(closure) != set(active):
            raise SetupError("The Pi selection lacks dependencies. Run Repair.")
        extensions = existing.get("extensions")
        if ((filters is not None and sorted(filters) != sorted(skills))
                or (extensions is not None and extensions != ["+" + BRIDGE])
                or (existing.get("autoload") is False and not extensions)):
            raise SetupError("The Pi selection is incomplete. Run Repair.")
    if operation != "configure" and (selected or existing or not previous):
        item = {**existing, "source": source, "autoload": False, "extensions": ["+" + BRIDGE],
                "skills": skills,
                "prompts": [], "themes": []}
        entries = original["packages"].copy()
        entries[index:index + 1] = [item]
        _save(profile, {**original, "packages": entries}, original)
    records = {name: {"name": name, "root": package.root, "enabled": True, "version": package.version}
               for name, package in closure.items()}
    return records, set(records), []
