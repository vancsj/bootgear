# Contributing

Contributions are welcome under the [Apache License 2.0](LICENSE). By submitting a contribution you agree it is licensed under those terms (Apache-2.0 §5).

## Where things are

| Path | Contents |
|---|---|
| `plugins/<name>/` | Source of one plugin for all hosts |
| `pi/` | Generator for the Pi skill names |
| `.claude-plugin/`, `.agents/` | Claude Code and Codex marketplaces |
| `.bootgear/config/` | Principles, standards and workflows that this repository uses |
| `docs/` | Design |
| `assets/` | Diagrams |
| `quality/` | Checks |

Read the [design overview](docs/README.md) first. Read [skill-authoring.md](docs/skill-authoring.md) before you change a skill.

## Make a change

- Change shared behaviour on all hosts in one change.
- Keep the version in `.claude-plugin/plugin.json` and `.codex-plugin/plugin.json` equal.
- Run the [quality gate](quality/README.md) from the repository root. It needs uv and Node 22.

```sh
uv run --project quality --locked python quality/check.py
```

## Update the docs

Each fact has one home. Other files link to it.

| File | Holds |
|---|---|
| Root `README.md` | Pitch, plugin list, install and first run |
| `plugins/<name>/README.md` | How to use the plugin. It also has a short design section if `docs/` has no file for the plugin. |
| `docs/` | Design, mechanics and configuration |
| `SKILL.md` | The procedure that the agent follows |
| Command help (`-h`) | Exact subcommands and options |

Keep timer values, full command lists and file inventories out of the READMEs. Give new diagrams the style of [the use-case diagram](assets/software-engineering-use-case.svg).

## Sign your commits (DCO)

Every commit must carry a Developer Certificate of Origin sign-off:

```
Signed-off-by: Your Name <your.email@example.com>
```

The email must match the commit author. Add the line with `git commit -s`, or turn it on for every commit:

```sh
git config format.signOff true
```

The sign-off certifies the [Developer Certificate of Origin 1.1](https://developercertificate.org/): you wrote the change, or otherwise have the right to submit it under the project's license. Pull requests with non-merge commits that have no sign-off fail the DCO check.

If you contribute on your employer's time or equipment, make sure your employer allows you to submit the work under Apache-2.0.
