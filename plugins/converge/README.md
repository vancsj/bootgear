# converge

> **A claim is settled when independent agents fail to break it.**

`converge` checks factual claims. One agent finds them, others try to disprove them, and another decides which ones matter. The result is a report that keeps the evidence for each claim.

Use it to check a review, an investigation or a document, or to settle a factual dispute. It settles facts, not preferences. A choice goes back to the caller.

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install converge@bootgear
```

On Codex, add `cli@bootgear` and `converge@bootgear`. Then run `cli:setup` for `converge`.

## Use

Call `/converge:converge` (Codex: `$converge:converge`) with the artefact or the claims to check.

| Mode | What it checks |
|---|---|
| `finding` | Problems that the finder reports about the artefact |
| `claim` | Statements that the artefact makes |
| `both` | Problems and statements |

The report separates findings, small fixes, follow-ups and disproved claims. A claim below the cutoff becomes a follow-up. It does not disappear. A disputed claim stays marked as disputed.

`spec`, `review` and `engine` call `converge` for you.

## Configure

Set the cutoff, the angles and the number of workers in `.bootgear/config/converge.yaml`. See [configuration](../../docs/configuration.md).

A gap hunter looks for what the lenses missed. On Claude Code, the native gap hunter and cutter use `opus` with high effort by default. On Codex and Pi, choose the strongest host model for the cutter, never smaller than main. Explicit profiles win. Set `native_profiles.gap-hunter` to change the model, or set `steps.gap_hunt: false` to skip the gap hunt.

## Related docs

- [Converge design](../../docs/converge.md): roles, phases, config layers and gate.
- [Decisions](../../docs/decisions.md): how facts and choices differ.
