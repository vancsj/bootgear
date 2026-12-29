# review

> **A finding is a claim until someone else fails to kill it.**
> Look through each selected lens, then let converge decide what survives.

An agent that checks its own findings repeats its own mistakes. `review` gives the work to separate agents: some find problems, and others try to disprove them. You see what survived, and what did not.

## Install

```
/plugin marketplace add vancsj/bootgear
/plugin install review@bootgear
```

On Codex, add `cli@bootgear` and `review@bootgear`. Then run `cli:setup` for `review`.

## Use

| Skill | Use it to |
|---|---|
| `/review:review` (Codex: `$review:review`) | Review a diff, branch or PR, or apply its accepted comments |
| `/review:self-review` (Codex: `$review:self-review`) | Check your own work before an independent review |

- **Full** is the default depth. It checks correctness, security, architecture, tests, contract and consistency.
- **Quick** checks only correctness, contract, tests and consistency.
- To apply feedback, say "apply the accepted comments on this PR". This skips the review.
- In standalone use, `review` changes nothing until you accept a comment. A question, silence or an overall PR approval is not acceptance.

## How it works

![Agents find, widen, attack and cut claims, then report findings and follow-ups](../../assets/review-flow.svg)

**Lenses** decide where to look:

| Lens | Finds | Quick |
|---|---|---|
| `correctness` | Code that does not do what the change claims | Yes |
| `tests` | Changed behaviour that no test protects, and tests that cannot fail | Yes |
| `security` | Access or effects that an untrusted input should not get | |
| `architecture` | A design choice that makes a later change harder | |
| `simplicity` | Code you can remove. Optional in full reviews. Ask for `simplicity`. | |
| `contract` | A caller or consumer that the change breaks | |
| `consistency` | A difference from similar code in the repository | |

**Angles** are the specific questions under each lens. Each angle has a sign in the diff that makes the question relevant. The finder records every angle as checked or not applicable, so you can see the coverage.

**The gap hunt** looks for what all the lenses missed. It also compares the ticket and the diff in both directions.

**`converge` decides.** It records every claim before the cutoff applies, so a minor claim becomes a follow-up and does not disappear. See [its README](../converge).

**A surviving finding is real, but not accepted.** In an `engine` run, the run's permissions can allow small fixes that `converge` approved. A later pass reviews each fix.

## Configure

- **Project rules:** add `.bootgear/config/review-standard.md`. A claim that breaks a rule at or above the cutoff is always reported.
- **Angles and cutoff:** set them in `.bootgear/config/converge.yaml`.
- **Your own review skill:** `review` hands off to a project review skill that fits.

See [configuration](../../docs/configuration.md).

## Related docs

- [Converge design](../../docs/converge.md): attack, cut and cutoff.
- [State machine](../../docs/state-machine.md#built-in-workflows): review in an `engine` run.
