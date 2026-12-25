"""Link a fresh review to a recorded decision without changing source evidence."""
from __future__ import annotations

import argparse
import shlex
from typing import Any

from bootgear_cli import clikit, coordination

from . import ledger
from .model import Slate


def source(args: argparse.Namespace, store: coordination.Store | None, lenses: list[str]) -> dict[str, str] | None:
    if args.corrects is None and args.correction_reason is None:
        return None
    if store is None:
        raise ledger.LedgerError(["correction requires main in a coordination store; omit the standalone slate ID"])
    store.require_main()
    if not args.corrects or not args.correction_reason or not args.correction_reason.strip():
        raise ledger.LedgerError(["use --corrects <source-slate> with a nonempty --correction-reason"])
    record = store.state["slates"].get(args.corrects)
    if record is None:
        raise ledger.LedgerError(["--corrects must name a prior slate in this coordination store"])
    previous = ledger.read(ledger.slate_path(store.path / "slates", args.corrects), args.corrects,
                           workflow=record["workflow"])
    problems = []
    if previous.mode != args.mode:
        problems.append(f"correction mode must match source mode {previous.mode}")
    if previous.lenses != lenses:
        problems.append("correction lenses must match source lenses: " + ", ".join(previous.lenses))
    if problems:
        raise ledger.LedgerError(problems)
    return {"slate": args.corrects, "reason": args.correction_reason.strip()}


def recovery(slate: Slate) -> dict[str, Any]:
    argv = ["init", "--corrects", slate.slate_id, "--correction-reason", "<recorded mistake>",
            "--mode", slate.mode, "--refuters", str(slate.init_refuters)]
    if not slate.gap_hunt:
        argv.append("--no-gap-hunt")
    lenses = [lens for lens in slate.lenses if lens != "claims"]
    if lenses:
        argv += ["--lenses", ",".join(lenses)]
    argv += ["--angles", "<normal-review-angles-file>", "--config", "<normal-review-config-file>"]
    return {"before": "finish or abort the active source slate",
            "command": clikit.gear_command("converge", "converge") + " " + shlex.join(argv),
            "inputs": {"mode": slate.mode, "lenses": slate.lenses, "refuters": slate.init_refuters,
                       "angles": slate.angles, "config": slate.config}}
