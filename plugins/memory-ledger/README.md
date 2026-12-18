# memory-ledger

> **The model is the CPU. This is its cache.**
> Retrieve to work, verify to vote.

An answer that takes a session twenty minutes to find takes the next session twenty minutes too. `memory-ledger` keeps the answer with the check that proves it. The next session runs the check, and starts from there.

![A session resolves a question, runs the checks, signs the result and uses the answer](../../assets/memory-ledger-loop.svg)

**Confidence is counted.** It grows when other sessions run the same check and get the same result. Two answers can disagree: both stay, each with its own votes.

## Why questions, not pages

`memory-ledger` builds on [Karpathy's LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f), where a model compiles sources into linked pages. It keeps that idea and changes the unit from a topic to a question.

| | Wiki | memory-ledger |
|---|---|---|
| Unit | A topic | A question |
| Basis | Synthesis across sources | The check that settles it |
| Two views differ | One page, reconciled by an editor | Two answers, each with its own votes |
| Trust | The last editor | The number of independent sessions that ran the check |

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install memory-ledger@bootgear
```

On Codex:

```
codex plugin marketplace add vancsj/bootgear
codex plugin add cli@bootgear
codex plugin add memory-ledger@bootgear
```

On Codex, trust the plugin hooks in `/hooks` when Codex requests it.

Run `cli:setup` for `memory-ledger`. Then run `/memory-ledger:setup` (Codex: `$memory-ledger:setup`) to create the ledgers. It asks before it changes your settings or host instructions, or adds a remote.

The plugin needs only `cli`. You can use it without the rest of bootgear.

## Use

Your agent uses the ledger as it works, and hooks remind it to look up and record facts. You can also call `/memory-ledger:ledger` (Codex: `$memory-ledger:ledger`) to find, record or check an answer.

| Ledger | Put here | Remote |
|---|---|---|
| Shared | Facts that help the team and stay true | Optional |
| Local | Facts about this machine, or facts that change | None |
| Deputy | Your standing decisions. See [deputy](../deputy). | None |

> **`save` commits and pushes.** When a ledger has a remote, `save` pushes to it. Use `--no-push` to only commit. Git history keeps every entry, so never record a secret or a private fact in the shared ledger.

For the commands, run `<gear> --host <host> memory-ledger ledger -h`. The `cli:gear` skill gives the Gear path.

## Configure

Ledgers are in `~/.memory-ledger/` by default. To move the shared and local ledgers, edit `~/.memory-ledger/config.yaml`. A project config file or an environment variable wins over this file. See [Configuration](../../docs/configuration.md#ledger-paths) for the order.

```yaml
memory:
  root: <the shared ledger's path>
  local_root: <the local ledger's path>
```

To move the deputy ledger, set `LEDGER_DEPUTY_ROOT`.

## Related docs

- [memory-ledger design](../../docs/memory-ledger.md): entry format, confidence, choice of ledger and retrieval.
- [Configuration](../../docs/configuration.md#ledger-paths): all config locations.
