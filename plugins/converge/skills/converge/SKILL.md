---
name: converge
description: Verify the assertions of an artifact, its findings, or both through independent finding, attack, and cutting. Use for artifact review, to check what an artifact states, or for factual disputes.
---

## Inputs and outcomes

Take the artifact, mode, lenses, find-angle paths, principles, standards, and optional config.
In Engine, take the settlement. The caller can select one refuter, turn off the gap hunt, or supply gap-hunt inputs.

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

### Open the review

Get Gear from `cli:gear`. Use `<gear> --host <host> cli coordination` for the store, seats and messages.
Use `<gear> --host <host> converge converge` for the slate.
Initialize the store once. Use `poll` to resume an active slate.
For each new visit, run Converge `init` with the selected mode, lenses and angles.
Pass the current Engine settlement or approved standalone launcher settings with `--settlement`.
Before standalone approval, show effective worker counts, launchers and any resolved finder profiles for both stages.
Keep the approved settings with the task.
Use the approved task `converge.yaml` with `--config` on every visit and retry. Report advisor gaps.
Use `finding` for defects, `claim` for assertions alone and `both` for defects and assertions.
Supply lenses except in claim mode. Gear adds the reserved `claims` lens.
Use a finding lens for product checks. Bind the original request with `--request-file FILE` or `--request TEXT`.
Pass `--no-gap-hunt` only when the caller disables it. One refuter still permits a gap hunt.

### Supply inputs

For coordinated reviews, pass the primary file with `--artifact` and a YAML scope file with `--advisor-brief`.
Use the caller's stage and lists of files and limits. Omit empty lists.

- `stage` selects `spec`, `code`, `artefact` or `generic`.
- `paths` lists shared source files, confirmed amendments, applicable host and project rules, standards and settlement principles.
- `finder_paths` lists additional finder inputs. Keep the scope file itself private.
- `filing_paths` lists evidence for both the finder and the gap hunter.
- `limits` lists permissions and scope boundaries. Preserve source, artefact and production write limits.

Resolve relative paths from the scope file. List each file once. Keep the request separate.
Include the latest test command and one actual result line in `limits`, even for a narrow check.
Keep commands separate. Omit exit codes and record paths. Use `none recorded` when absent.
Refresh changed evidence at each handoff. Do not repeat the request, skill text or role instructions.
Name changed files in follow-ups. Have returning participants reuse unchanged files from context.
New participants and participants after context compaction read all assigned inputs in full.
Each participant searches and reads sources independently for each claim and may reopen cited passages.
Keep author hypotheses and other roles’ reasoning private. Permit assigned records, action files and memory-ledger use.

For standalone work without coordination, give each worker its own stage goal first.
Use only its applicable sections from the following references.

- For finding and assertions, use [finder.md](references/finder.md). Give order and inventory only to the assigned writer.
- For fixed and fresh checks, use [refuter.md](references/refuter.md). Give inventory comparison only to r1.
- For missed faults, use [gap-hunter.md](references/gap-hunter.md).
- For ratings, use [cutter.md](references/cutter.md).

### Launch and resume

Forward Gear’s printed native `prompt` unchanged. Append its private `join_command` as the first command to run.
Use the same process for staged launches, replacements and optional native fallback.
Follow assigned profiles. On Codex and Pi use the strongest model for the cutter. Never select a smaller cutter than main.
Explicit user profiles win.
Use `advisor:advisor` for advisor seats. Follow the approved launcher from requester `poll`.
After each successful native or advisor launch, report the current invitation through Gear with `cli coordination launched <invitation>`.
Start each invitation once, with the launcher of its seat. The configured count is the maximum number of advisor seats.
Keep advisor seats for later visits. Release them when the review ends.
If a participant disconnects, try to resume it before replacing its stale seat.
Use the new invitation to give the replacement the same seat.

Record each seat, agent ID and invitation at launch. Resume only a known owner whose join matches that seat.
If identity differs, use the seat invitation with a fresh participant.
Only the planner assigns work. Use `send` for messages.
Keep main’s heartbeat independent of its waiting poll. Restart it when it returns.

### Coordinate the review

- Main keeps exactly one printed waiting poll active during coordinated work.
- Collect the current tool wait before another poll, including an acknowledgement.
  Acknowledge the exact returned `message_id` value once. Handle every message, then restart unless main receives `done`.
