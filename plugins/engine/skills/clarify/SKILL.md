---
name: clarify
description: Settle an Engine run's scope, workflow, authority, and permissions. Use before execution or at a required confirmation checkpoint.
---

## Inputs and outcomes

Take the original request from the user or `start`. Use the run ID from the environment.
Keep `session_dir` in context. Use `--dir <session-dir>` only for a custom directory.

- **Confirmed** — write the settlement once. Pass the goal, machine, permissions, `<engine-root>`, and absolute `<session-dir>` to `execute`.
- **Edited or declined** — revise the draft and ask for confirmation again.
- **Existing ledger, invalid machine, or refused settlement** — follow Fallbacks.

### Checkpoint mode

For `mode: checkpoint`, use this path before any new-run work.
Take kind (`models` or `source-selection`), task folder, pending payload, scope, and existing confirmations.
In a run, also take the Engine root and session directory.
Read [confirmation-checkpoints.md](references/confirmation-checkpoints.md) only for this mode.

Return one outcome to the caller.

- `checkpoint-confirmed` — kind, confirmed values, scope, and typed user confirmation references.
- `needs-confirmation` — kind, pending payload, unresolved question, and next caller action.
- `unavailable` — diagnostic, missing interaction mechanism, and next caller action.

Keep the existing run, advisors, and permissions.

## Procedure

Read the host user-principles file and the project's `.bootgear/config/{principles,review-standard,test-standard}.md` files when present.
Use answers already clear from the conversation. Settle the items below in the order that fits the request.
For work questions in items 1–5 and 8–10, give `deputy:ask` the question, options, and stakes.
On `answered`, use the answer and retain its slugs. On `escalate`, ask the user.
If deputy is missing, record `no-deputy:not-installed` and ask the user.

### 1. Assess the request

Read the request or ticket, the implementation path, and related tests or checks before choosing a workflow.
Write a nonempty `request_assessment` string outside `state_machine`.
Include observed scope, affected areas, size (`small`, `medium`, or `large`), evidence, and unknowns.
Keep the goal neutral while request readings conflict. Never make an unresolved reading the success or failure condition.
For shallow checks, state why they suffice. Reassess later only for new scope.

### 2. Choose a workflow

Show the node reminders first.

Check these built-in workflows.
   - `ticket-writing` — draft an issue body without design.
   - `ticket-to-pr` — implement a ticket.
   - `triage` — investigate one reported problem.
   - `change-review` — review a change already made.
   - `design-doc` — write requirements and design without tasks.
   - `artefact-review` — assess supplied output against a rubric.

Choose the first option that fits. If two workflows fit at that level, ask the user.

1. Use a built-in workflow unchanged.
2. Trim a built-in workflow if removing steps is sufficient. An exact request may need no spec or spec review.
3. Define a workflow for this task only if no trimmed workflow fits.

Keep the original `task_type` for the first two options. Omit it only for the third.
For the third option, write the graph in a working file. No project file is necessary.
Set `start` to the first work node. Map each result to its destination in `next`.
For example, use `audit: {uses: review, input: change, next: {pass: succeeded}}` under `nodes`.
Choose clarify, inspect, author, test, review, decide, fix or deliver. Use `do` and `leave` for a plain step.
Add commands by result, for example `exit_checks: {pass: {argv: [npm, run, lint]}}`.
Give each reviewer the original sources for independent checks.

- For `triage`, set `triage_cutoff: one-user` only for an explicit single user, install, or customer. Otherwise use `product`.
- For `design-doc`, require `work_dir`.
- For `ticket-to-pr`, `change-review`, or `artefact-review`, require one fixed `task_folder`.
  `init` validates, creates, and canonicalizes it. Reuse it for overrides, retries, and compaction.
  Never amend it or supply it as a leave argument.
- For `artefact-review`, record `artefact_review` with the raw request and nonempty local `inputs` paths.
  Save messages or remote extracts locally with provenance if needed. Add an optional task `config` for custom criteria or angles.
  Run `engine task artefact settings` to resolve defaults and host, project, and task settings.
  Before sign-off, show effective criteria, disabled items, evidence limits, and configured source paths.
  State the audience, purpose, reader task, and delivery mode from evidence. Mark unknowns and inferences.
  The default machine reviews the supplied inputs without edits or publication.

