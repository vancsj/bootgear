# decisions

bootgear separates two kinds of open question. Each kind has its own
path. A run never mixes the two.

- A **fact** has one right answer. Code, a test or a command shows it.
- A **choice** has more than one valid answer. The answer depends on
  priorities. Only people decide it.

## Components

| Component | Handles | Ends as |
|---|---|---|
| `converge` | Facts behind a set of claims | `survived`, `disputed`, `unverified` or `killed`, with a separate `cut` field |
| `resolve` (engine) | A choice checked against the request and applicable sources | Decided by those sources, or passed on |
| `deputy` | A choice the user already decided in the same way | `answered` with cited entries, `escalate`, or `not-applicable` for a hard gate |
| `debate` (engine) | A choice that `resolve` and `deputy` cannot settle | A closed question with its answer and preserved dissent |
| User | Hard gates, and every choice that the paths above escalate | The user's answer |

## Flow

```
open question
  |
  +-- fact --> whole literal observation --> direct check
  |        |  inference or unclear
  |        +--> converge --> survived | killed | disputed
  |                           (a disputed fact stays in converge)
  |
  +-- choice in execute
        |
        v
      threshold check: below debate_threshold in threshold mode --> solo in execute
        |                  (a narrow, reversible choice asks deputy:ask first)
        |  at or above debate_threshold
        v
      resolve: do the applicable sources settle the choice?
        |  yes --> decided, recorded as mode resolve
        |  no
        v
      deputy:ask    (never for a hard gate)
        |  assertion settles the choice --> solo decision with its slug
        |  not-applicable --> hard gate: execute uses the threshold path
        |  escalate       --> debate, with deputy_slugs
        v
      debate        (only choices at or above debate_threshold)
        |  factual dispute --> refused with direct observation or converge route
        |  no source can settle it --> inconclusive
        |  choice --> rounds --> closing outcome
```

Review repairs have a separate rule. Each choice or return to an earlier repair gets its own decision.
An exact request or spec line settles it. Without one, a fix that needs a data migration or a new mechanism beyond a check or guard is a follow-up.
Otherwise an obvious fault can settle it. Other visible differences require unanimous debate.
The final report includes the alternatives or open question.

The default `debate_threshold` covers multiple reverts, shared state, multiple people, money, legal matters, security and data loss.
It also covers options that leave requested work undone and rule conflicts identified by `resolve`.
An unknown condition also meets the threshold.

The user owns scope. Leaving part of the request undone cuts scope.
With `no_further_questions: true`, debate decides how to proceed within the approved goal and permissions.
The final report names any part of the request left undone.

A choice below `debate_threshold` in `threshold` mode is decided solo in
`execute`. It does not reach `resolve`. For a narrow, reversible choice,
`execute` first asks `deputy:ask`. An `answered` result is recorded as `solo`
with its cited slugs. Any other result leaves the threshold path unchanged.

Before separate factual investigation, one observation may settle only a whole literal claim without inference.
If the observation can remain accurate while the complete claim is false, independent refutation remains required.
Unclear cases also require independent refutation. The original claim stays intact.
Whether an artifact meets a stated request is factual. Request compliance reaches Converge before choice admission.
Direct evidence names the observed fact, source, and applicable version or run.
Relevant source, input, environment, or state changes require rechecking before reuse.
This selection preserves mandatory reviews, Converge coverage, assertion attacks, cuts, tests, source selections, and memory-ledger checks.

## Hard gates

The deputy never answers a hard gate. The user decides these:

- production changes;
- outward sends;
- irreversible actions;
- goal sign-off;
- permitted mutations.

## Converge: facts only

`converge` checks claims with separate finder, refuter and cutter agents.
Each claim ends with one status:

- `survived`: no refutation holds, or the refuter agreed with the finder's rebuttal.
- `disputed`: the refuter disagreed with the rebuttal, and the finder rebutted again.
- `killed`: the finder declined to rebut a refutation.
- `unverified`: the claim was cut before any attack.

A claim with a remaining decision carries a `choice`. The caller sends that
choice to `deputy:ask`, except for a hard gate, which goes to the user. A factual
dispute never goes to `debate`.

## Resolve: settled sources first

`resolve` classifies the disagreement into one domain of the settlement's
`source_of_truth`. The domains are `scope and outcome`, `current behavior`,
`implementation approach` and `correctness`. The settlement names the source
for each domain.

`resolve` never invents a source. It compares the request with the applicable sources.
It distinguishes a requested change from a rule conflict. Neither conflicting source alone settles the choice.
An unresolved choice goes to `deputy:ask`, then to `debate` unless an assertion settles the choice, including any conflict.
When the settlement is silent or ambiguous, the same path applies. In a stuck
round, `resolve` does not call `deputy:ask`. It reports that no domain settles the
disagreement, and `debate` continues toward `debate_round_cap`.

