---
name: converge
description: Verify the assertions of an artifact, its findings, or both through independent finding, attack, and cutting. Use for artifact review, to check what an artifact states, or for factual disputes.
---

## Inputs and outcomes

Take the artifact, mode, lenses, find-angle paths, principles, standards, and optional config.
In Engine, take the settlement. The caller can select one refuter, turn off the gap hunt, or supply a gap-hunt brief.

Return the final render to the caller. Include counts for findings, fix-now, fixed, follow-up, and killed.
In mode `claim` or `both`, also include counts for upheld, refuted, and disputed assertions, with each refuted assertion's refuting attack.
Keep finding choices and follow-up statuses and choices. Include fix-now patches and recorded fix checks.

| Outcome | Condition or handback |
|---|---|
| `converged` | No reported finding or assertion remains disputed. |
| `unconverged` | List disputed findings and assertions. |
| `blocked` | Name the unavailable seat or role and pending claims. |
| `aborted` | Give the cancellation reason and incomplete coverage. Keep the source evidence. |

Follow-ups keep their status and do not change the outcome.
The caller routes choices through deputy, resolve, or debate. A handback adds no mutation or delivery authority.

## Procedure

### Prepare the slate and seats

Get Gear through `cli:gear`. Run each bare verb in this doc with its route prefix.

```text
<gear> --host <host> converge converge <verb>
<gear> --host <host> cli coordination <verb>
```

Use the coordination prefix for `init` of the store, `reserve`, `join`, `replace`, `release`, `heartbeat`, `send`, `poll`, `complete`, and `blocked`.
Use the Converge prefix for all other verbs.
Only the Converge planner creates tracked assignments. Main uses `send` for messages.

Initialize the coordination store once.
Open a slate with Converge `init`. Pass the mode, lenses, angles, config, and settlement that apply.
For request reviews, bind the raw request with `--request "<text>"` or `--request-file <existing-request-file>`.
Pass `--no-gap-hunt` when the caller turns off the gap hunt. One refuter does not turn it off.
Mode `finding` (default) converges on findings and needs lenses.
Mode `claim` converges on the assertions of the artifact and takes no lenses.
Mode `both` converges on both and needs lenses.
Never pass lens `claims`. The mode adds it.
For an active slate, resume through `poll`.

Use the returned seats, invitations, and native profiles. Give each invitation only to its participant.
Use native model and effort profiles as guidance. On Codex and Pi, use the strongest host model for the cutter.
Never choose a cutter smaller than main. Explicit user profiles win. Keep each participant for its reply work.
Use `advisor:advisor` for an advisor seat. Follow the approved launch from requester `poll`.
When opening the slate, pass `--artifact` and `--advisor-brief` for the advisor.
One advisor brief serves every advisor seat. Name no role in it.
After each successful native or advisor launch, report the current invitation through Gear with `cli coordination launched <invitation>`.
Start each invitation once, with the launcher of its seat. The configured count is the maximum number of advisor seats.
Keep advisor seats while the outer review has more visits. Release them when the review ends.
If a participant disconnects, try to resume it before replacing its stale seat.
Use the new invitation to give the replacement the same seat.
For a native replacement, put the returned `join_command` in its private brief.
Ask it to run the command in a separate command tool call.

Main records seat, agent ID, and invitation in a seat table at spawn. Main resumes only an agent from that table.
Do not resume an agent whose `join` printed another seat name, or whose ID is not in the table.
Spawn a fresh agent with the seat invitation instead.

Give each role its artifact, brief, rules, saved evidence, and public work. Tell it to read the principles and standards.
Keep author hypotheses and other roles' reasoning out. Allow assigned action files, own slate events, and memory-ledger use.
Preserve source, artifact, and production write limits.

Fill this part yourself for every new or continued role turn.

```text
Tests already ran:
- latest test: <recorded command>; result: <one recorded result line>
```

Use the latest ledger command and one result line, even if narrow. Keep commands separate. Omit exit code and record path.
Use `none recorded` when absent. Tell roles to skip covered runs and probe uncovered behavior when needed.

### Get current work

