---
name: gear
description: Find the Gear executable or check native worker capacity. Use for command paths or Codex worker admission.
---

## Inputs and outcomes

Take the current host. Return the absolute Gear path and one example for that host, or a setup error.
For Codex admission, take the caller's dispatch budget and original spawn or resume.
Return the host result, an uncertain launch, or the failure diagnostic when the budget ends.

## Procedure

1. Find this skill's absolute installation path.
2. Use the plugin root from Host mechanics. On Claude Code and Codex, go up two directories.
3. Append `/bin/gear` to the plugin root.
4. Return the expanded path and the example.

## Rules

Use the installed plugin. Run commands as `<gear> --host <host> <plugin> <command> [arguments]`.

## Fallbacks

If the CLI plugin is missing, install it and call this skill again.
If the installation has no Gear executable, return the setup error.

## Host mechanics

Use the resolved path for `<gear>`. Give only the example for the current host.

| Host | Example | Install |
|---|---|---|
| Claude Code | `<gear> --host claude list` | `/plugin install cli@bootgear` |
| Codex CLI | `<gear> --host codex list` | `codex plugin add cli@bootgear` |

### Codex

For admission, main sets a dispatch deadline and keeps the original role, inputs, invitation, profile and saved ID.
Use `<gear> --host codex cli coordination` for the commands below.
Without a store, dispatch normally. There are no Gear waiters to release.

1. Check capacity before each spawn or resume.
   Publish a verified worker ceiling with `capacity --limit N`. Exclude main and subtract known places outside Gear.
   Update it on change. Clear stale evidence with `capacity --limit unknown`.
   Never infer the ceiling from agent lists, free places, defaults or settings.
2. On confirmed saturation, immediately run `capacity --yield`, even without a pending launch or review.
   If the host queues silently and no free place is verified, request a yield before dispatch.
   On stock Codex with unknown headroom, try the admission. A capacity refusal starts the same recovery.
3. Within the dispatch budget, check for a vacancy and repeat `capacity --yield` at short intervals.
   Keep checking when all owners work. A worker can enter an idle poll before its turn ends.
   Try each idle owner once per attempt. Recheck if new work won the race. Preserve busy and uncertain owners.
4. Retry the original admission after a confirmed turn end.
   If the host requires closure, close only completed agents without active descendants. Retain their IDs.
   Report `launched` only for a successful spawn with an invitation.
   Preserve unrelated errors and timeouts. Never repeat an uncertain launch.

### Pi

Go up five directories from this skill directory. Append `/plugins/cli` for the plugin root.
Return `<gear> --host pi list` as the example.
