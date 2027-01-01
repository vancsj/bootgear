---
name: execute
description: Run the settled Engine workflow. Only main uses this skill after clarify confirms the goal.
---

## Inputs and outcomes

Take the confirmed `goal`, `<engine-root>`, and absolute `<session-dir>` from `clarify`.
Use `recall` first. Never initialize a run here.
Return a final pitch and closed ledger to the user.

- **Succeeded** — the success condition holds.
- **Failed, condition met** — the failure condition holds and the goal cannot be reached.
- **Failed, exhausted** — no unit of work remains and neither condition holds.
- **Failed, stopped** — name the validation refusal, missing dependency, identity amendment, blocked spec or review, or missing permission.

## Procedure

### Start or resume

Honor the settled advisor startup and launcher. Pass them to Debate and Converge.
Reuse the recorded seats. The consumer starts a deferred advisor when its first task is ready.
Use the same seat to resume a stale participant. Replace its participant only when resume fails.
Record advisor seat assignments in the run ledger. Direct advice follows the Advisor skill.
During coordinated work, main keeps exactly one printed waiting poll active.
Acknowledge all returned messages once with the exact `message_id` value.
Handle each return before following Gear's next step. At `done`, complete the slate checks before the next stage.
Resume confirmed inactive native owners by saved seat ID, including owners of ready work without an assignment.
Native participants follow Gear's printed waiting or idle-exit step. Keep advisor listeners and heartbeats active.
For an independent request reader, pass the run ID and session directory before code. No review slate is required.

### Run each iteration

1. **Recall.** Use `recall` with both run paths. Resume a genuinely open debate before work or goal checks.
   Use `state current` for the reminder, legal destinations, and exit gates.
