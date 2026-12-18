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

Use Pi 1.10.0 with Node 22, uv and a saved model profile. From a local checkout, run these commands at the repository root:

```sh
plugins/cli/bin/gear --host pi cli setup --operation install --plugin engine
pi
```

Repeat `--plugin` for each plugin. Setup adds dependencies. Run `/reload` after setup or an update.

To use the published source, run `pi install git:github.com/vancsj/bootgear`. `pi list` shows where Pi put the copy. Run the same setup command from that copy to prepare Python. If Pi skips the npm prepare step, run setup there with `--operation repair`.

## Related docs

- [Gear](../../docs/gear.md): how plugins register and how commands run.
- [Coordination](../../docs/coordination.md): the store that agents use to share work.
- [Bootgear on Pi](../../docs/pi.md): skills and workers on Pi.