Use absolute or home paths for folders and artefact files.

### 3. Resolve the state machine

1. For a built-in workflow, check for `.bootgear/config/state-machine-<task_type>.yaml`. Use it as a full replacement when present.
2. Apply changes to a working copy of the selected definition.
   For `change-review` of another author's change, remove `fix`, `spec`, `spec-review`, and `spec-debate` unless the user requests fixes.
   Compare commit or diff authors, or the PR author, with the user. A missing author counts as a mismatch.
   Preserve the agreed correction scope and mutations.
   For every trim, keep `clarify`, both terminals and each retained step's text, operation, input, skill and command gates.
   Remove skipped nodes, their edges, branches, checks and round references.
   List each removed stage and its reason in `approach`, for the final pitch.
   Reconnect each continuing result to the next retained step or `succeeded`. Keep its result name.
   Update destination keys in reminder branches and checks. Combine branch conditions when results share a destination.
3. Run `engine task state validate <path> --preview`. For a trim, add `--against <built-in>`.
   Use the original project file for comparison when it replaces the built-in.
   Include the required fields. Correct errors. Show notices, changed routes and commands before approval.
   For a missing independent review, add review or record the user's explicit reason in `review_reason` on the graph.
4. Run `engine task state diagram <path>` on the validated machine.
5. At sign-off, show the choice (unchanged, trimmed or task-specific), the reason, the diagram and the reminders.
   For each `reminder.leave_check` or `reminder.exit_checks`, show:
   - Exact argv, tier, and exit it gates.
   - Resolved command prefix. Gear uses `gear.toml` for registered routes and `command -v` for other commands.
   - Any unresolved command.

Sign-off approves these transition checks. Put the approved definition in the `state_machine` block scalar. Init stores the complete graph.

### 4. Record approach and principles

Write nonempty strings for both. Use `approach` for workflow steps and `principles` for constraints.
Merge user and project principles with run principles before execution.

### 5. Set authorities by domain

Set separate `source_of_truth` entries. Default to these sources.

| Domain | Source |
|---|---|
| Scope and outcome | Ticket, issue, or user intent. |
| Current behavior | Code and existing tests. |
| Implementation approach | The settled approach. |
| Correctness after implementation | Checks and tests run after the change. |

Adjust for the task type. Omit the approach domain for triage when it adds no value.

### 6. Set the debate rules

Record `debate_threshold`. Exclude review repair decisions governed by `execute` from these defaults.
Resolve other choices if any condition below applies. Debate each unresolved choice above or at this threshold.

- An option leaves part of the request undone.
- Keeping a rule would prevent the requested outcome, and the request does not clearly ask to change that rule.
- Undo needs more than one revert, or the decision changes shared state.
- More than one person or customer is affected.
- The decision affects money, legal matters, security, or data loss.
- Any of these conditions is unknown.

Below the threshold, decide solo for a one-revert change within one component or file.
Record each threshold answer with the decision. Keep the threshold choice out of deputy.

- Default `debate_round_cap` to `4`. Use a requested positive cap. Give an owed unavailable-party retry one extra round.
- Default to `main-agent`, `independent-reviewer`, and `adversarial-reviewer`.
  Custom parties need unique `id`, `label`, `prompt`, and a host-supported `mechanism`.
- Use `convergence_policy: unanimous`. Default `consented_stop_allowed` to `true`.
  This policy allows `unanimous_convergence`, `consented_stop`, and `round_cap`. With `false`, remove `consented_stop`.

### 7. Set autonomy

