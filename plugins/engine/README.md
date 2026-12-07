# engine

> **Ask once, then run to a verdict.**
> One clarification stage, then an unattended loop that ends `succeeded` or `failed`.

A coding agent left alone on a real task drifts in predictable ways. It asks a question every
few steps, so it is never really unattended. It forgets what was agreed once the context
compacts. It settles a hard-to-reverse choice on its own, or re-argues an easy one forever.
And it stops when it stalls, without saying whether the task was done, impossible, or just
stuck.

`engine` splits a task into two parts. **`clarify`** is the only stage that asks you work
questions: it investigates the request, and agrees with you on the task type, the workflow, who
is authoritative on what, which decisions need a debate, what the agent may change without
asking, and a `goal` with explicit *succeeded when* and *failed when* conditions. That
agreement, the **settlement**, is written to a ledger on disk when the run starts. **`execute`** then runs
unattended against it, re-reading the ledger from disk every iteration, until the goal resolves.

```mermaid
flowchart TD
    S["/engine:start"] --> C["clarify<br/>investigate, settle, draft goal"]
    C -->|"you confirm goal"| I["settlement written<br/>to the session ledger"]
    I --> R["recall<br/>re-read settlement and state from disk"]
    R --> A["act on the current node<br/>spec · test · review · implement"]
    A -->|"a contested decision"| RS["resolve<br/>apply the settled source of truth"]
    RS -->|"no source decides"| D["debate<br/>multi-party, to convergence or cap"]
    RS --> T
    D --> T
    A --> T["transition<br/>only along a legal edge"]
    T --> G{"goal met?<br/>goal undoable?"}
    G -->|"neither"| R
    G -->|"succeeded / failed"| X["close the ledger<br/>final report"]
```

---

## What clarify settles

