# bootgear

> An agent harness framework — the gear between the LLM motor and your skills, tools, configs, and docs.

An LLM is a motor: raw power, no direction. Left alone on a real task, a coding agent asks too many questions, forgets what you agreed, reports unchecked guesses as facts, and stops without a verdict.

bootgear is the transmission. It sits between the model and your project, and turns that power into finished work: one clear agreement at the start, independent checks on the way, and a verdict at the end.

## See it work

![Software-engineering workflow with the user, engine, memory-ledger, converge and deputy](assets/software-engineering-use-case.png)

You supply the intent, answer escalated questions and grant permissions. bootgear connects spec, implementation and review into one workflow. Agreement on a fact, or advice from `deputy`, never grants permission to act. The [SVG version](assets/software-engineering-use-case.svg) is editable.

## Why bootgear

- **Ask once, then run.** `engine` settles the goal with you, then works until the run succeeds or fails.
- **Claims must survive.** Separate agents try to disprove a finding before you see it.
- **Answers accumulate.** A settled answer keeps the check that proves it. The next session runs that check again instead of starting from zero.
- **Your workflow stays yours.** Override a skill, a standard or a whole workflow from your project, without a fork. You can see the current step, and amend or stop the run.
- **General by design.** The plugins hold no project knowledge. Your skills, rules and conventions stay in your repository.

### Compared with [superpowers](https://github.com/obra/superpowers)

Both tools let you set project rules. [Superpowers 7.1.0](https://github.com/obra/superpowers/tree/v7.1.0) supports many more hosts. It has a guide to writing tests first and offers a longer design discussion when you need one.

| | Superpowers 7.1.0 | bootgear |
|---|---|---|
| Hosts | [Includes Cursor, Gemini CLI and GitHub Copilot CLI](https://github.com/obra/superpowers/blob/v7.1.0/README.md#installation) | Claude Code, Codex CLI and Pi |
| Project rules | Put conventions in your instructions. They take precedence over skills. | Set standards and override workflows in [project settings](docs/configuration.md). |
| Design | Discuss questions one at a time, choose an approach and approve the design. | Agree on the goal and permissions. Document major choices and rejected options. |
| Tests | Write a failing test, make it pass, then refactor. | Record a failing test for each implementation task in the ticket-to-PR workflow. |
| Bug reports | The implementer normally fixes Important findings. A reviewer checks the fix. | A separate agent tries to disprove each finding before a fix. |

## Plugins

Install `engine` for the full workflow, or start with one plugin. Setup adds the plugins that your choice needs.

| Plugin | What it does |
|---|---|
| [engine](plugins/engine) | Runs a whole task from one agreement to a verdict |
| [spec](plugins/spec) | Writes and reviews requirements and design |
| [test](plugins/test) | Writes tests, runs them, and triages failures |
| [review](plugins/review) | Reviews a change and applies accepted feedback |
| [converge](plugins/converge) | Settles factual claims through independent attack |
| [memory-ledger](plugins/memory-ledger) | Keeps settled answers with the checks that prove them |
| [deputy](plugins/deputy) | Answers judgement questions from your past decisions, or asks you |
| [advisor](plugins/advisor) | Gets a second opinion from Claude Code or Codex CLI |
| [cli](plugins/cli) | Installs the plugins and runs their commands |

## Install

bootgear runs on **Claude Code**, **Codex CLI** and **Pi**. Install at least one of them first.

Bootgear is designed for strong models. For the main agent, choose a model built for complex, multi-step coding tasks (Sonnet-class or better). Smaller models can misread the workflow.

On macOS, open Bootgear Setup from a terminal:

```sh
launcher="$(mktemp)" && curl -fsSL --max-time 120 https://raw.githubusercontent.com/vancsj/bootgear/main/setup-macos.sh -o "$launcher" && /bin/bash "$launcher"
```

Choose your host and plugins, then choose Install. Setup offers to install [uv](https://docs.astral.sh/uv/) if it is missing, and uses uv to prepare Python. Restart your host sessions after setup.

You can also install from inside a host. Install uv first.

| Host | Commands |
|---|---|
| Claude Code | `/plugin marketplace add vancsj/bootgear`, then `/plugin install engine@bootgear` |
| Codex CLI | `codex plugin marketplace add vancsj/bootgear`, then `codex plugin add cli@bootgear` and `codex plugin add engine@bootgear` |
| Pi | See [Install on Pi](plugins/cli/README.md#install-on-pi) |

Then ask the host to run `cli:setup` for `engine`. On Codex, trust the plugin hooks in `/hooks` when Codex requests it.

On Claude Code and Codex, turn off the host sandbox for bootgear sessions. bootgear has no fallback for an operation that the sandbox denies.

## First run

| Host | Start a task |
|---|---|
| Claude Code | `/engine:start <your task>` |
| Codex CLI | `$engine:start <your task>` |
| Pi | `/skill:bootgear-engine-start <your task>` |

To keep settled answers between sessions, run the `memory-ledger` setup skill once. See its [README](plugins/memory-ledger).

## Learn more

- **Use a plugin:** open its README from the table above.
- **Configure a project:** [docs/configuration.md](docs/configuration.md).
- **Understand the design:** [docs/README.md](docs/README.md).
- **Change bootgear:** [CONTRIBUTING.md](CONTRIBUTING.md).
- **Report a vulnerability:** [SECURITY.md](SECURITY.md).

## License

[Apache License 2.0](LICENSE). Contributions require a DCO sign-off.
