---
name: debate
description: Settle an unresolved Engine choice with several parties. Use for review repairs or choices that meet the debate threshold.
---

## Inputs and outcomes

Take the decision, settled sources, principles, and any caller Converge render.
Require an unsettled `resolve` result or an admitted direct call. Use Engine's debate.

Return one result to `resolve` or the admitted caller.

| Result | Handback |
|---|---|
| **Refused** | Factual dispute or failed admission check. Record nothing. Return a direct observation or the required `converge` or `resolve` route. |
| `inconclusive` | No source can settle a fact. Record nothing. |
| **Deputy assertion** | Answer and cited slugs on an admitted direct call. Dispatch no parties. |
| **Closed question** | Question ID, closing outcome, answer, dissent, and absence data. |

For review repairs, return non-unanimous outcomes as open questions to `execute`.
For other choices at `consented_stop` or `round_cap`, return main's decision. Include any answer from `resolve` after a stall.
`scope_settled` ends only round 0.

## Procedure

### Admit and brief

Before recording, handle factual disputes before testing choice admission.
Treat whether an artifact meets a stated request as factual, even when checking it requires inference.
Return factual **Refused** with the `converge` route for request compliance. Do not send it to deputy or debate parties.
For other facts, select verification before starting the check.
Directly check only a whole original literal claim that one observation settles without inference.
Ask whether the observation could remain accurate while the complete claim is false.
If yes, or if unclear, send checkable facts to `converge`. Return `inconclusive` for an uncheckable fact.
For a direct check, return the existing factual **Refused** handback.
Include the observation, source, and applicable version or run.
Open no question and record nothing for that handback.
The caller uses an unchanged observation as evidence without another choice record or duplicate check.
The caller rechecks before reuse after relevant source, input, environment, or state changes.
Preserve the original claim and all mandatory verification duties.

Admit review repairs routed by `execute` with the claim ID and two live options. Skip threshold and deputy checks.
For other direct choices, require all four conditions.

- `debate_admission` names the caller.
- The caller supplies a plain decision and at least two conflicting live options.
- The caller checked the settled sources and principles without a decision.
- The choice meets at least one condition in the settled `debate_threshold`, even for a reversible change.

Name the failed check on refusal. Require an admitted caller to assemble the full brief.

Use `recall` with `session recall --recover` for the effective settlement and `session_dir`. Use `session read --question <qid>` for one debate.
Use the settled `debate_party_config`, roster, custom parties, cap, consent and convergence policy, and admission.

Give each party these items at round 0 and each later round.

- The decision, all `source_of_truth` domains, `debate_threshold`, and the reason it applies.
- `task_type`, `goal`, and merged user, project, and task principles. Omit `approach`.
- Existing project standard paths in `.bootgear/config/`. Tell each party to read them first.
- The caller's Converge render, when present. Treat `survived` and killed claims as settled. Keep disputed findings and unverified follow-ups open.

Include `deputy_slugs` from `resolve` as past user decisions. Ask each party if each still applies.
Record the reason for each departure. Do not ask deputy again.
For other admitted direct calls, ask `deputy:ask` before dispatch. Use cited slugs in the same brief.
Return an `assertion` without dispatch only if it settles the choice, including any conflict.
If deputy is absent, record `no-deputy:not-installed` and omit slugs.

### Parties

Dispatch only enabled stable IDs in `debate_roster`. Use 2–5 parties, including `main-agent`. Exclude external review and Converge roles from that count.
Use configured labels in prose only. Record the stable ID.
Apply `label`, `prompt`, `mechanism`, and `enabled` from `debate_party_config.parties.<id>`.
Use the full enabled roster for review choices too.
On every native launch, including retries, use the `native_launch` arguments for `parties.<id>` from recall.
Leave omitted settings to the host. Keep main on its session model and advisors on their launchers.
If the host refuses a setting, report its diagnostic and follow the dispatch failure rules.
Append `advisor_roles.brief` for an advisor. Reject invalid configuration before dispatch.
Custom parties use `{id, label, prompt, mechanism}`. Use a host-supported mechanism.

### Round 0: scoping

Resume the open question from `recall`. Otherwise run `session next-question-id` and use its printed round-0 submission.
If it refuses for an open question, resume that question.

Each enabled party gives its own topic, scope, principles, and cutoff. Record a real position or marker for each.
Discuss once. Each party agrees, refines, or refutes named points. Main records the scope and unresolved caveats.
Allow dissent. For an all-marker round, use the `debate-degraded` path. Otherwise submit `scope_settled` and use the printed round-1 submission.

### Rounds

Record one position per party as it arrives. Preserve earlier entries and omit unchanged restatements.
Require independent round-1 positions. From round 2, require each party to answer each other's latest position.
Use agreement, refinement, or refutation of named points.

At each round start, run `recall` with `session recall --recover`. Brief and finish the round under that effective state.
Apply roster, party, and cap amendments at the next start. Preserve recorded rounds.
Keep remaining parties. Drop removed parties after any retry owed. Brief added parties for an independent first position.

