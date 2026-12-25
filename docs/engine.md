# engine

`engine` drives one task (ticket writing, design docs, triage,
ticket-to-PR, change review, artefact review) from the user's framing to a `succeeded` or
`failed` end, unattended
after a single clarification stage. The loop is generic; projects customize it
through configuration and registered skills, never by editing the loop.

## Components

| Component | Role |
|---|---|
| `start` | Explicit-only entry point; hands the request to `clarify`. |
| `clarify` | The only stage that asks the user work questions. Writes the settlement at `session init`. Also runs a required confirmation checkpoint mid-run. |
| `execute` | The autonomous loop: act on the current node, transition, report, check `goal`, close. |
| `recall` | Re-reads settlement, amendments, open todos and current node from disk. Decides nothing. |
| `resolve` | Settles a disagreement from the settled per-domain source of truth, or escalates. |
| `debate` | Multi-party argument for choices `resolve` cannot settle. |
| `task` CLI | `session` (ledger), `state` (state machine), `config` (layered config), `artefact` (bound artefact review). The only writer of the ledger. |
| hooks, machines | Reminder and question-boundary hooks, plus an observe-only compaction hook; one built-in state machine per task type. |

## Control flow

```
start -> clarify --(goal confirmed, settlement written)--> execute
                                                         |
     +---------------------- each iteration -------------+
     | recall -> act on node's reminder.do -> transition -> report -> goal check
     |              |
     |              +-> spec / test / review (by public name)
     |              +-> resolve --(no settled source)--> debate
     |              +-> memory-ledger lookup / record
     +--> succeeded | failed  ->  converge prune  ->  final pitch  ->  session close
```

- **clarify** assesses the request, fixes the task type, resolves and validates
  the state machine (built-in, project override, per-run adjustment), shows its
  diagram and every `leave_check` command for approval, and drafts `goal` with
  explicit *succeeded when* and *failed when* conditions. Only after the user
  confirms `goal` does it call `task session init`, once.
- **execute** first runs `task session validate`; a refusal fails the run. Each
  iteration then recalls, resumes any open debate question, does the current
  node's work, and transitions only when a branch destination is reached.
- A run ends `failed` when the failed condition holds, or when every unit of work
  is exhausted (recorded as a gap in `goal`). It also ends `failed` when it stops: a
  validation refusal, a missing dependency, an identity amendment, blocked work
  or a missing permission, with no authorized path left. A stall is not an outcome.

## Settlement

`clarify` writes the settlement into the session ledger at `session init`. After that, only `session write-ticket` changes it, and only `ticket_path` and `owned_artifacts`. It holds:

- `task_type` (one of `ticket-writing`, `ticket-to-pr`, `triage`,
  `change-review`, `design-doc`, `artefact-review`), `request_assessment`, and the complete
  resolved `state_machine`;
- `triage_cutoff` (`product` or `one-user`), required for a `triage` run;
  `one-user` needs the project's `cutoff-one-user.yaml`;
- `work_dir` (an absolute path or a path that starts with `~`), required for a `design-doc` run;
- `task_folder` (an absolute path or a path that starts with `~`), required for a
  `ticket-to-pr`, `change-review` or `artefact-review` run; `init` creates it;
- `artefact_review` (`request`, local `inputs` and an optional `config`), required
  for an `artefact-review` run and refused for any other type;
- `approach` (workflow steps) and `principles` (run-wide constraints);
- `source_of_truth` per domain: scope and outcome, current behavior,
  implementation approach, correctness;
- debate settings: `debate_threshold`, `debate_round_cap`,
  `convergence_policy` (`unanimous`), `consented_stop_allowed`, custom
  `debate_parties`, and the resolved `debate_party_config` snapshot (party
  `label`/`prompt`/`mechanism`/`enabled` only; model and profile stay in the
  `task config resolve` report);
- advisor settings: `advisor_roles` (`{roles, brief, startup}`; the roles the other
  vendor's host takes, from `independent-reviewer`, `adversarial-reviewer`,
  `refuter` and `gap-hunter`) and `converge_seats` (each converge seat `main`,
  `finder`, `r1`, `r2`, `gap-hunter`, `cutter` mapped to `native_subagent` or
  `advisor`; absent means all `native_subagent`). Only `r2` and `gap-hunter` may
  be `advisor`. `refuter` needs `r2: advisor`, and `gap-hunter` needs an advisor
  `gap-hunter` seat. With no `gap-hunter` entry, an advisor `r2` gives that seat
  its mechanism and launcher; a named reviewer role needs that party in
  `debate_roster`, not disabled, with `mechanism: advisor`. `session init` and
  `session validate` refuse every violation in one message. `task config resolve
  --name converge-seats` prints the seat mapping, and names an inherited seat
  outside it. `startup` is the user's
  `direct` or `deferred` choice. A direct call is one-shot advice and needs no
  paired listener. Deferred startup stores the approved single-line `launcher`,
  and optional `launchers` for single advisor seats; a listener starts at its
  first advisor task;
