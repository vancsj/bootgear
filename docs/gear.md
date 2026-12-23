# Gear

Gear is the shared CLI in `plugins/cli/bin/gear`. It finds registered plugins and runs their commands. It has no fixed plugin list.

```text
<gear> --host <host> <plugin> <command> [arguments]
```

`<gear> list` shows the registered commands. `-h` on a command shows its options.

## Plugin layout

```text
plugins/<name>/
  .claude-plugin/plugin.json    Claude manifest and dependency declarations
  .codex-plugin/plugin.json     Codex manifest, with the same version
  skills/                       shared skills, with host sections
  gear.toml                     command registration, if the plugin has commands
  hooks/                        host hook registrations, if the plugin has hooks
  src/ or scripts/              Python code, if the plugin has code
```

Both marketplaces load the same `plugins/<name>` directories. Pi loads one root package, and `pi/generate-views.mjs` generates its skill names. `test` has only skills, so it has no `gear.toml` and is absent from `gear list`.

## Registration

A `gear.toml` file has these tables:

- `[plugin]` with `name`.
- `[commands.<name>]` with `exec`.
- `[pi.events]` and `[pi.matchers]`, which the Pi extension uses to run plugin commands on Pi events.
- `[reminders.<event>]` with `exec`, `severity` (`reminder` or `gate`), `order` and `dedupe`.

**No shipped plugin declares a reminder, and no shipped hook calls `gear event`.** On Claude Code and Codex, each hook file calls its plugin command directly. `<gear> event <event>` runs registered reminders in order. A failed `gate` stops the sequence. A failed `reminder` is reported, and the sequence continues.

## Discovery

- Gear reads `plugins/*/gear.toml` under the repository root, and the plugins that the host has installed and enabled.
- A repository plugin wins over an installed plugin with the same name. Two registrations of one name from the same source are an error.
- The first session hook stores the host plugin list for the session. Other hooks read that list.
- Outside a hook, `<gear> reconcile` refreshes the list. It exits 1 when it has warnings. Pi refreshes the list on reload.

## Host and runtime

- **Host.** Gear uses `--host`, else `BOOTGEAR_HOST`, else the host whose session variable is set. If several are set, it uses the nearest `claude`, `codex` or `pi` parent process, else `claude`.
- **Runtime.** `cli:setup` prepares managed Python and the shared imports. A Python command runs in that runtime.
- **Process.** A command that `gear.toml` registers as `python3 -m <module>` or `python3 <script>` runs in the Gear process. `gear event` handlers, `cli setup`, commands that are not Python, and `python3` commands with another leading option get their own process. The runtime lock stays held until the command ends.
- **Caller paths.** Gear passes the caller's directory in `GEAR_CALLER_CWD`, and returns the exit code of the command unchanged.
- **Sandbox.** On Claude Code and Codex, bootgear needs the host sandbox turned off. It has no fallback for an operation that a sandbox denies.
- **Data.** Runtimes, the Python record and the host plugin lists are in `~/.bootgear`, or in `$XDG_DATA_HOME/bootgear` when that variable is set. `BOOTGEAR_COORDINATION_DIR` moves the [coordination store](coordination.md).