If the cap holds at the next start, close with `debate-capped` after any owed retry.
If a round stalls or compaction interrupts it, read only the relevant section of [round-recovery.md](references/round-recovery.md).
If dispatch fails or a reply is unusable, read [unavailable-party.md](references/unavailable-party.md) for the marker and retry rules.
Keep absence episodes separate.

### Recording

Use Gear's opening templates. For later positions use `session record-decision` with `--mode debate`, the question ID, and this form.

```text
round N, party '<role>': <position>
```

Use one line. For closure, omit `round N`. Include the question ID and required positions, dissent, or absences.

| Mode | Summary prefix |
|---|---|
| `debate` | `unanimous_convergence:` |
| `debate-capped` | `consented_stop:` or `round_cap:` |
| `debate-degraded` | `degraded_convergence:` |
| `scope-settled` | `scope_settled:` with topic, scope, principles, cutoff, and dissent. Requires a real round-0 position. |

For review repairs, add `--claim <slate>:<id>` only to the closing entry.
Close each question once. Record nothing after closure.

### End a round

- **`unanimous_convergence`:** require agreement on substance and no live objection that changes the outcome.
  Run the angle round below. Require the result to meet the effective `goal`. Only `AMENDMENT goal` can narrow it.
- **`consented_stop`:** require `consented_stop_allowed: true` and an explicit `CUT` from every party in the round.
  Silence, absence, non-response, or `continue` prevents consent. Record final positions and CUT voters.
  Main states its position and strongest unresolved objection. Check consent yourself. Gear checks only summary presence.
- **`round_cap`:** at the cap (default 4), main decides except for review repairs. Record its position and strongest unresolved objection.
- **`degraded_convergence`:** apply only the conditions in [unavailable-party.md](references/unavailable-party.md) after dispatch failure.

For a tie, continue toward the cap unless all parties explicitly vote `CUT`.

### Angle round

When every party agrees, run one more round before closing. Get `decide` and `attack` lists from the public `converge` command.
Each party names and applies at least two angles no party has used for this question.
Start with `angles: <ids>`. Check the effective goal with `goal: kept` or `goal: narrowed <what>`.

```text
round N, party '<role>': angles: <id>,<id>; goal: kept; <position or response in one line>
```

A narrowing is a new objection. If any position changes or a new objection appears, continue ordinary rounds.
Otherwise close with `unanimous_convergence`.

## Rules

Keep production changes, outward sends, irreversible actions, goal sign-off, and mutation permissions out of deputy.
Pass each free-text value as one CLI argument. Let Gear report exact syntax and refusals.
Skip recovery references in ordinary rounds.

## Fallbacks

Use the unavailable-party rules for failed dispatch.
For a missing required sibling, stop and report `cli:setup` for `engine`. Resume after verification.

## Host mechanics

Get the absolute path from `cli:gear`. Run `<gear> --host <host> engine task <command>`.
Use `<gear> --host <host> converge converge <command>` for angles. Add `--dir` only for a custom session path.
All hosts support `native_subagent` and `advisor`. Do not switch mechanism after a failure.
A failed native spawn, failed or timed-out advisor call, or missing advisor skill makes a party unavailable.
Read only the current host's section.

### Claude Code

Use `--host claude`. If Gear is absent, install with `/plugin install cli@bootgear`.
Use a fresh subagent for `independent-reviewer`. Give it the full brief without main's position.
By default, `adversarial-reviewer` uses `advisor`, `--mode asking`, direct communication, and `review`.
Use the same dispatch for all advisor seats. Send the full brief and request counterexamples.
For a native mechanism, use Agent with the configured launch arguments.

### Codex

Use `--host codex`. If Gear is absent, run `codex plugin add cli@bootgear`.
Use `spawn_agent` with `fork_turns: none` for native party overrides. Treat a spawn timeout as unavailability.
Use direct advice when the settlement selects `direct`.
For persistent advice, send the first request to the debate seat and run the approved launcher.
Reuse the seat for later requests. Report a missing listener through the unavailable-party path.
Run each Gear coordination command directly through native command tools.
Use native completion notifications and collect each completed result once.
Never use persistent JavaScript `functions.exec` loops to run, monitor, or restart coordination commands.
Follow Gear’s printed wait instructions. Start the foreground poll and wait up to 300 seconds in one `functions.exec` call.
Skip short checks. On input or timeout, keep the same poll and collect its result before another poll.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `PI_SESSION_ID` for the run ID. For the Engine root, go up five directories and append `/plugins/engine`.
Use `bootgear_worker_start` with the role, independent task, and assigned `provider/model` and effort.
Use `bootgear_worker_status` and `bootgear_worker_wait` with the worker ID. A timeout leaves the worker active.
Use `bootgear_worker_followup` for another task. Use `bootgear_worker_resume` after reload.
Use `bootgear_worker_abort` only for an authorized cancellation.
