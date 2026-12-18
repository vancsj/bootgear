# Bootgear design

This is the entry point for contributors. It gives the high-level design and links to the doc that owns each topic.

bootgear is a set of plugins between a coding agent and a project's own skills, tools and conventions. The plugins carry no project knowledge. A project customizes them through [configuration](configuration.md) and its own skills.

## Architecture

![Hosts call Gear, which runs the engine and the plugins that it uses](../assets/architecture.svg)

- **One source for each plugin.** All hosts use the same skills and code. Each host has a thin adapter for its hooks, session identity and output format.
- **Gear runs the commands.** A plugin registers its commands, and [Gear](gear.md) finds and runs them in one shared Python runtime.
- **Skills decide, code enforces.** A skill tells the agent how to work. Code validates state, computes results and refuses illegal moves.
- **Facts and choices take different paths.** `converge` settles facts. `resolve`, `deputy` and `debate` settle choices. See [decisions.md](decisions.md).
- **The user keeps the hard gates.** Production changes, outward sends, irreversible actions, goal approval and permissions always need the user.

## Plugins

| Plugin | Responsibility | Needs |
|---|---|---|
| `cli` | Gear, plugin discovery, setup, the Python runtime and the coordination store | — |
| `engine` | Drive a task through a state machine to a verdict | All other plugins |
| `spec` | Requirements, design, tasks and independent spec review | `cli`, `converge`, `review` |
| `test` | Write, run and triage tests | `cli` |
| `review` | Find defects, apply feedback and run author self-review | `cli`, `converge`, `deputy` |
| `converge` | Settle facts through finding, attack and cutting | `cli`, `memory-ledger`, `advisor`, `deputy` |
| `memory-ledger` | Store settled questions, checks and signatures | `cli` |
| `deputy` | Answer from recorded user decisions, or escalate | `cli`, `memory-ledger` |
| `advisor` | Connect Claude Code and Codex CLI for advice | `cli` |

Claude Code resolves these dependencies from the plugin manifests. Setup reads the same manifests for all hosts. Normal commands and hooks never install dependencies.

`spec`, `test` and `review` work without `engine`. Each one first looks for a project skill that replaces it.

## Where state lives

| State | Owner | Lifetime |
|---|---|---|
| Session ledger | `engine` | One run |
| Claim slates | `converge` | One review |
| Coordination store | `cli` | Seats, messages and assignments of a host session |
| Task folder | `spec`, `review`, `engine` | Artefacts and check records of one task |
| Shared, local and deputy ledgers | `memory-ledger` | Across sessions |

## Glossary

| Term | Meaning |
|---|---|
| Gear | The shared CLI that finds and runs plugin commands. |
| run | One engine task, from `clarify` to `succeeded` or `failed`. |
| settlement | The agreement that `clarify` makes with the user before a run. It is written once. Later changes are recorded as amendments. |
| goal | The part of the settlement that says when a run has succeeded or failed. |
| slate | One set of claims that `converge` tests together. |
| cut | The cutter's rating of a claim's impact. The cutoff uses it to report the claim as a finding or keep it as a follow-up. |
| lens | A review perspective, such as correctness or security. |
| angle | One specific question that a finder asks under a lens. |
| seat | A role in the coordination store. It keeps its work when its participant changes. |

## Docs index

**Use and configure**

- [configuration.md](configuration.md): project and user settings.
- [pi.md](pi.md): setup and workers on Pi.

**Engine**

- [engine.md](engine.md): loop, settlement, delegation and hooks.
- [state-machine.md](state-machine.md): workflows, machine schema, transitions and gates.
- [session-ledger.md](session-ledger.md): the file that records a run.
- [decisions.md](decisions.md): how facts and choices are settled.
- [artefact-review.md](artefact-review.md): the workflow that reviews documents and other outputs.

**Other plugins**

- [converge.md](converge.md): slates, roles, modes, cutoff and gate.
- [memory-ledger.md](memory-ledger.md): entries, confidence, ledgers and retrieval.
- [advisor.md](advisor.md): one-shot and persistent advice.
- `spec`, `test` and `review`: the design is in each plugin README: [spec](../plugins/spec/README.md), [test](../plugins/test/README.md) and [review](../plugins/review/README.md).

**Platform**

- [gear.md](gear.md): registration, discovery, routing and runtime.
- [coordination.md](coordination.md): seats, assignments and liveness.
- [host-adapter-layer.md](host-adapter-layer.md): how engine hooks work on each host.
- [skill-authoring.md](skill-authoring.md): rules for skills in this repository.
