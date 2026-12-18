# deputy

> **Your proxy for judgement questions.**
> It answers from your own recorded decisions, or it escalates to you.

`deputy` answers a judgement question the way you would, and cites each decision that it uses. When your decisions do not settle the question, the agent asks you.

Its rules send a production change, an outward send, an irreversible action, a goal or a permission back to you. It does not approve them.

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install deputy@bootgear
```

On Codex, add `cli@bootgear`, `memory-ledger@bootgear` and `deputy@bootgear`. Then run `cli:setup` for `deputy`, and trust the hooks in `/hooks`. Until you trust them, no reminder appears.

Run the `memory-ledger` setup skill to create the deputy ledger.

## Use

| Skill | Use it to |
|---|---|
| `deputy:ask` | Answer a question from your recorded decisions, or escalate it |
| `deputy:record` | Save a decision for future cases |

Your agent calls these skills, and you can call them too. Before it saves a decision, the agent shows you the exact question and answer, and waits for your confirmation. A one-off decision stays with its task.

Reminders tell the agent to ask `deputy` before it asks you. `engine` and `review` also call `deputy:ask` when they reach a judgement question.

## Configure

To change how often the reminder to ask appears, set `ask_reminder.tool_calls` and `ask_reminder.cooldown_seconds` in `.bootgear/config/deputy.yaml` or in `deputy.yaml` in your host profile. The defaults are in [Reminders](../../docs/decisions.md#reminders).

Your decisions are in `~/.memory-ledger/deputy`. To move them, set `LEDGER_DEPUTY_ROOT`. This ledger must not have a Git remote.

## Related docs

- [Decisions](../../docs/decisions.md): when `deputy` answers, when it escalates, and how reminders work.
- [memory-ledger](../memory-ledger): the store that holds your decisions.
