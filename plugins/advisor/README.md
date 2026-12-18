# advisor

> **A second opinion from a different model.**

`advisor` connects Claude Code and Codex CLI, so that one can review, rewrite or investigate for the other. Pi can ask either of them. Your agent checks the advice against its sources before it acts.

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install advisor@bootgear
```

On Codex, add `cli@bootgear` and `advisor@bootgear`. Then run `cli:setup` for `advisor`, and trust the plugin hooks in `/hooks`. The host that gives advice must be installed and signed in.

## Use

Ask for advice in plain words, such as "ask Codex to review this plan". You can also call `/advisor:advisor` (Codex: `$advisor:advisor`).

| | One-shot | Persistent |
|---|---|---|
| **Use it when** | All the facts fit in one prompt | The advisor must read sources, write records or answer several requests |
| **How it works** | Runs the other CLI once, read-only | The advisor listens in its own session until the work ends |
| **You need** | The other CLI | An advisor session that joins with an invitation |

An advisor sends its questions to your agent, not to you. Its answer grants no permission to act.

To choose the model and effort for one-shot advice, set `BOOTGEAR_ADVISOR_CODEX_MODEL`, `BOOTGEAR_ADVISOR_CODEX_EFFORT`, `BOOTGEAR_ADVISOR_CLAUDE_MODEL` or `BOOTGEAR_ADVISOR_CLAUDE_EFFORT`.

## Related docs

- [Advisor design](../../docs/advisor.md).
- [Coordination](../../docs/coordination.md): seats, messages and assignments for persistent advice.
