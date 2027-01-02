"""Generate Pi skill files in isolated packages. No test starts Pi."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

CLI = "pi/generated/cli/skills/"
GEAR = CLI + "bootgear-cli-gear/SKILL.md"


@pytest.fixture
def package(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parents[3]
    root = tmp_path / "package"
    for directory in (".claude-plugin", "pi", "plugins"):
        shutil.copytree(repo / directory, root / directory, ignore=shutil.ignore_patterns(
            "generated", ".venv", "__pycache__", ".pytest_cache", "node_modules"))
    shutil.copyfile(repo / "package.json", root / "package.json")
    monkeypatch.setenv("HOME", str(tmp_path))
    return root


def generate(root):
    subprocess.run(["node", "pi/generate-views.mjs"], cwd=root, check=True)


@pytest.mark.parametrize("damage", ["catalog", "unrelated", "symlink"])
def test_generation_ownership(package, damage):
    generate(package)
    catalog = package / "pi/generated/catalog.json"
    if damage == "catalog":
        catalog.unlink()
        generate(package)
        assert catalog.is_file()
        return
    extra = catalog.parent / "extra"
    if damage == "symlink":
        extra.symlink_to(package / GEAR)
    else:
        extra.write_text("keep")
    before = extra.read_bytes()
    result = subprocess.run(["node", "pi/generate-views.mjs"], cwd=package, capture_output=True, check=False)
    assert result.returncode and extra.read_bytes() == before


def test_interrupted_generation_recovers_after_checkout_cleanup(package):
    subprocess.run(["git", "init", "-q"], cwd=package, check=True)
    subprocess.run(["git", "add", "."], cwd=package, check=True)
    generate(package)
    (package / GEAR).write_text("stale")
    injection = package.parent / "stop.mjs"
    injection.write_text("""
import fs from 'node:fs'
import {syncBuiltinESMExports} from 'node:module'
const rename=fs.renameSync
fs.renameSync=(from,to)=>{
  rename(from,to)
  if(from.endsWith('/pi/generated')) process.exit(42)
}
syncBuiltinESMExports()
""")
    result = subprocess.run(["node", "pi/generate-views.mjs"], cwd=package, check=False, capture_output=True,
                            env={**os.environ, "NODE_OPTIONS": "--import=" + injection.as_uri()})
    assert result.returncode and not (package / "pi/generated").exists(), result.stderr
    subprocess.run(["git", "clean", "-fdx"], cwd=package, check=True)
    generate(package)
    assert (package / GEAR).read_text().startswith("---")


def test_second_writer_waits_for_the_first(package):
    generate(package)
    (package / GEAR).write_text("stale")
    pause = package.parent / "pause.mjs"
    pause.write_text("""