- `autonomy`: `no_further_questions` and an explicit list of permitted mutations;
- domain overrides `spec_override` / `test_override` / `review_override`, a
  skill name or a `{sub-task-label: skill}` map, optional
  `spec_review_skill` / `spec_review_override`, and `debate_mode`;
- the run manifest: `spec_skill` / `spec_review_skill` / `test_skill` /
  `review_skill`,
  `debate_roster`, `debate_admission`, `review_fix_mode`. A skill field is
  required only when the machine has a node that calls it: `spec_skill` for a
  node named `spec`, `test_skill` for `test-code`, `e2e-test` or `triage`, and
  `review_skill` for `review`;
- `goal` and `session_dir` (written by `init` as the resolved absolute path).

`ticket_path` and `owned_artifacts` belong to a `ticket-writing` run. `init` refuses them in the settlement. `session write-ticket` writes them. The ticket body has one legal path inside the run's session directory. The command never replaces a file that the run does not own.

A user-requested change is a `solo` decision `AMENDMENT <field>: <old> -> <new>`;
the latest valid one wins from the next recall. `state_machine` changes only
through `task state amend`; `session_dir` and `task_folder` cannot change.

## Resolve and debate

Most decisions are made solo. A decision at or above `debate_threshold`
(reversibility and blast radius by default) goes to `resolve`, which classifies
its domain and applies that domain's settled source. When no source decides
it, `resolve` hands `debate` the decision, domains, full `source_of_truth`,
threshold, `task_type`, `goal` and merged principles. The order of `resolve`,
the deputy and `debate` is in [decisions.md](decisions.md).

Before a separate factual investigation, Engine selects verification for the whole original claim.
One observation can settle a literal claim directly when no inference remains.
An accurate observation that can leave the claim false requires independent refutation. Unclear cases also require independent refutation.
Observed facts retain their source and applicable version or run. Relevant changes require a recheck before reuse.
Resolve returns direct facts as Decided under the applicable settled domain.
File contents and command results use current behavior. Source authority remains separate from factual completeness.
Debate returns direct facts in its factual Refused handback without opening a question or recording an outcome.
The caller uses unchanged observations without another choice record or duplicate check. Relevant changes still require rechecking.
Other checkable facts use Converge. Uncheckable facts remain inconclusive.
Request compliance is factual even when it needs inference. It reaches Converge before choice admission.
Mandatory reviews, Converge coverage, assertion attacks, cutting, tests, source selections, and memory-ledger checks remain required.

`debate` argues only choices. From a
caller's converge render, only `survived` findings and killed claims are briefed
as settled fact; `disputed` findings and `unverified` follow-ups are not. It
then:

- tags every entry of one question with a stable `[qN]` id, and opens with a
  round 0 on scope, principles and cutoff, closed by `scope-settled`;
