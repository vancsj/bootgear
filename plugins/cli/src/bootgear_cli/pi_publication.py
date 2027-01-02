"""Stage Pi Repair outputs and undo only writes that still belong to this run."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from bootgear_cli import hook_loader, runtime
from bootgear_cli.native_process import SetupError


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def snapshot(profile: Path, project: Path | None) -> dict[Path, bytes | None]:
    folders = [profile, project] if project else [profile]
    return {folder / "settings.json": _read(folder / "settings.json") for folder in folders if folder}


def publish(activation: Path, inventory: object, defaults: dict[Path, str],
            settings: dict[Path, bytes | None]) -> tuple[list[str], Path]:
    interpreter = runtime.interpreter_path()
    profile = hook_loader.store_path("pi", None, activation)
    record = {"inventory": inventory, "activation": str(activation.resolve())}
    outputs = {**defaults, profile: json.dumps(record), runtime.data_root() / "python": f"{interpreter}\n"}
    staged: dict[Path, Path] = {}
    backups: dict[Path, Path] = {}
    written: dict[Path, os.stat_result] = {}

    def stage(path: Path, data: bytes) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            try:
                stream.write(data)
                stream.close()
            except BaseException:
                temp.unlink(missing_ok=True)
                raise
            return temp

    def check() -> None:
        if any(_read(path) != saved for path, saved in settings.items()):
            raise SetupError("Pi settings changed during setup. Retry with the current settings.")

    with hook_loader._inventory_lock(profile):
        try:
            for path, content in outputs.items():
                if path in defaults and path.exists():
                    continue
                staged[path] = stage(path, content.encode())
                if path not in defaults:
                    if path.is_symlink():
                        raise SetupError(f"Move the link at {path} aside and retry setup.")
                    if (previous := _read(path)) is not None:
                        backups[path] = stage(path, previous)
            check()
            for path, temp in staged.items():
                identity = temp.stat()
                if path in defaults:
                    try:
                        os.link(temp, path)
                    except FileExistsError:
                        continue
                else:
                    os.replace(temp, path)
                written[path] = identity
            check()
        except BaseException as cause:
            errors = []
            for path, identity in reversed(written.items()):
                try:
                    if not os.path.samestat(identity, path.lstat()) or _read(path) != outputs[path].encode():
                        continue
                    if path in backups:
                        os.replace(backups[path], path)
                    else:
                        path.unlink()
                except FileNotFoundError:
                    continue
                except OSError as error:
                    errors.append(f"{path}: {error}. Backup: {backups.pop(path, None)}")
            if errors:
                raise SetupError(f"{cause}. Restore failed. " + " ".join(errors)) from cause
            raise
        finally:
            for temp in [*staged.values(), *backups.values()]:
                temp.unlink(missing_ok=True)
    return [str(path) for path in written if path in defaults], interpreter