import fs from 'node:fs'
import {syncBuiltinESMExports} from 'node:module'
const rename=fs.renameSync
fs.renameSync=(from,to)=>{
  rename(from,to)
  if (!from.endsWith('/pi/generated')) return
  fs.writeFileSync('../paused','')
  const limit=Date.now()+10000
  while(!fs.existsSync('../release') && Date.now()<limit)
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,20)
}
syncBuiltinESMExports()
""")
    writer = ["node", "pi/generate-views.mjs"]
    with subprocess.Popen(writer, cwd=package, env={**os.environ, "NODE_OPTIONS": "--import=" + pause.as_uri()}) as first:
        deadline = time.monotonic() + 10
        while not (package.parent / "paused").exists():
            assert time.monotonic() < deadline and first.poll() is None
            try:
                first.wait(timeout=0.02)
            except subprocess.TimeoutExpired:
                pass
        with subprocess.Popen(writer, cwd=package) as second:
            try:
                with pytest.raises(subprocess.TimeoutExpired):
                    second.wait(timeout=1)
            finally:
                (package.parent / "release").touch()
            assert first.wait(timeout=10) == second.wait(timeout=10) == 0
    assert (package / GEAR).read_text().startswith("---")


def test_generation_keeps_the_running_node(package, monkeypatch):
    node = shutil.which("node")
    assert node
    other = package.parent / "node"
    other.write_text("#!/bin/sh\nexit 42\n")
    other.chmod(0o755)
    monkeypatch.setenv("PATH", str(package.parent) + os.pathsep + os.environ["PATH"])
    subprocess.run([node, "pi/generate-views.mjs"], cwd=package, check=True)
    assert (package / GEAR).exists()


@pytest.mark.parametrize("catalog", [
    "digests", "legacy", "untracked", "legacy-asset", "legacy-skill",
    "legacy-large-history", "legacy-large-view", "legacy-unavailable",
])
def test_refresh_removes_only_verified_obsolete_files(package, catalog):
    source = package / "plugins/cli/references/obsolete.md"
    previous = package / "pi/generated/cli/references/obsolete.md"
    content = b"See cli:gear."
    expected = b"See bootgear-cli-gear."
    if catalog == "legacy-asset":
        source = package / "plugins/cli/skills/gear/agents/openai.yaml"
        previous = (package / GEAR).parent / "agents/openai.yaml"
        content = expected = b"display_name: cli:gear"
    if catalog == "legacy-skill":
        source = package / "plugins/cli/skills/obsolete/SKILL.md"
        previous = package / CLI / "bootgear-cli-obsolete/SKILL.md"
        content = b"---\nname: obsolete\ndescription: See cli:gear.\n---\n"
        expected = b"---\nname: bootgear-cli-obsolete\ndescription: See bootgear-cli-gear.\n---\n"
    if catalog.startswith("legacy-large"):
        source = package / "plugins/cli/skills/gear/assets/example.bin"
        previous = (package / GEAR).parent / "assets/example.bin"
        content = expected = b"\xff\x00" * (2**20 if catalog == "legacy-large-view" else 1)
    source.parent.mkdir(exist_ok=True, parents=True)
    source.write_bytes(content)
    git = ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid"]
    if catalog != "digests":
        subprocess.run([*git, "init", "-q"], cwd=package, check=True)
        if catalog.startswith("legacy"):
            subprocess.run([*git, "add", str(source)], cwd=package, check=True)
        subprocess.run([*git, "commit", "--allow-empty", "-qm", "Old source"], cwd=package, check=True)
    generate(package)
    if catalog != "digests":
        path = package / "pi/generated/catalog.json"
        data = json.loads(path.read_text())
        del data["files"]
        path.write_text(json.dumps(data))
    if catalog.startswith("legacy-"):
        intermediate = bytes(2**21) if catalog.startswith("legacy-large") else content + b"\nIntermediate update\n"
        source.write_bytes(intermediate)
        subprocess.run([*git, "commit", "-qam", "Edit without regenerating"], cwd=package, check=True)
        if catalog == "legacy-unavailable":
            blob = subprocess.check_output([*git, "hash-object", str(source)], cwd=package, text=True).strip()
            (package / ".git/objects" / blob[:2] / blob[2:]).rename(package.parent / "missing-blob")
    source.unlink()
    if catalog == "legacy-skill":
        source.parent.rmdir()
    if catalog.startswith("legacy"):
        subprocess.run([*git, "commit", "-qam", "Remove old source"], cwd=package, check=True)
    generated = previous.read_bytes()
    assert generated == expected
    previous.write_text("Foreign content")
    result = subprocess.run(["node", "pi/generate-views.mjs"], cwd=package, capture_output=True, check=False)
    assert result.returncode and previous.read_text() == "Foreign content"
    previous.write_bytes(generated)
    if catalog == "untracked":
        result = subprocess.run(["node", "pi/generate-views.mjs"], cwd=package, capture_output=True, check=False)
        assert result.returncode and previous.read_bytes() == generated
        return
    generate(package)
    assert (package / GEAR).is_file() and not previous.exists()


def test_finder_metadata_survives_verification_and_refresh(package):
    generate(package)
    skill = package / GEAR
    current = skill.stat()
    metadata = skill.with_name(".DS_Store")
    metadata.write_bytes(b"keep")
    generate(package)
    assert skill.stat().st_ino == current.st_ino
    skill.write_text("stale")
    generate(package)
    assert skill.read_text().startswith("---") and metadata.read_bytes() == b"keep"


def test_worktree_generation_never_renames_across_devices(package, monkeypatch):
    subprocess.run(["git", "init", "-q"], cwd=package, check=True)
    preload = package.parent / "separate-device.mjs"
    preload.write_text("""
import fs from 'node:fs'
import {syncBuiltinESMExports} from 'node:module'
const stat=fs.statSync, rename=fs.renameSync
const device=path=>path.includes('/.git/') || path.endsWith('/.git') ? 2 : 1
fs.statSync=(path,...args)=>{
  const result=stat(path,...args)
  if(result && typeof path==='string') result.dev=device(path)
  return result
}
fs.renameSync=(from,to)=>{
  if(device(from)!==device(to)) throw Error('EXDEV: cross-device rename')
  rename(from,to)
}
syncBuiltinESMExports()
""")
    monkeypatch.setenv("NODE_OPTIONS", "--import=" + preload.as_uri())
    generate(package)
    (package / GEAR).write_text("stale")
    generate(package)
    assert (package / GEAR).read_text().startswith("---")


def test_linux_generation_supports_nonblocking_flock(package, monkeypatch):
    preload = package.parent / "linux.mjs"
    preload.write_text('Object.defineProperty(process, "platform", {value:"linux"})')
    binary = package.parent / "flock"
    binary.write_text("""#!/bin/sh
[ "$1" = "-n" ] || { echo "Unsupported flock option $1" >&2; exit 2; }
if [ ! -e "$2" ]; then touch "$2"; exit 1; fi
shift 2
exec "$@"
""")
    binary.chmod(0o755)
    monkeypatch.setenv("NODE_OPTIONS", "--import=" + preload.as_uri())
    monkeypatch.setenv("PATH", str(package.parent) + os.pathsep + os.environ["PATH"])
    generate(package)
    assert (package / GEAR).is_file()
    extra = package / "pi/generated/unrelated"
    extra.write_text("keep")
    node = shutil.which("node")
    assert node

    def refusal():
        command = [node, "pi/generate-views.mjs"]
        result = subprocess.run(command, cwd=package, capture_output=True, text=True, check=False, timeout=5)
        assert result.returncode and extra.read_text() == "keep"
        return result.stderr

    assert str(extra.parent) in refusal()
    binary.unlink()
    monkeypatch.setenv("PATH", str(package.parent))
    assert "flock" in refusal()
