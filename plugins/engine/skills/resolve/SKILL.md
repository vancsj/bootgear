---
name: resolve
description: Settle a disagreement with the run's source of truth. Use before debate or when a debate stalls.
---

## Inputs and outcomes

Take the disagreement, caller, `<engine-root>`, and `<session-dir>`. Return one result to `execute` or `debate`.

- **Decided** — the decision and its `source_of_truth` domain, or the user's applicable deputy assertion.
  For a direct factual check, include the observed fact, source, and applicable version or run.
  Recheck before reuse after relevant source, input, environment, or state changes.
- **Escalated** — return `inconclusive` for an uncheckable fact, or return `debate`'s handback unchanged.
  A debate handback can be a recorded closed question, a factual refusal, or `inconclusive`.
  Use an unchanged observation from a factual refusal as evidence without another choice record or duplicate check.
  Recheck before reuse after relevant source, input, environment, or state changes.
  Send other checkable factual disputes to `converge`. A refusal or inconclusive result records no outcome.
- **Not settled** — no domain settled a stuck round. Let `debate` continue toward `round_cap`.

For review repairs, follow the decision from `execute`. Pass open choices directly to `debate` with their claim IDs.
Skip deputy settlement for those choices. Return **Not settled** on a stalled review debate.
For other choices, use before debate for disagreements at or above `debate_threshold`. In threshold mode, `execute` decides lower claims solo.
In a stalled debate, use the positions supplied by `debate` before it reaches the cap.

## Procedure

1. If settlement is stale, call `recall` with `session recall --recover` and the same run paths.
   Classify factual requests before choice escalation.
   Treat whether an artifact meets a stated request as factual, even when checking it requires inference.
   Send request compliance to `converge` before choice classification.
   Directly check only a whole literal claim that one observation settles without inference.
   Ask whether the observation could remain accurate while the complete claim is false.
   If yes, or if unclear, send checkable facts to `converge`.
   Return uncheckable facts as **Escalated** with `inconclusive`. Record nothing for that result.
   Preserve the original claim and all mandatory verification duties.
2. Classify the domain: `scope and outcome`, `current behavior`, `implementation approach`, or `correctness`.
   Use scope and outcome for what the user wants changed.
   Use current behavior for inspected file contents and command results. Keep the settled source authority.
   Do not infer correctness or request fit from accurate source content.
   Do not infer absent effects from observed output alone.
3. Compare the request with the applicable sources. Read the ticket if it controls scope.
   A description of current behavior never justifies leaving requested work undone.
   A clear request to change a rule or behavior settles that change. Record it at step 4.
   Update the affected source within your permissions or report it as outdated.
   Otherwise, check whether the requested outcome is possible with the rule unchanged.
   If it is impossible, name both sides of the conflict and go to step 5. Neither source alone settles it.
4. If the sources settle the choice, record the decision. Include `--claim <slate>:<id>` for a review repair.

   ```text
   <gear> --host <host> engine task session record-decision --mode resolve --summary "<decision and source_of_truth domain>"
   ```

   For a stuck round, omit `--question` and state that the decision broke the stall.
5. If the choice remains unresolved, follow the route for this caller.
   - For a stuck round, return **Not settled**. Do not start another debate.
   - Before debate, call `deputy:ask`. Use an `assertion` only if it settles the choice, including any conflict.
     Record it as `solo` with its slug and return.
   - If the choice remains open, retain only cited slugs present in the candidates.
     If deputy is absent, record `no-deputy:not-installed`.
     Call `debate` in the same turn. Pass the fields below.

| Pass to debate | Content |
|---|---|
| Decision | Plain question, touched domains, and each unsatisfied condition. |
| Sources | Full `source_of_truth`, `debate_threshold`, `task_type`, `goal`, and merged user, project, and task principles. |
| Run | Same `<engine-root>` and `<session-dir>`. |
| Deputy | Applicable `deputy_slugs` as past user decisions. Omit them if deputy is absent. |

## Rules

Apply only settled authorities. Keep `approach` out of the principles.
Leave production changes, outward sends, irreversible actions, goal sign-off, and mutation permissions with the user.
Require `debate` to recall its roster, parties, cap, policies, and admission. Keep those fields out of the handoff.
On escalation, leave recording to `debate` with `debate`, `debate-capped`, or `debate-degraded`.
Pass each free-text value as one quoted argument. Never interpolate it into a shell command string.

## Fallbacks

If a sibling skill is missing, stop and report `cli:setup` for `engine`. Resume after it verifies dependencies.

## Host mechanics

Get the absolute path from `cli:gear`. Run `<gear> --host <host> engine task <command>`.
Gear reads the run ID from the environment. Add `--dir <session-dir>` only for a custom directory.
Pass the installed Engine root, `<plugin-dir>` on Claude Code or `<plugin-root>` on Codex, as `<engine-root>`.

| Host | `<host>` | Install missing CLI |
|---|---|---|
| Claude Code | `claude` | `/plugin install cli@bootgear` |
| Codex | `codex` | `codex plugin add cli@bootgear` |

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `PI_SESSION_ID` for the run ID. For the Engine root, go up five directories and append `/plugins/engine`.
Use `bootgear_question` for permitted questions. Report cancellation or missing UI. RPC clients must answer Pi dialog requests.