Run `engine task session init --help` for the required autonomy mapping.
After sign-off, set `no_further_questions: true`. Leave only required checkpoints, unclear run identity recovery, and the invariant question of the impl loop.
After launch permission and before code, obtain an independent reading of the raw request.
Prefer another approved model family when available. Otherwise use a fresh native reader.
Reuse an independent planning reader for a short request. It records its own reading without seeing the author's interpretation.
Give that reader the run ID and session directory. Use the explicit run ID for a reader from another session.
Use `engine task reading record --input <reading.json>`. Include `request`, a short `reading`, and quoted `interpretations` for unclear lines.
For a clear request, use one short reading and an empty `interpretations` list.
Main uses `reading compare --input <comparison.json>` with its own reading, interpretations, and `choices`.
Record `overall: equal|different` as a judgment of both complete readings. Never decide from matching text.
For `different`, supply `resolution` with the chosen reading, alternatives, actual decision basis, and outstanding uncertainty.
For differing readings, resolve under the run's debate rules or permitted questions before code.
Each choice states the quote, chosen reading, alternatives, basis, and outstanding uncertainty. Matching readings need no choice rows.
For an internal request conflict, settle it under the current debate threshold before drafting.
Add `conflict` to its reading choice: second exact `quote`, common `input`, `decided_by`, and `change` instructions.
Keep the first quote, chosen reading, and reason in the existing choice fields. Record the decision in run history.
Use `solo`, `resolve`, `debate`, or `user` for `decided_by`.
Keep unsettled readings open to challenge. Reopen settled conflicts only with a new quote, incorrect fact, or serious harm. Disclose every choice and uncertainty at handoff.
Get a specific `permitted_mutations` list, including which Git, PR, ticket, or review actions are allowed.
A general instruction to act autonomously supplies no mutation list.

### 8. Select domain overrides

Ask once about specialized skills for the domains this machine calls.

- `design-doc` uses `spec`.
- `ticket-writing` drafts directly and uses `spec-review` to review.
- `ticket-to-pr` and `triage` use `test`.
- `change-review` uses `review`.
- `artefact-review` uses its stages and public `converge`, `resolve`, and `debate`.

For `spec_override`, `test_override`, and `review_override`, use a bare skill name or a `{sub-task-label: skill-name}` map.
Use project labels. At call time, apply valid amendments and match the current label. Use the general default if absent or unmatched.

Outside the review repair rules in `execute`, default `debate_mode` to `threshold`. Decide lower choices solo and resolve choices at or above the threshold.
For `mandatory`, resolve every choice. In both modes, debate only unresolved choices at or above the threshold.
`execute` rereads the mode at each debate node. An absent mode means `threshold`.

### 9. Record the run manifest

Record allowed capabilities. Use the preview requirements for custom steps, including renamed steps.

| Operation or task | Field |
|---|---|
| Author spec or design | `spec_skill` |
| Test or author diagnosis | `test_skill` |
| Review change | `review_skill` |
| `ticket-writing` | `spec_review_skill` |
| Optional independent spec review | `spec_review_skill` and `spec_review_override` |

Mirror each override's shape. With no override, use the general `spec`, `test`, or `review`.
At call time, use the domain skill's public selection contract.

- In `debate_roster`, list all permitted stable party IDs once. Always include `main-agent`.
- Record the resolved `debate_party_config` snapshot from item 10. Debate uses that snapshot.
- In `debate_admission`, list any other skills allowed to call debate directly. Leave it absent or empty for `resolve` only.
- Default `review_fix_mode` to `accepted_only` for external acceptance.
  Use `auto_within_permitted_mutations` to allow automatic `fix-now` patches within the run's permissions.

### 10. Set advisor roles and startup

Check required CLIs and the advisor skill without launching or pairing. Report real errors. Use the host requirements below.
Use Converge `config resolve` at the review project before launcher approval.
Include the approved task `converge.yaml` if the task folder has one. Show effective finder, r1, and r2 counts.
For stage routing, show the resolved spec and code finder models and efforts beside those counts before sign-off.
Save an approved task config as `converge.yaml` in the settled task folder for both review stages.
Resolve `converge-seats` without a task config. Offer only available roles among independent reviewer, adversarial reviewer, refuter, and gap hunter.
Recommend adversarial reviewer and gap hunter, or adversarial reviewer alone when `gap-hunter` resolves to `native_subagent`.
Take an explicit decline as no advisor for that role. Record `native_subagent` in its place only after that decline.

Choose the advice mode before sign-off. Use a separate seat for debate, each persistent refuter, and a persistent gap hunter.

