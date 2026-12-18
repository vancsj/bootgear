# test

> **A test result is something you ran, not something you read.**
> Every failure gets its own verdict and its own evidence.

An agent can read a diff, decide that the tests would pass, and report a result that nobody saw. `test` ties each result to the exact command and its output.

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install test@bootgear
```

On Codex, add `cli@bootgear` and `test@bootgear`. Then run `cli:setup` for `test`.

## Use

Call `/test:test` (Codex: `$test:test`) with a change, a requirement or a failed run.

| Job | What you get |
|---|---|
| Write cases | Tests in your project's framework, and what they cover |
| Run tests | The exact command and its output, or a statement that it did not run |
| Triage failures | One verdict for each failure: regression, flaky or environment problem, or incorrect test |

`test` does only the jobs that you ask for. A small change gets a few cases. A risky change also gets integration or end-to-end tests.

## How it works

![A project skill or the default writes cases, runs tests and triages failures](../../assets/test-jobs.svg)

The three jobs stay separate, so one guess cannot explain several failures. A project skill can replace any job. It must report in the same format.

A regression blocks the task, unless it breaks a project rule below the cutoff. `test` never decides that the wider task is complete.

`engine` uses `test` in `ticket-to-pr` runs, and in `triage` runs to reproduce a problem.

## Configure

Add your rules to `.bootgear/config/test-standard.md`. `test` cites the rule for each case. See [configuration](../../docs/configuration.md).

## Related docs

- [State machine](../../docs/state-machine.md#built-in-workflows): tests in an `engine` run.
- [Engine design](../../docs/engine.md#delegation): how a run selects a test skill.