- polls the enabled parties in `debate_roster` (default `main-agent`,
  `independent-reviewer`, `adversarial-reviewer`; two to five parties, always
  including `main-agent`) using
  `debate_party_config`; round 1 positions are independent, later rounds answer
  each other party. On all hosts a party's `mechanism` is `native_subagent`
  (a fresh sub-agent) or `advisor` (the other vendor's host). On Claude Code an
  `advisor` party is a one-shot `advisor` call asking Codex for
  counterexamples, and `adversarial-reviewer` without a `mechanism` uses it. On
  Codex an `advisor` party is a Claude Code listener in a debate seat in the shared coordination store;
- records unavailable or empty parties as `UNAVAILABLE` / `NO-RESPONSE` and
  owes one retry round per absence episode;
- closes with one of `unanimous_convergence` (only after an angle round that
  changes nothing and keeps `goal`), `consented_stop` (every party votes `CUT`),
  `round_cap`, or `degraded_convergence`. A stuck round calls `resolve` again
  before the cap.

Only skills listed in `debate_admission` may call `debate` directly.

## Delegation

- Each machine node's `reminder.do` names the skill that does its work:
  `spec` for spec authoring nodes, `spec-review` for independent artifact review,
  `test` for test and triage nodes, `review` for review nodes, and
  `resolve`/`debate` for `*-debate` nodes. A `triage` review node runs converge
  directly. A `ticket-writing` ticket node writes the body through
  `session write-ticket`.
- `execute` invokes domain skills by public name and passes `<engine-root>`
  and `<session-dir>`. The run id comes from the environment. Each
  domain skill checks its own `*_override` (including amendments) and hands off
  to a project skill when one is set. A missing required domain skill fails the run.
- `review` files every finding through converge; `converge gate`, as the
  review node's exit check on its forward exit, blocks that exit until the slate is complete.
  Other exit checks guard other exits. The artefact gate guards each forward exit of
  an artefact review. The spec-feedback gate and intake and the round check guard others.
- An authoring path runs a bounded author self-check before independent review.
  Only a closed check permits the review. A `fix` node that finds a requirement
  or design gap returns to spec review through a validated spec-feedback intake.
  A spec-feedback gate guards the return.
- In `ticket-to-pr`, main is the spec-author during `impl`. The impl agent reports
  a spec problem through a coordination seat. Main files a blocking observation in
  the spec plugin's store, revises the spec and closes the observation. The invariant
  text of `requirements.md` is locked, and a change needs the user's decision.
  `impl` leaves for its validation node only when no observation is open and the lock
  matches. It leaves for `spec-review` only after the fifth observation of the run.
- `memory-ledger:ledger` is asked before investigating an unknown fact. It is
  asked again after settling a fact that passes the write test. The decision
  carries `ledger:<slug>`, `ledger-worthy-unrecorded:<why>` or
  `no-ledger:not-installed`. Its absence never blocks `goal`.

## Hooks

Hooks find the ledger by the host `session_id`. The ledger is in the default
directory `~/.bootgear/session/`, or in the custom `--dir` that `session init`
registered in `.active/<session_id>.json`. `session close` removes that
registration. No hook writes the ledger.

| Hook | Fires on | Reads | Emits |
|---|---|---|---|
| session-start recall | Claude: startup, clear and compaction; Codex: startup, resume, clear, fork and compaction | hook `session_id`, `cwd`, `source`; ledger existence and `## closed`; the ledger's settlement `goal` and `principles`; user `principles.md` in the host config dir; `.bootgear/config/principles.md`; `.bootgear/config/review-standard.md` and `test-standard.md` | Codex: the session id, always. With an active ledger only: the run's `goal` (a plain string, or the `succeeded`/`failed` mapping); merged `[user]`/`[project]`/`[task]` principles; a standards block that names each standard file present with its rule IDs and severities and tells the model to read each file in full; and, only when `source` is `compact`, a recall nudge. Without an active ledger: nothing else. A read failure drops only that part |
| stop reminder | turn stop (Codex: also post-tool fallback) | ledger existence and `## closed`; marker `.<run-id>.stop_reminder_state` | a recall reminder on the 1st, 3rd, 5th … stop while stops keep coming within 30 s of the last reminder; the stops between are silent; silent when `stop_hook_active` or while a sub-agent of the run is running |
| state nudge | every tool call by the main agent | `task session read --section state --json`; marker `.<run-id>.state_nudge_state` (flock-guarded) | a transition reminder once the current node has been idle for 5 min, rechecked at most every 60 s; one escalated reminder after 15 more min for the same (node, activity time, transition count); nothing on terminal nodes or closed ledgers |
| question boundary | before a user-question tool call: Claude `AskUserQuestion`, Codex `request_user_input` | settlement `autonomy.no_further_questions`; marker `.<run-id>.question_retry_state` | with `no_further_questions: true`, a deny on the first call; one retry inside the retry window passes; a call after the window ends starts a new window; nothing without an active ledger |
| compaction observe | before and after a compaction | nothing | nothing; the event is observed only |

Host differences: the Claude stop hook adds context and never blocks. The Codex
stop hook returns a one-round `block` continuation, and a `PostToolUse`
fallback reminds when the previous turn never reached `Stop`. The Claude
session-start hook fires on startup, clear and compaction; the Codex one
fires on startup, resume, clear, fork and compaction. On all hosts it adds the goal,
principles and standards only while a run is active, and the recall nudge only
after a compaction in an active run. The Codex hook always prints the host
`session_id`, which is the run id. On all hosts, engine commands read the run id from the environment.
No Engine hook injects the run id into a Bash command.

## State and invariants

All run state is in the session ledger, one file per run keyed by the host
session id ([session-ledger.md](session-ledger.md)); the current node,
transitions and machine amendments are its `## state` and `## machines`
sections ([state-machine.md](state-machine.md)). Hook markers sit beside it.
Project config is under `.bootgear/config/` ([configuration.md](configuration.md)).

- No work question after `clarify`, except to recover a lost `session_dir`, for a required confirmation checkpoint, and for a change to the locked invariant text of the spec.
- Skills read the ledger only through `task session` / `task state`, never from
  model memory or by editing the file.
- Skills retain the settled session directory. The default directory needs no explicit `--dir`; custom directories do.
- No mutation outside the settled permitted-mutations list.
- `transition --to succeeded|failed` precedes `close`; `failed` is always a
  legal destination; `close` runs exactly once and is refused while a debate
  question is open.