| Choice | Action |
|---|---|
| `deferred` | Verify and settle the launcher now. Start the advisor when work first needs its seat. |
| `direct` | Use one-shot advice. Omit the launcher. |

Use `{invitation}` as one whole launcher argument. Use `{seat}` only when the launcher needs the seat name.
Use the requester's launch command to select the model and effort.
Give a Converge advisor seat its own launcher when `r2` and `gap-hunter` need different models or efforts.
Show each exact launcher and the planned roles at sign-off. Report any failure with its diagnostic.

Merge the selected mechanisms into the task files. Preserve existing party and writer settings.
Set selected debate parties to `advisor` and the rest to `native_subagent`.
Set `r2` to `advisor` only for refuter, and `gap-hunter` to `advisor` only for gap hunter.
Name every Converge seat, except an inherited `gap-hunter` that keeps the gap hunter role.
Write `gap-hunter: native_subagent` when the user declines gap hunter and `r2` is `advisor`.
Use the following route. Add `--task-config-file <task-config-file>` for each task config.

```text
<gear> --host <host> engine task config resolve --name <name> --project-root <project-root> --json
```

For `debate-parties`, add `--report models`. Show `model_report` and the assigned roles.
Save the resolved `debate_party_config` and any `native_profiles` in settlement. Do not copy `effective`.
Keep configured native debate parties in the enabled roster unless explicitly disabled or assigned to an advisor.
For `converge-seats`, follow `next` and store `converge_seats`.
Record `advisor_roles: {roles, brief, startup}`, with one line for the brief. Add an approved one-line `launcher` when supplied.
Add each seat's own launcher as `launchers: {r2: <one line>, gap-hunter: <one line>}`, with only the seats that differ.
With no roles, omit startup and launcher.

### Confirm and initialize

Show the goal, diagram, reminders, gate commands, advisor roles and seats, advice mode, and launcher.
State concrete success and failure in one or two sentences. Keep a stall open while a path remains.
Allow edits. Require explicit sign-off. Write `goal` with text values `succeeded` and `failed`.

Run `<gear> --host <host> engine task session init --settlement-file <file>` with all settled fields.
Let Gear set `session_dir`. Use the parent of the printed `INIT <ledger-file>` for all active-run handoffs.

After init, record deputy answers as `solo` decisions with their slugs.
Initialize the coordination store for persistent advice. Record the assigned advisor seats for the run.
Use Advisor to start seat heartbeats.
Hand the confirmed run to `execute`.

## Rules

Keep production, outward sends, irreversible actions, goal approval, and mutation permissions with the user.
Use `deputy:record` only for the user's confirmed standing decisions.
Record a mid-run change as a session decision. Keep the original settlement.

## Fallbacks

- For unclear identity, recover `<session-dir>` and resume. Never create a replacement run.
- If the ledger exists, report the rerun and use `recall`. Do not rerun init or append a suffix.
- If an adjusted fixed workflow fails validation, try the base or project machine unchanged.
  If that fails, report the error and stop before writing settlement.
- If init rejects settlement, fix every listed field and retry without `--force`.
  Ask the user for a valid value if the refusal concerns a confirmed value.
- For a missing sibling skill, stop and report `cli:setup` for `engine`. Resume after verification.

## Host mechanics

Get the absolute path from `cli:gear`. Run `<gear> --host <host> engine task <command>`.
Use the installed Engine plugin root as `<engine-root>`. All hosts support `native_subagent` and `advisor`.

- **Claude Code** — use `claude` and `CLAUDE_CODE_SESSION_ID`. Install missing `cli@bootgear` through the host.
  Only refuter and gap hunter need a listener. Debate is direct if `command -v codex` succeeds.
- **Codex** — use `codex` and `CODEX_SESSION_ID`. If needed, run `codex plugin add cli@bootgear`.
  Refuter, gap hunter, and debate each need their own listener. If `advisor` is absent, report it and record no advisor role.
  After clarify, set the goal with the Codex goal tools.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `PI_SESSION_ID` for the run ID. For the Engine root, go up five directories and append `/plugins/engine`.
Use `bootgear_question` for permitted questions. Report cancellation or missing UI. RPC clients must answer Pi dialog requests.