2. **Act.** Follow the current `do`, or work toward `goal` if absent.
   Use `session update-todo` when work starts or ends. Check new facts through the memory-ledger rules below.
   For review repairs, use [Review claims and fixes](references/handoffs.md#review-claims-and-fixes) first.
   Apply `debate_mode` to other choices. In `mandatory`, resolve every choice.
   In `threshold`, decide lower choices solo and resolve choices at or above `debate_threshold`.
   For those choices, debate only when `resolve` escalates at or above the threshold.
   Follow printed branches from `spec-debate` through `spec` and `spec-review`.
3. **Report.** Use `session record-pitch` for milestones, blockers, and changes of direction. Keep questions out until the final pitch.
4. **Check the goal.** End only on success, failure, or the stopped path in Fallbacks.
   After two failures of the same step without new pitch, resolve, or debate information, reassess.
   If the failed condition holds, use it. Otherwise report the gap and try another unit.
   If no unit remains, fail as exhausted. Record the stuck point and the gap in `goal`.
5. **Transition.** Verify the branch decision and leave conditions. Use `state current` and `state transition --help`.
   Supply only the selected exit's check inputs and confirm its leave condition.
   Check the goal independently of flags and gates. Merge and state principles in the same turn.
   Read the next reminder. At a terminal node, do the closing work before the printed close command.

Check the full settled `debate_threshold` before deciding solo, even for a reversible choice.
The user owns scope. Leaving part of the request undone cuts scope.
Keep debate outcomes within the approved goal and permissions.

For a narrow, reversible choice below the threshold in `threshold` mode, give `deputy:ask` the question, options, and stakes.
Use an `answered` result only if every cited slug matches a candidate. Record the slugs and below-threshold basis as `solo`.
On a failed citation check, `escalate`, or `not-applicable`, use the threshold without asking.
If deputy is absent, record `no-deputy:not-installed` and continue.

### Assign writers

Main keeps its session model, coordination, transitions, decisions and checks. Main owns the test and independent review gates.
Keep this skill, its references and node reminders with main.
Start each writer brief with its goal. Give only the assigned inputs, permissions, checks and expected handback.
Tell writers to follow their brief and assigned skills. Have them ask main for missing instructions.
Read the settled `native_profiles`. Use the matching `native_launch` arguments from recall on each new launch.
Leave omitted settings to the host. If a required launch or resume fails, report the diagnostic and stop affected work.

- Without `spec-author`, main writes the spec. Otherwise launch one native author on the first spec task.
  Record its agent ID and role as a solo decision. Reuse that ID for every edit, including after compaction.
  Send the assigned spec call with its inputs, original run ID, Engine root, session directory and task folder.
  Include the stage, any `stop_after` and settled changes.
  Require the author to use the original run ID explicitly and return the full skill handback.
  Only that author writes the spec, including inline patches, findings, debate outcomes, stop revisions and restores.
  Wait for each handback before review or implementation. Keep invariant checks and approvals with main.
- Use `impl` for the implementation agent. When configured, delegate code fixes and reverts to that agent too.
  Reuse the existing agent or start it with that profile if the run starts with a fix.
  Name the permitted changes and required tests. Ask for changed paths and test results.
  Keep the same permissions, tests and review gates. Without this profile, keep the usual fix path.

### Dispatch the current node

Use the machine's `do` to choose the work and skill. Check the required skill and invoke its public name.
Before the first implementation step, use `reading status`. This applies to built-in, trimmed, and custom flows, with or without specs.
During repairs and later implementation steps, report missing readings once per entry and continue.
Obtain missing independent readings after launch permission, then compare them before code. Reuse independent planning work when it fits.
Give a fresh reader the raw request alone. Prefer another approved family, otherwise use a fresh native reader.
Use `reading record` for its own short reading and quoted interpretations of unclear lines.
Use `reading compare` for the author's reading and choices. Apply the run's `debate_mode` and `debate_threshold` to reading differences.
Record an explicit overall equal or different judgment. Different readings need a recorded resolution before code.
For clear requests, use a short reading and empty interpretation and choice lists. Add no extra node or review pass.
Keep unresolved interpretations out of success and failure conditions. Expose unsettled author choices to later reviewers as open to attack.
Preserve settled conflicts and their permitted reopening grounds.
Keep agent work rules in run records. Keep delivery obligations for the end of the run.
Require independent original product requirement checks from every review skill or override, even without a spec stage.
The review handback must quote every requirement beside an executed check and result, or an explicit unavailable reason.
Keep feasible missing checks open. Unavailable tool or access checks may end unattended runs with each unchecked quote disclosed.
Never treat omitted or unchecked rows as passed. Retain rows and links; refresh affected results when later patches change their basis.
Pass `<engine-root>` and `<session-dir>`. For a mapped override, pass the sub-task label. Each skill selects its override.
Read the actual handback. For spec calls, pass any node `stop_after` on every call, including re-entry.

Require the author check before independent review on an authoring path.
Follow the printed reminders. Read only the section for the active handoff.

- For author review or renewal, use [Authoring and independent review](references/handoffs.md#authoring-and-independent-review).
- For spec-review dispatch or a blocked spec, use [Required checkpoints and spec review branches](references/handoffs.md#required-checkpoints-and-spec-review-branches).
- For review claim handback or fixes, use [Review claims and fixes](references/handoffs.md#review-claims-and-fixes).
- For a contract gap or repeated finding, use [Contract gaps and repeated rounds](references/handoffs.md#contract-gaps-and-repeated-rounds).
- For artefact assessment or challenge, use [Artefact review](references/handoffs.md#artefact-review).
- For the `impl` node of a ticket-to-PR run, use [impl-loop.md](references/impl-loop.md).

### Select factual verification

Before a separate factual investigation, select verification for the whole original claim.
Use a direct check only when one observation settles that literal claim without inference.
Ask whether the observation could remain accurate while the complete claim is false.
If yes, or if unclear, use independent refutation through Converge.
Keep the original claim intact. Do not narrow it to fit the direct route.
Report the observed fact, its source, and the applicable version or run in existing task evidence.
A sentence match establishes wording. An exit status establishes that run's process result.
Correct calculations, request fit, achieved outcomes, and effects on other users require independent refutation.
Before reuse, recheck after relevant source, input, environment, or state changes.
Recorded observations apply only to their inspected version or actual run.

Keep mandatory reviews, Converge coverage, assertion attacks, cutting, tests, source selections, and memory-ledger checks.
Within those workflows, a supporting observation cannot replace checks of the complete finding or assertion.
Keep goal checks and choice admission unchanged.
Use an unchanged observation from debate's factual refusal as evidence without another choice record or duplicate check.
Recheck that observation before reuse after relevant changes.

### Check durable facts

Use only the public `memory-ledger:ledger` skill. Before new investigation, look up facts absent from the ticket, settlement, and earlier work.
Group one iteration's questions. Verify any hit before using it. On no match or failed verification, investigate.
Retain status `configured`, `unconfigured`, `broken`, `cooldown`, or `missing`. A missing or untrusted adapter is `missing`.
Memory ledger status never gates `goal`.

After resolve, debate, spec, or review settles a fact, apply this test, even when the skill is missing.
Will an agent on a different task run into this while it works? If not, do not write it.
Use these markers in `session record-decision`, outside pitches.

| Status | Action |
|---|---|
| Entry exists | Cite `ledger:<slug>` instead of repeating rationale. |
| New fact that passes the test | Ask the skill to place and write it. Cite `ledger:<new-slug>`. |
| Worth keeping inline for now | Record `ledger-worthy-unrecorded:<why not yet>` and the reason. |
| Skill absent | Record `no-ledger:not-installed` and the reason inline. |

Keep run decisions, todos, and pitches in the run ledger. Do not add versions to citations.

### Merge principles and brief roles

At each transition, session start hook, and delegated decision, read the sources below when present.
Concatenate them in written order. Label each level.

| Label | Source |
|---|---|
| `[user]` | Host user-principles file, separate from general instructions. |
| `[project]` | `.bootgear/config/principles.md`. |
| `[task]` | Settlement `principles`. |

Apply every compatible rule. A conflict requires incompatible demands on the same concrete decision or action.
Task wins over project, then user. Within a level, earlier wins. Do not sort or match rules by topic.
For a conflict between principles, record `solo` with `principles reconciliation: <sources>, <conflict>, <winner>`.
This record cannot settle a conflict between the request and a source of truth.
Give the level and, for a same-level conflict, each rule's position.
Keep `approach` out of principles.

At the same triggers, read existing `.bootgear/config/review-standard.md` and `.bootgear/config/test-standard.md` in full.
Skip a file already in context. The hook names both. Keep them separate from principles.

For every writing or judging subagent, including `impl`, name these files and add settlement principles.
Tell each new agent to read all assigned inputs in full before work. Repeat this after context compaction.
On follow-up, name new and changed files. With retained context, the agent reads only those files in full.
Each agent searches and reads sources independently for each claim and may reopen cited passages.
Give it only needed context. Keep other roles' conclusions private.

### Close

1. At a terminal node, prune review snapshots with `<gear> --host <host> converge converge prune <slate>...` and `--project-root`.
   Name each slate from `review slate <slate> ...` decisions once. Skip if none exist.
2. Before success, verify every delivery obligation against its real result. Keep this check outside artifact requirement coverage.
   Send a final pitch. Start with the questions that only a person can answer, worst consequence first.
   Give each question one line with the effect of each answer.
   After them, or in a separate file, put settled choices and all other open todos. Never drop an item.
   Name any part of the request left undone. Name each stage of the flow that did not run, and why.
   Include each unchecked requirement quote and actual unavailable reason, including runs that stop or hand off repairs.
   Include each chosen reading, alternatives, and outstanding uncertainty from `reading status` or recall.
   For every request conflict, disclose both quotes, the chosen reading, deciding authority, and reversal instructions.
   - For success, name the work and ledger.
   - For condition met, name attempted work, the failed condition, and what would make the goal reachable.
   - For exhaustion, name attempted work, the stuck point, and the gap in the failed condition.
   - For a stop, name attempted work, reason, and what a new run needs.
3. Run the `session close` action from `state transition` or `state current` once.
   On an open-question refusal, resume and close it through `debate`, then retry.

## Rules

Use the normal CLI next action for transitions. Use `state transition --force --reason` only for an authorized gate bypass.
Preserve run, destination, role, and ledger validation. Report the reason, destination, and bypassed controls.
Keep artifact and delivery permissions in `permitted_mutations`. A forced exit adds none.
If a goal mutation lacks permission, report the goal requirement and missing permission. Fail if no path remains.

Keep production changes, outward sends, irreversible actions, goal sign-off, and mutation permissions with the user.
Pass each free-text value as one quoted argument. Never interpolate it into shell code.

For a user-requested amendment, keep the original settlement. Read only [amendments.md](references/amendments.md).

## Fallbacks

Use the failed terminal path and report the reason for these stops.

- **Validation refusal:** return its grouped field problems.
- **Missing required skill or override:** name it once. Do not retry or use the general default in place of a named override.
- **Identity amendment:** reject a change to `session_dir` or `task_folder`. Report the real diagnostic and preserve both.
- **Blocked work or missing permission:** use the failed path when no authorized path remains. Use the checkpoint handoff when it applies.

Report missing or unconfigured memory-ledger status and continue.

## Host mechanics

Get Gear from `cli:gear`. Use `<gear> --host <host> engine task <command>` and plugin `converge` for Converge.
Use `claude` on Claude Code and `codex` on Codex. Gear reads the run ID from the environment.
Keep `session_dir` in context. Omit `--dir` for `~/.bootgear/session`. Add `--dir <session-dir>` only for a custom directory.
Pass the installed Engine root as `<engine-root>`.

Use `spec:spec`, `spec:spec-review`, `test:test`, and `review:review`.
If `cli:gear` is absent, install `cli@bootgear` through the host.
For missing sibling skills, report `cli:setup` for `engine`. Resume after setup verifies them.

### Claude Code

Use Agent for configured writers. Resume through SendMessage with the saved ID.

Follow the printed poll duration, timeout, and foreground or background instruction.
Collect the current poll result before another poll, including an acknowledgement.

### Codex

Use `spawn_agent` with `fork_turns: none` for overrides. Use `followup_task` with the saved ID.
Use `cli:gear` for Codex admission before each spawn, resume or retry, including independent readers.
Recover capacity before reporting a failed dispatch.
Give each native worker this rule.
For long commands, set a long `exec` yield and loop on `write_stdin` within that call until the command finishes.

For each writer task and before leaving the run with a writer, follow [Codex writers](references/codex-writers.md).
Send work through Gear. Use host follow-up only to wake a confirmed ended writer.

To wait for work, run the code that Gear prints. Do not check early and do not start a second poll.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `PI_SESSION_ID` for the run ID. For the Engine root, go up five directories and append `/plugins/engine`.
Use `bootgear_worker_start` with the role, independent task, and assigned `provider/model` and effort.
Use role `writer` for the spec author and `impl` for the implementation agent.
Use `bootgear_worker_status` and `bootgear_worker_wait` with the worker ID. A timeout leaves the worker active.
Use `bootgear_worker_followup` for another task. Use `bootgear_worker_resume` after reload.
Read-only readers use `bootgear_gear` with `engine task reading record`, the explicit run ID, and JSON input.
Use `bootgear_worker_abort` only for an authorized cancellation.
The Pi extension runs the main waiting poll with its own wait. Do not start duplicate waits.
Use `bootgear_question` for permitted questions. Report cancellation or missing UI. RPC clients must answer Pi dialog requests.