- Waiting workers count against capacity. Follow the printed recovery for blocked work, unread messages and retries.
- Resume each confirmed inactive owner from the seat table. Try resume before replacement. Keep its seat and independent role.
- Follow native status refresh requests. Report failed tools with their diagnostics and follow the printed recovery step.
- Keep advisor listeners and their heartbeats active until Gear stops their pairing.
- Read liveness and activeness as separate values. A fresh heartbeat proves liveness only.
- Active also means live. A live but inactive owner with open work blocks main Stop.
- If status stays unknown after one refresh, pause only dependent work. Keep other work moving.

### Finish

Complete main’s cutoff through the printed action. Inspect current claims with `status`. Use `status --claim <id>` for one claim.
At `done`, check `converged`, the gate and the render. Use `render --full` for the handback. Include disputed claims.
Check the requirement inventory and independent comparison before normal completion.
Use `review-check --show` for details. For large tables add `--offset 0 --json`. Restart if `source_seq` changes.
Return missing quotes to the writer. Keep missing checks open.
If a missing quote needs a new finding after filing closes, abort and preserve the incomplete slate.
Start a fresh slate on the same sources with that quote in scope.
Preserve unchecked quotes and diagnostics in every handback.
Only a person can override coverage with `finish --force --reason`. Disclose all gaps.
Keep agent rules in run records and delivery duties in the final run check.
Use the OPEN summary or full JSON to check open IDs.
Keep status separate from cutoff. Preserve verified fixes. Keep failed rows linked to their findings, including follow-ups.
Route rare wrong-output follow-ups before choices or repairs. Never start another pass for such a follow-up alone.
Report assertions separately. Include refuting attacks for refuted or disputed assertions.
Before finishing, save any observation checks the finder sends as JSON unchanged at the caller’s checks destination.
The caller tests applied fix-now patches and obtains independent patch review. Record fix checks.
After a failed check, the caller reverts within permissions.
Finish after the gate and handback. Keep run decisions and todos with the task.
Record reusable facts through `memory-ledger:ledger`.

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
Keep other seats’ evidence, attacks and ratings from the gap hunter.
Never give a refuter its own claim. Use trusted agents if CLI role checks alone provide insufficient identity assurance.
Keep facts in Converge and remedy choices with the caller.
Keep production changes, outward sends, irreversible actions, goal approval, and mutation permissions out of deputy.
Keep the settled seat mechanism when you replace a participant. Keep all other write limits for read-only roles.

## Fallbacks

For an optional launch failure, run `fallback` with the affected seat and its diagnostic.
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
Use Agent and SendMessage for native roles. Run main’s heartbeat and waits through Bash.
Follow Gear’s printed wait instructions. Collect each result once.
Call ListAgents when Gear requests a status check. If unavailable, check completion notifications.
Wait for running agents. If an agent ended or the full list omits it, use SendMessage with its saved ID.
Install missing `cli@bootgear` through the host.

### Codex

Use `--host codex` for Codex commands.
Use clean `spawn_agent` roles and host messaging. Keep advisor terminals visible.
Check completion notifications for unmatched task paths.
Run each Gear coordination command directly through native command tools.
Use native completion notifications and collect each completed result once.
Never use persistent JavaScript `functions.exec` loops to run, monitor, or restart coordination commands.
Follow Gear’s printed wait instructions. Start the foreground poll and wait up to 300 seconds in one `functions.exec` call.
Skip short checks. On input or timeout, keep the same poll and collect its result before another poll.
Main runs its heartbeat. Resume an ended owner with its saved agent ID.
Install missing plugins with `codex plugin add cli@bootgear` or `codex plugin add advisor@bootgear`.
Treat a headless role that requires fresh approval as unavailable.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `bootgear_worker_start` with the role, independent task, and assigned `provider/model` and effort.
Use `bootgear_worker_status` and `bootgear_worker_wait` with the worker ID. A timeout leaves the worker active.
Use `bootgear_worker_followup` for another task. Use `bootgear_worker_resume` after reload.
Use `bootgear_worker_abort` only for an authorized cancellation.
Use a saved profile and keep the parent coordination root.
For a read-only worker, pass the join arguments to `bootgear_gear`. Omit the executable and host.
Answer a worker through `bootgear_worker_answer` with its original worker ID and question ID.
The Pi extension runs the main heartbeat and waiting poll. Do not start duplicate waits.
Handle every returned message. Use one foreground `poll --ack` with the exact returned `message_id` value.
For a full status refresh omit the worker ID. A completed worker turn can leave review work open.
Set a requested concurrency limit with bootgear_worker_limit before starting workers. Keep listener terminals visible.
