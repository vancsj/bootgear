# engine

> **Ask once, then run to a verdict.**
> One clarification stage, then an unattended loop that ends `succeeded` or `failed`.

A coding agent on a long task asks a question every few steps, forgets what you agreed, and stops without a clear result. `engine` agrees the goal with you first. It then works alone, and reads the agreement from disk at each step.

![The user settles the goal, then the engine loops through recall, act and transition until a verdict](../../assets/engine-loop.svg)

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install engine@bootgear
```

On Codex:

```
codex plugin marketplace add vancsj/bootgear
codex plugin add cli@bootgear
codex plugin add engine@bootgear
```

Then run `cli:setup` for `engine`. It needs [uv](https://docs.astral.sh/uv/), and it prepares Python and the other plugins. On Codex, trust the plugin hooks in `/hooks`.

An advisor role is optional. It needs the other host, Codex CLI or Claude Code, installed and signed in. One-shot advice needs no second session. A persistent advisor listens in its own session.

## Use

Start a run with `/engine:start <your task>` (Codex: `$engine:start`). It is the only `engine` skill that you call.

`engine` investigates, then agrees these points with you:

| Point | What you settle |
|---|---|
| Task type | Try a built-in workflow unchanged, then trim it. Keep its task type. Only if neither fits, define [a flow for this run](../../docs/state-machine.md#operations) without a task type. |
| Workflow | the steps of the run, shown as a diagram |
| Sources of truth | who or what decides scope, current behaviour, approach and correctness |
| Debate threshold | which choices need debate because of risk, unfinished work or conflicting sources |
| Permissions | the exact actions that the agent can take, such as commit, push or open a PR |
| Goal | when the run has succeeded, and when it has failed |

**After you confirm the goal, `engine` works without questions.** It returns to you only for a required confirmation, such as a change to the goal of the spec.

| Task type | Main path |
|---|---|
| `ticket-writing` | inspect → write → review |
| `ticket-to-pr` | inspect → spec → spec review → implement → test → review → deliver |
| `triage` | inspect → diagnose → review |
| `change-review` | inspect → review, with fixes if you permit them |
| `design-doc` | inspect → spec → spec review |
| `artefact-review` | inspect → choose criteria → assess → challenge → verify facts → judge → coverage → report |

A step can go back, for example from review to a fix. See [all branches](../../docs/state-machine.md#built-in-workflows).

## Record a test

For a custom test step with [test records](../../docs/state-machine.md#optional-test-records), run `task test run -- npm test`.
Repeat for each required command in the same directory. Read the saved output.
Keep generated files outside the target or ignore them in Git.

## Configure

- **Replace a workflow:** add `.bootgear/config/state-machine-<task_type>.yaml`.
- **Add rules:** add principles, a review standard or a test standard to `.bootgear/config/`.
- **Use your own skills:** name a project skill for spec, test or review when `engine` asks.

See [configuration](../../docs/configuration.md) for all files.

## Related docs

- [Engine design](../../docs/engine.md): loop, settlement, delegation and hooks.
- [State machine](../../docs/state-machine.md): workflows, transitions and gates.
- [Session ledger](../../docs/session-ledger.md): where a run keeps its decisions and current step.
- [Decisions](../../docs/decisions.md): `converge`, `resolve`, `deputy` and `debate`.