| Item | What it fixes |
|---|---|
| Request assessment | observed scope, a `small`/`medium`/`large` estimate and the files or commands behind it |
| Task type | exactly one of `ticket-writing`, `ticket-to-pr`, `triage`, `change-review`, `design-doc`, `artefact-review` |
| State machine | the workflow graph for this run, validated and shown to you as a diagram |
| Approach and principles | the concrete steps, and the run-wide constraints (merged with project and user principles; `clarify` also reads the project's review and test standards) |
| Source of truth, per domain | who decides scope and outcome, current behaviour, implementation approach, correctness |
| Debate threshold | which decisions are too hard to reverse or too broad to make alone; reversibility and blast radius by default |
| Autonomy | an explicit list of permitted mutations (commit, push, open a PR, post review comments, ...) — "go ahead autonomously" is not a list |
| Domain-skill overrides | a project skill to use in place of `spec`, `spec-review`, `test` or `review`, whole or per sub-task |
| Task folder | the folder for the run's artefacts, for `ticket-to-pr`, `change-review` and `artefact-review` runs |
| `goal` | what the task is, and the concrete *succeeded when* and *failed when* conditions |

After you confirm `goal`, Engine tells the agent to handle routine work questions on its own.
Only a required confirmation checkpoint can still ask you.
The question hook denies the first call and reminds the agent that `no_further_questions` is true.
If the agent still needs to ask, one retry call can pass inside the retry window, even with a revised question.
An allowed call uses the retry. A call after the window ends starts a new window with a reminder.

---

## The run is a state machine

Each task type has a built-in machine: a YAML graph of named nodes and legal edges. Every node
carries a reminder saying what to do there and which skill does it. The ticket-to-PR machine:

```mermaid
stateDiagram-v2
    state "spec-debate" as spec_debate
    state "spec-cap" as spec_cap
    state "test-code" as test_code
    state "e2e-test" as e2e_test
    state "review-debate" as review_debate
    [*] --> clarify
    clarify --> inspect
    inspect --> spec
    spec --> spec_review
    spec --> impl
    spec_review --> spec
    spec_review --> spec_debate
    spec_review --> spec_cap
    spec_review --> impl
    spec_debate --> spec
    spec_cap --> spec
    spec_cap --> impl
    impl --> test_code
    impl --> spec_review
    test_code --> e2e_test
    test_code --> review
    test_code --> fix
    e2e_test --> review
    e2e_test --> fix
    fix --> test_code
    fix --> spec_review
    review --> review_debate
    review --> fix
    review --> delivery
    review_debate --> fix
    review_debate --> delivery
    delivery --> succeeded
    succeeded --> [*]
```

Every non-terminal node can also move to `failed`.

`task state transition` is a gate, not a log: it refuses a move that is not a legal edge,
a node entered more than its `max_visits`, or leaving a node whose `leave` condition was not
asserted. `--force --reason` bypasses these workflow controls only, and the ledger records the
bypass. A node can also carry a check — a command the engine runs itself, such as
`converge gate` on a review node's forward exit, which passes once the review is complete,
disputed findings included. The engine runs a check only when the run takes the exit it names,
and a refused exit can route to a named fallback node. You approve every check command at `clarify`.

| Task type | Built-in path |
|---|---|
| `ticket-writing` | inspect → ticket → ticket-review → (ticket-debate) → succeeded |
| `ticket-to-pr` | inspect → spec → spec-review → (spec-cap) → impl → test-code → (e2e-test, fix) → review → delivery → succeeded |
| `triage` | inspect → triage → triage-review → (triage-debate) → succeeded (a refused gate goes back to triage) |
| `change-review` | inspect → review → (review-debate, fix) → succeeded |
| `design-doc` | inspect → spec → spec-review → (spec-debate) → succeeded |
| `artefact-review` | inspect → criteria → assess → challenge → verify-facts → judge → coverage → report → succeeded |

In `ticket-to-pr`, each excursion from `impl` or `fix` through `spec` and `spec-review` has at most 2 rounds.
A loop-back exit past the limit lands in `spec-cap`, which settles the open choices and leaves for `impl`.
During `impl`, main files each blocking spec problem in a store and revises the spec before the run goes on.

A project can replace a built-in machine wholesale with
`.bootgear/config/state-machine-<task_type>.yaml`, and `clarify` can adjust it for one run —
for example, dropping `fix` from a review of a PR you did not author. Once written, the machine
changes only through `task state amend`, which appends a new version.

---

## Disagreements: resolve, then debate

Most decisions are made alone and recorded with their basis. A decision at or above the debate
threshold goes to **`resolve`**, which classifies its domain and applies the source of truth
settled for that domain — the ticket for scope, the code and its tests for current behaviour.

Only when no settled source decides does **`debate`** run. It argues choices, never facts: a
dispute that reading code or running a check can settle goes back to `converge`. The default
roster is three parties — the main agent, an independent reviewer and an adversarial reviewer.
A reviewer runs as a native subagent or through the advisor, the other vendor's host: Codex
on Claude Code, a Claude Code listener on Codex. `clarify` asks which roles the advisor takes
(debate reviewer, or refuter and gap hunter on converge seat `r2`) and records them with the
converge seats. For advice, the user chooses direct one-shot calls or deferred startup.
A deferred advisor starts for its first assignment through the approved launcher.
Round 0 settles scope; later rounds answer each other; the debate closes
by unanimous convergence, a consented stop, the round cap (10 by default), or degraded
convergence when parties are unavailable.

---

## The session ledger

All run state lives in one Markdown file per run, `~/.bootgear/session/<run-id>.md` by default,
keyed by the host session id and outside every repository. It holds the settlement, an
append-only decision trail, open todos, progress reports, and the state-machine position.
Only the registered `engine task` command writes it; skills read it through Gear, never from
memory. A settled item changes only through an explicit `AMENDMENT` decision.

Four hooks keep a long run on track, each reading the active ledger by session id:

| Hook | Reminds the agent to |
|---|---|
| session start | on startup, clear and compaction (Codex: startup, resume, clear, fork and compaction), while a run is open: the run's `goal`, merged principles and the project's standard files with their rule IDs; run `recall` after a compaction. Codex always adds the session id |
| stop | run `recall` before ending a turn while a run is open |
| state nudge | transition when the current node has had no transition for 5 minutes |
| question boundary | deny a user-input tool call once `no_further_questions` is set; one retry passes |

A compaction hook only observes. A custom `--dir` is registered at session init. Hooks use that ledger path until session close. Codex exposes `request_user_input` in Plan mode, or in Default mode when `default_mode_request_user_input` is enabled.
Detail:
[engine](../../docs/engine.md), [state machine](../../docs/state-machine.md),
[session ledger](../../docs/session-ledger.md).

---

## Commands

| | |
|---|---|
| `/engine:start` (Codex: `$engine:start`) | start a new run; hands your request to `clarify` |
| `engine:clarify` | settle the run with you and write the settlement |
| `engine:execute` | the unattended loop, after `goal` is confirmed |
| `engine:recall` | re-read settlement, amendments, todos and current node from disk |
| `engine:resolve` | settle a disagreement from the settled source of truth, or escalate |
| `engine:debate` | multi-party debate for a choice `resolve` cannot settle |

`start` is the only one you invoke. The other five are internal: the loop calls them itself,
so they are listed by skill name rather than as a command to type.

Call `cli:gear` and use its returned absolute path to run `engine task` commands:

```
<gear> --host <host> engine task session init|validate|read|recall|record-decision|next-question-id|update-todo|record-pitch|write-ticket|close
<gear> --host <host> engine task session write-ticket --dir <session-dir> --body-file <file>
               writes the run's ticket body; the only writer of ticket_path
<gear> --host <host> engine task state transition|current|amend|show|validate|diagram|rounds
<gear> --host <host> engine task state rounds --dir <session-dir> --node <node> --limit <n> [--entry-node <node>] [--at-limit]
               counts entries into a node since an entry node; exit 0 below the limit,
               1 at it, 2 for bad input; `--at-limit` swaps exits 0 and 1
<gear> --host <host> engine task config resolve
<gear> --host <host> engine task artefact settings|prepare|record|gate|report
```

---

## Setup

Prerequisites: `git`, Python 3.12, and [`uv`](https://docs.astral.sh/uv/). Advisor
roles need the other vendor's host: on Claude Code, the Codex CLI installed and signed in; on
Codex, the `advisor` plugin and a Claude Code session listening through it.

Claude Code:

```
/plugin marketplace add vancsj/bootgear
/plugin install engine@bootgear
```

This installs `engine`'s declared dependencies with it: `cli`, `converge`, `spec`, `test`,
`review`, `advisor`, `memory-ledger` and `deputy`.

Codex CLI:

```
codex plugin marketplace add vancsj/bootgear
codex plugin add cli@bootgear
codex plugin add engine@bootgear
```

Call `cli:setup` with target `engine` to prepare the shared runtime and required peers.
Setup reads the installed dependency declarations and verifies enabled installed roots.
Engine, spec, test, review and Converge each have their own shared plugin source.

Project customisation lives in `.bootgear/config/`: `principles.md`, the
standards `review-standard.md` and `test-standard.md` (named in every role
brief with the principles), a
`state-machine-<task_type>.yaml` override, and layered YAML config such as
`debate-parties.yaml` and `converge-seats.yaml`. See the [design overview](../../docs/README.md).

---

## Standalone, or as bootgear gear

`engine` is the one bootgear plugin that is built from the others: it delegates specs to
`spec`, tests to `test`, reviews to `review`, fact disputes to `converge`, a second opinion to
`advisor`, and durable facts to `memory-ledger`. Each of those works on its own; `engine` is
the loop that drives them to a verdict.