Join the assigned seat. Follow each printed poll and action step.
Use the assignment's evidence, angles, and action coordinates. Fill only conclusion and evidence fields.
After partial fixed checks, poll again. Check each remaining angle ID for its claim.
Use evidence text for each attack or each check. Only cut actions map angle IDs to evidence.
Recover omitted definitions with `cli coordination lookup angle ID` or `lookup claim ID`.
Read every printed work page before submission. Keep its presentation number on later page requests.
Read each item's kind and truth target. Test an assertion's quoted statement or a finding's reported defect.
Use the supplied reviewer seats. Read each decision's target and effect before submission.
A `withdraw` reply withdraws the whole claim, including other batches.
An `accept-reply` verdict accepts the finder's rebuttal and closes that batch. Earlier disputed claim states stay disputed.
Check the returned claim and batch states after submission.
Main starts its root heartbeat after init. A root on another host starts its heartbeat after join.
Keep the root heartbeat independent of poll. Restart it when the command returns.
A native sub-agent runs no heartbeat and starts no background task.
Save the assignment ID and all its actions in one JSON file.

```json
{"assignment_id": "a1", "actions": [{"at": 2, "reason": "No caller uses this path."}]}
```

Use the number for the selected action in each coordinate. Add the evidence and decision fields from its template.
Run Converge `act --input FILE` in a separate command tool call. It completes the assignment and returns your next work.
A refusal names every problem and writes nothing. Correct the batch and run it again.
Send an empty `actions` list when the work found zero claims. Add `"reply"` for the receiver when needed.
Add `"complete": false` only to save part of the work and keep the assignment open.
Poll returns all unread messages before assignments.
Main inspects current claims with Converge `status --json`. Worker `lookup claim` remains limited to delivered claims.
Use one `poll --ack` with the exact returned `message_id` value. It does not close an assignment.
Use `complete` with the assignment ID and reply only for an assignment without Converge work.
Use `blocked` for blockers and `send` for information.
Use `send` for questions to main. Never ask the end user from an advisor seat.

### Keep main polling and resume ready owners

- Main keeps exactly one printed waiting poll active during coordinated work.
- Collect the current tool wait before another poll, including an acknowledgement.
  Acknowledge the exact returned `message_id` value once. Handle every message, then restart unless main receives `done`.
- At `done`, check `converged`, verify the gate and read the render before finishing. Include any disputed claims.
- Native participants follow the printed poll step after joining, resuming, and each action.
  End the idle turn when Gear says so. Waiting participants count against native capacity.
- Follow a `retry` result with the next printed poll after the current tool wait completes.
- Main follows blocked-work results for assignments, unassigned ready actions, and unread deliveries.
- Resume each confirmed inactive owner from the seat table. Try resume before replacement. Keep its seat and independent role.
- Follow native status refresh requests. Report failed tools with their diagnostics and follow the printed recovery step.
- Keep advisor listeners and their heartbeats active until Gear stops their pairing.
- Read liveness and activeness as separate values. A fresh heartbeat proves liveness only.
- Active also means live. A live but inactive owner with open work blocks main Stop.
- If status stays unknown after one refresh, pause only dependent work. Keep other work moving.

### Apply the role rules

- **Finder:** check each applicable tell. Search and run a positive control before filing.
  Record coverage or why a tell is absent. Use observed output or complete source paths. Classify reproduced, traced, or inferred.
  Before filing text concerns, name a plausible wrong action or false technical claim.
  Keep conflicting required outcomes and false comments that would mislead a later change.
  Skip ambiguity, undefined terms, names, length, style, and peer differences alone.
- **Gap hunter:** find what lenses missed. Send an empty `actions` list when you find zero claims.
  Follow the rule of the `gap-hunt` item. Read the source yourself, and repeat no claim that the item lists.
  The `act` call that completes the assignment records `gap-hunt-done`.
  `gap-hunt-done` closes the gap hunt. `last: true` closes only a fresh-eye batch.
  Use `request-against-itself` for conflicting request statements. Use any one-line label for other gaps.
  Handle finder replies for your own gap-hunt claims.
- **Assertion finder (lens `claims`):** file each load-bearing statement of the artifact as one claim.
  Quote the artifact and name where it says it. `caps.claims` limits the count. Do not widen an assertion at escalate.
- **Claim finder:** check for higher severity and record the check even if the claim stays the same.
  Use a concrete route to support widening.
  Answer refutations and cuts with new evidence or the applicable acceptance action.
