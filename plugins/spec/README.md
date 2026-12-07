# spec

> **Settle what to build before building it.**
> Open questions are listed, never guessed.

An agent handed a ticket tends to start typing. The requirements it never wrote down, the
design choice it made without noticing there was one, the step it improvised halfway through
the implementation: each is a decision nobody reviewed. `spec` separates finding out what is
needed from deciding how to build it, and makes the final checklist something that needs no
further decision.

It runs five stages, and skips the design stage when a small task has one obvious path:

```mermaid
flowchart LR
    R["1 · investigate<br/>requirements.md"] -->|"real trade-off"| D["2 · design<br/>design.md"]
    R -->|"one obvious path"| S
    D --> S["3 · completeness check"]
    S -->|"a change fails a criterion"| R
    S -->|"a change fails a criterion"| D
    S -->|"passes"| T["4 · derive tasks<br/>task.md"]
    T -->|"a step cannot be derived"| X["refuse: name the gap,<br/>return no task.md"]
    T --> A["5 · author check<br/>and return"]
```

| Stage | Returns |
|---|---|
| investigate and write requirements | `investigation.md` and `requirements.md`: what the task must do, constraints, boundaries, acceptance checks; plus a list of open questions. The headings `Goal`, `Acceptance checks` and `Contracts` hold the invariants |
| write design | `design.md`: material choices, what changes, in what order, with rejected options and their cost |
| check completeness | a pass, or the failed criterion and change; a failure revises requirements or design before tasks |
| derive tasks | `task.md`: an ordered checklist, each step traceable to one statement in the primary documents |
| author check and return | the self-review result, then one outcome: `package`, `package-design`, `blocked`, `delegated` or `ready` |

The optional input `stop_after: design` stops after design. The outcome is `package-design`,
with no `task.md`. Each stage returns its artifact; the caller fixes the task folder.

## The completeness check

The check reads the primary documents (`requirements.md` and `design.md` when present)
against four criteria, each checked by reading:

1. Every change names the affected boundary or location clearly enough to implement.
2. Every change states the resulting behaviour, not only the edit.
3. The changes have a stated order, or are declared order-independent.
4. No change is left open, such as "TBD", "depends on", or "either X or Y". A local detail may stay open when the spec names it "impl decides".

A failure names the criterion and the change. The author revises requirements or design
before tasks. Because only a passing doc reaches task derivation, that stage never makes a
judgement call: it derives the checklist, or refuses and names the missing statement.

## Skeleton and notes

`requirements.md` and `design.md` are terse skeletons: bullets over prose, only the facts the
check reads. Considered alternatives and their costs stay in `design.md`; rationale and cited
`memory-ledger` entries go in paired notes files. The check never reads a notes file, so a fact
that lives only there cannot make an incomplete skeleton pass.

## Overrides

Before its own stages, `spec` looks for a more specific skill to hand off to:

- **Inside an `engine` run**, it reads `spec_override` from the run's settlement: a skill
  name for the whole task, or a map keyed by stage (`requirements`, `design`, `review`,
  `task`).
- **Standalone**, it uses the current project's own spec skill when one matches the task.

An override must return the same artifacts each stage defines. See
[docs/README.md](../../docs/README.md) and [docs/engine.md](../../docs/engine.md).

## Commands

| | |
|---|---|
| `/spec:spec` (Codex: `$spec:spec`) | run the stages for a ticket, bug report or request |
| `/spec:spec-review` (Codex: `$spec:spec-review`) | review requirements, design or a ticket independently, before implementation or ticket delivery |

## Implementation feedback commands

The `spec-feedback` command validates feedback from the code stages and keeps the blocking
observations of an `impl` run:

| Command | Use |
|---|---|
| `settings` | show the task layout, input schemas and available helpers |
| `intake` | validate raw observations and a destination (`spec` or `spec-review`); `--store-limit-reached` also fails below 5 observations filed by the run |
| `gate` | verify independent checks cover every observation and the review slate passes the Converge gate |
| `file` | file one open blocking observation for the current run; the sixth is refused |
| `close` | close one observation as `reviewed`, `deferred` or `rejected` after independent checks and the Converge gate pass |
| `invariants lock` | store a digest of the `Goal`, `Acceptance checks` and `Contracts` text of `requirements.md` |
| `invariants check` | pass when that text matches the lock |
| `impl-gate` | pass when no observation is open and the invariants match the lock |

Call it as `<gear> --host <host> spec spec-feedback <command>`. Every command prints its result and next step last.
A refused call leaves the state files unchanged.

## Setup

```
/plugin marketplace add vancsj/bootgear
/plugin install spec@bootgear
```

Claude installs `converge`, `review` and `cli` with `spec`.

On Codex, install `cli@bootgear` and `spec@bootgear`.
Call `cli:setup` with target `spec` to prepare its declared dependencies and shared runtime.

## Standalone, or as bootgear gear

`spec` works on its own, with `converge`, `review` and `cli` as dependencies; a standalone caller answers the open questions itself. Installed
with `engine`, it drafts the spec in `design-doc` and `ticket-to-pr` runs. Those artifacts
pass through the independent `spec-review` gate before implementation or final design delivery, and `ticket-writing` ticket bodies pass through it too;
only unresolved material choices go to `engine`'s `spec-debate` node, which settles them through
`resolve` and, if needed, `debate`. `spec` never calls either itself.
