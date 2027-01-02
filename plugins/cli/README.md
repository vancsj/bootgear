# cli

> **One command line for every plugin.**

`cli` installs the bootgear plugins, prepares their Python runtime, and provides **Gear**, the command that runs them. The other plugins install it as a dependency or ask you to add it.

## Use

| Skill | Use it to |
|---|---|
| `cli:setup` | Install, repair or configure plugins |
| `cli:gear` | Find the absolute path of Gear |

You can also run setup yourself. Use `claude`, `codex` or `pi` as the host.

```sh
<gear> --host claude cli setup --operation install --plugin engine
<gear> --host claude cli setup --operation repair
<gear> --host claude list
```

- **Install** adds the plugins that you choose and their dependencies.
- **Repair** refreshes the installed plugins and the runtime.
- **Configure** adds missing user settings.

Setup needs `git` and [uv](https://docs.astral.sh/uv/). uv installs the managed Python 3.12. Restart your host sessions after setup. Run `<gear> list` for all commands, and add `-h` for help.

## Install on Pi

Use Pi 1.10.0 or 1.12.0 with Node 22, uv and a saved model profile. Run these commands from the checkout root.

```sh
plugins/cli/bin/gear --host pi cli setup --operation install --plugin engine
pi
```

Repeat `--plugin` for each plugin. Install adds dependencies. Run `/reload` after setup.

To use the published source, run `pi install git:github.com/vancsj/bootgear`. `pi list` shows where Pi put the copy. Run the same setup command from that copy to prepare Python. Pi refreshes missing or stale skill files at startup.

A new Python dependency can require explicit setup. Use the command in the startup notice and run `/reload`.
Repair keeps your Pi settings. Use `pi config` to enable a new skill that a filter excludes.
For a trusted project package, run the installed copy's Gear from the project directory.

```sh
<gear> --host pi cli setup --operation repair --pi-project
```

If another session holds the runtime lock, finish its work and close the session before retrying Repair.

## Related docs

- [Gear](../../docs/gear.md): how plugins register and how commands run.
- [Coordination](../../docs/coordination.md): the store that agents use to share work.
- [Bootgear on Pi](../../docs/pi.md): skills and workers on Pi.