- **Refuter:** assume refuted until checked sources establish the claim. Check applicable table angles and record absent tells separately.
  Refute a repeated settled conflict unless it cites the decision and new grounds. Check deviations from the chosen outcome separately.
  Use `no-refutation` for checked angles that do not refute the claim. Use `attack` only for a refutation.
  Complete all fixed and fresh checks before finder replies. Submit the assigned replies and verdicts once per owner.
  A rejected reply leaves the claim disputed.
  For fresh eyes, choose your own one-line angle names. Avoid names in `used`.
  Try to defeat the claim through a different source, observation or reasoning method from the previous checks.
  Choose independently from original evidence and used angle names.
  Do not expose another refuter's reasoning for diversity, including source selections, observations, conclusions, or arguments.
  `attacks` lists prior checks for this claim and batch, including attack and no-refutation rows.
  Each attack and each no-refutation row counts toward the cap.
  Put `last: true` on the final fresh-eye action of each claim to close its batch below the cap.
  `last: true` does not close a gap hunt.
  Group checks with no refutation for one claim's current batch. Keep refutations singular.
  Read cited sources. Verify memory-ledger evidence first for claims about intent, or about a guard or capability elsewhere.
- **Cutter:** an assertion takes no cut. Default to cut for findings. Raise ratings only with evidence. Use saved evaluate definitions, lens policy, and effective difficulty basis.
  For wrong-output, cite trigger frequency in the size evidence. Use rare only for an evidenced uncommon combination.
  Population alone does not prove rarity. Use one or many for ordinary or unknown frequency.
  Security and data-loss keep their population rules. Keep rate counts and reach separate from frequency.
  Give choice options when facts hold but the remedy needs a decision.

Let the CLI compute phases, role work, cutoff, and eligibility. Give evidence and judgment only.

### Finish

Follow requester `poll` for work. Use cutoff, render, and gates for final checks.
Before normal completion, an independent finder records `review-check` evidence against every original product requirement.
Keep agent work rules in run records. Keep delivery obligations for the final run check.
Record rows while checking. Each row quotes the requirement and names the executed check, actual result, and outcome.
Use `review-check --show` for the current table. For large tables, save its JSON output and read it in sections.
Use one short inline input for a small request. Link a shared check from all relevant quotes.
Check inventory completeness against the raw request, then set `complete: true`. An omitted row never passes.
Another existing reader, including r1, compares that inventory with the raw request through `review-check`.
It records `comparison` with only `missing` quotes, an executed `check`, and its `result`.
The assignment binds the compared inventory. Refresh refused work after the inventory changes.
Full passes check all rows. In patch scope, read the patch and record `affected` quotes, including `[]` when none changed.
Recheck failed, unchecked, new and affected rows. Keep other passes with their original pass numbers.
If impact is uncertain, recheck the row. Use a full check for a changed request or baseline.
The gate checks the comparison record and named gaps. It does not judge request meaning.
Keep feasible missing checks open. Link a failed check to a finding and preserve its disposition.
For unavailable tools or access, use `unchecked` with the missing mechanism and actual diagnostic in `unavailable`.
These rows permit unattended completion. Include each unchecked quote and reason in the final handback, including repair handoffs.
Never count unchecked rows as passed. A human coverage override needs `finish --force --reason` and disclosed gaps.
Give finders only the raw request and their own checks before their independent work finishes.
Follow `poll` and `ready`. Check the worker result before reporting completion.
Compare open claim IDs using the OPEN summary or full JSON. Never infer reopening from truncated problem lists.
Keep survived, disputed, killed, and unverified status separate from cutoff. Keep follow-ups visible.
Follow the current cutoff. Route current explicit failed requirements before rarity; preserve verified fixes.
Route rare wrong-output follow-ups before choices or repairs.
Start no repair or further review for that follow-up alone.
Upheld, refuted, and disputed assertions are not findings or follow-ups. Report a refuted or disputed assertion with its refuting attack.
For an applied fix-now patch, the caller runs checks and an independent patch review. Record its fix check through the CLI.
After a failed fix check, the caller reverts within its permissions.
Finish the slate after the gate and handback. Record a fact with `memory-ledger:ledger` only if an agent on a different task will run into it while it works. Keep run decisions and todos with the task.

### Abort or correct a recorded mistake

Main can abort an active visit with Converge `abort` and a nonempty reason.
Keep the named slate ID for retries. Report the cancellation reason and incomplete coverage.
Do not treat an abort as passed coverage or permission to change the artifact.
For stale action inputs, refresh work through poll.
For a recorded withdrawal or verdict mistake, the participant reports the mistake and source slate to main.
Main finishes or aborts the active source, then uses the correction command and inputs from status.
Supply normal review inputs with the source mode and lenses. Keep the correction reason nonempty.
Run the new assignments and checks independently. Keep the source events unchanged.