Resolve handles factual requests before choice escalation.
It returns a direct observation as Decided with its settled domain, source, and applicable version or run.
Inspected file contents and command results use current behavior. They do not establish inferred correctness.

## Deputy: the user's past decisions

The deputy stores decisions and pinned assertions. Facts stay in the
memory ledger.

A hard-gate question returns `not-applicable` before any rule runs. For any other
question, the deputy reads the matching entries and marks each one as agreeing,
conflicting or unrelated. The rules apply in this order:

1. **Assertion.** A pinned assertion that covers the question returns
   `answered` at confidence `1.00`, at any stakes.
2. **Decisions at `well-confirmed`.** The deputy answers only when the agreeing
   answer has the `well-confirmed` band and no conflicting answer has equal or
   higher confidence. The confidence is that answer's `conf` value.
3. **Other decisions.** The deputy returns `escalate`, and lists the agreeing
   and conflicting slugs as the basis for debate.

The deputy cites only slugs from its candidate list. Any other slug makes
the answer invalid, and the deputy escalates. Its own past answers do not
count as votes.

Only the user creates an assertion. The user must confirm it in the
conversation before `deputy.py assert` pins it.

### Reminders

Hooks add two reminders to the main agent's context. A subagent gets none.

- **RECORD** tells the agent to preview a standing decision and wait for confirmation. It appears on a user prompt and when a question tool returns. It does not appear for a prompt that the host generated.
- **ASK** tells the agent to call `deputy:ask` before it asks the user. By default it first appears on the tenth tool completion. It then needs ten more completions and 300 seconds. `deputy.yaml` changes both limits.

The question tools are `AskUserQuestion` (Claude Code), `request_user_input` and `request_user_input_async` (Codex), and `bootgear_question` (Pi). On Claude Code, a failed tool call also counts toward ASK. Codex sends no hook event for hosted tools, so those calls do not count.

Invalid configuration prints a diagnostic and skips ASK. The hooks print nothing when the deputy ledger does not exist. The counter is in `.deputy-reminder-state`, beside the deputy ledger, with one file for each host and session.

## Debate: choices only

`debate` runs for open review repairs and when `resolve` and `deputy` cannot settle a choice that passes
`debate_threshold`.

- **Admission.** Only skills named in `debate_admission` may call `debate`
  directly. A direct call must pass every check the `debate` skill lists:
  the caller is listed, the decision is stated plainly, at least two live
  alternatives conflict, the caller checked its own sources, those sources did
  not decide the issue, and the decision passes the threshold.
  An admitted direct call asks `deputy:ask` before any party runs. An
  assertion answers the call without a debate only if it settles the choice, including any conflict.
- **Parties.** `debate_roster` lists the stable party ids. At most five parties
  run, including `main-agent`. At least two parties run.
- **Round 0** settles topic, scope, principles and cutoff. It closes with
  `scope-settled`.
- **Round 1** gives independent positions. Round 2 and later rounds answer each
  other party's latest position.
- **Stuck round.** A round with no progress goes to `resolve` again. The
  debate then continues toward `debate_round_cap`.

A debate hands back exactly one of:

- `Refused`: a factual dispute or a failed admission check. Nothing is recorded.
  A complete literal fact carries its direct observation, source, and applicable version or run.
  Other checkable factual disputes return the Converge route.
- `inconclusive`: a fact no source can settle. Nothing is recorded.
- A deputy assertion: an admitted direct call that the deputy answered with an
  assertion. No party runs.
- A closed question.

The caller uses an unchanged direct observation without another choice record or duplicate check.
Relevant changes still require rechecking before reuse. A factual refusal opens no debate question.

Each closing outcome maps to one ledger mode:

| Closing outcome | Ledger mode |
|---|---|
| `unanimous_convergence` | `debate` |
| `consented_stop` | `debate-capped` |
| `round_cap` | `debate-capped` |
| `degraded_convergence` | `debate-degraded` |

For `consented_stop` and `round_cap`, the main agent gives the decided answer.
When `resolve` decides a disagreement, its ledger entry uses mode `resolve` and
names the domain that settled it.

## Related docs

- [engine.md](engine.md): the engine loop, settlement, resolve and debate.
- [converge.md](converge.md): slates, cutoff and gate.
- [session-ledger.md](session-ledger.md): decision entries and their modes.
- [memory-ledger.md](memory-ledger.md): the ledger of settled facts and its deputy root.
