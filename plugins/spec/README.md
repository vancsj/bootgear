# spec

> **Settle what to build before building it.**
> Open questions are listed, never guessed.

An agent with a ticket tends to start typing. Each requirement that it does not write down, and each design choice that it does not notice, is a decision that nobody reviewed. `spec` finds those decisions first.

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install spec@bootgear
```

On Codex, add `cli@bootgear` and `spec@bootgear`. Then run `cli:setup` for `spec`.

## Use

| Skill | Use it to |
|---|---|
| `/spec:spec` (Codex: `$spec:spec`) | Write requirements, design and tasks for a ticket, bug report or idea |
| `/spec:spec-review` (Codex: `$spec:spec-review`) | Review requirements, a design or a ticket independently |

You get these files in the task folder:

| File | Contents |
|---|---|
| `requirements.md` | The goal, boundaries, contracts and acceptance checks |
| `design.md` | The material choices and the rejected options. A small task with one clear path has none. |
| `task.md` | Ordered steps. Each step cites the statement that requires it. |

To stop before the tasks, ask for the design only. Answer the open questions before you build.

## How it works

![A request becomes requirements, design and tasks, with a completeness check before the tasks](../../assets/spec-stages.svg)

**The completeness check** runs before the tasks. Each change must:

1. Name the place that it affects.
2. State the resulting behaviour, not only the edit.
3. Have an order, or say that order does not matter.
4. Leave no choice open, unless the spec marks it as a detail for the implementer.

A failed change goes back to requirements or design. The task stage therefore needs no new decisions. If a step has no basis in the spec, `spec` names the gap and stops.

**Rationale stays in separate notes.** The check reads only the main files, so a fact that is only in the notes cannot hide a gap.

**`spec` writes, and `spec-review` judges.** The review uses separate agents and `converge`. `spec` never settles its own open choices. You settle them, or `engine` does in a run.

**Implementation can send a problem back.** In an `engine` run, the goal, acceptance checks and contracts are locked during implementation. A change to them needs your decision.

`engine` uses `spec` for `design-doc` and `ticket-to-pr` runs, and for `change-review` fixes that expose a gap in the spec. It uses `spec-review` for tickets too.

## Configure

`spec` reads your project principles and standards. It hands off to a project spec skill that fits. See [configuration](../../docs/configuration.md).

## Related docs

- [State machine](../../docs/state-machine.md#built-in-workflows): spec and review rounds in an `engine` run.
- [Engine design](../../docs/engine.md#delegation): how implementation feedback returns to the spec.