## Rules

Keep finder, refuter, gap hunter, cutter, and main separate. Main must not write another role's evidence or judgment.
Give the gap hunter no other seat's evidence, attacks, or ratings.
Never give a refuter its own claim. Use trusted agents if CLI role checks alone provide insufficient identity assurance.
Keep facts in Converge and remedy choices with the caller.
Keep production changes, outward sends, irreversible actions, goal approval, and mutation permissions out of deputy.
Keep the settled seat mechanism when you replace a participant. Keep all other write limits for read-only roles.

## Fallbacks

For an optional launch failure, run `fallback` with the affected seat and its diagnostic.
Put the returned `join_command` in the native participant's private brief.
Report the advisor gaps from status.
Pass `--require-advisor` at init if the task requires external coverage.
Report a blocked wait with the seat and assignment. Resume or replace the participant before retrying.
If a required participant is unavailable, return `blocked` with its diagnostic and pending claims.
If memory ledger is missing, unconfigured, or broken, report its status and diagnostic. Use checked sources when it cannot help.
For missing siblings, report cli:setup for converge. Resume after setup and restart.

## Host mechanics

Get the absolute path from `cli:gear`. Read only the current host's section.
Run one plain Gear command per command tool call. A literal `cd` path can precede Gear.
Use public Gear commands to inspect coordination.

### Claude Code

Use `--host claude` for Claude commands.
Use Agent and SendMessage for native roles. Run waits through Bash. Main runs the heartbeat for its own seat through Bash.
A native sub-agent runs no heartbeat and starts no background task.
Follow Gear's printed poll duration, timeout, and foreground or background instruction.
Use the long foreground wait for eligible interactive main sessions and native seats.
For streamed or unknown main sessions, use the background wait.
With eligible cache and capacity evidence, natives end after two consecutive empty waits.
Otherwise, end idle turns and let main resume the saved owner.
Collect the current poll result before another poll, including an acknowledgement.
Call ListAgents when Gear requests a status check. If unavailable, check completion notifications.
Wait for running agents. If an agent ended or the full list omits it, use SendMessage with its saved ID.
Install missing `cli@bootgear` through the host.

### Codex

Use `--host codex` for Codex commands.
Use clean `spawn_agent` roles and host messaging. Keep advisor terminals visible.
Give each agent only its own full join command. Check completion notifications for unmatched task paths.
Run each Gear coordination command directly through native command tools.
Use native completion notifications and collect each completed result once.
Never use persistent JavaScript `functions.exec` loops to run, monitor, or restart coordination commands.
Follow the printed Codex wait instructions. Keep the same poll when input arrives; collect its result before another poll.
Main runs the heartbeat for its own seat. A native sub-agent runs none and starts no background task.
Run native polls without a wait.
Resume an ended participant from the seat table with host messaging to its agent ID.
Install missing plugins with `codex plugin add cli@bootgear` or `codex plugin add advisor@bootgear`.
A fresh approval in a headless role makes that role unavailable.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `bootgear_worker_start` with the role, independent task, and assigned `provider/model` and effort.
Use `bootgear_worker_status` and `bootgear_worker_wait` with the worker ID. A timeout leaves the worker active.
Use `bootgear_worker_followup` for another task. Use `bootgear_worker_resume` after reload.
Use `bootgear_worker_abort` only for an authorized cancellation.
Use a saved Pi profile. Give each worker its own seat invitation. Keep the parent coordination root.
Read-only workers use `bootgear_gear` with an argument array for coordination, Converge and ledger commands.
Answer a worker through `bootgear_worker_answer` with its original worker ID and question ID.
Pass the batch object as `input` for `act --input -`. Workers poll without a wait.
The Pi extension runs the main heartbeat and waiting poll. Do not start duplicate waits.
Handle every returned message. Use one foreground `poll --ack` with the exact returned `message_id` value.
For a full status refresh omit the worker ID. A completed worker turn can leave review work open.
Read-only workers pass ["cli","coordination","poll"] to bootgear_gear. Gear supplies the executable and host.
Set a requested concurrency limit with bootgear_worker_limit before starting workers. Keep listener terminals visible.
