# Impl loop

Use at the `impl` node of a ticket-to-PR run. Keep the sole spec author assigned by `execute`.
The impl agent builds the code and reports spec problems to main. Main keeps one task folder and one seat.

## Start

At each entry into `impl`, do these steps in order.

1. Initialize the coordination store once. Reserve the seat `impl` with the host's writer procedure and reuse it on re-entry.
2. Dispatch the task on that seat with the settled `impl` profile. Require the invariant lock before edits.
   Use the Worker brief section below for the assignment. On resume, name the new work and changed inputs.
3. Lock the invariants when no lock exists. They are the text under `## Goal`, `## Acceptance checks`, and `## Contracts` of `requirements.md`.
   When a lock exists, run the check command. Do not lock again at entry. Follow Invariant change if the check fails.
   Lock again only after the user approves a change in Invariant change.
4. Keep exactly one printed waiting poll active.
   Read every page. Use one `poll --ack` with the exact returned `message_id` value. Handle any work it returns.

```text
<gear> --host <host> spec spec-feedback invariants lock --task-folder <task-folder>
<gear> --host <host> spec spec-feedback invariants check --task-folder <task-folder>
```

## Worker brief

Give the worker these inputs and the doubt and stop rules below.

- The seat name and the `join` command from the invitation. The agent runs `join` in a separate command call.
- The principles and standards files, the settlement principles, and the task folder with `requirements.md`, `design.md`, and `task.md`.
- Read all assigned inputs in full when new or after context compaction. Otherwise read only new or changed files in full.
- The choice for each feature: test-code driven or e2e driven work. The agent may mix both in one session.
- The report commands. `send main "<doubt>"` reports a doubt. `blocked "<code>: <statement>; evidence <paths>"` reports a stop.

### Doubts and stops

A doubt is a concern about a spec statement with no raw evidence. The agent sends it to main and continues.

A stop needs raw evidence in files and one stop code. The agent sends `blocked` and ends its turn.

| Code | Meaning |
|---|---|
| S1 | Evidence contradicts a spec statement the task relies on. |
| S2 | Two spec statements, or a spec statement and an acceptance check, cannot both hold. |
| S3 | The task names a file, command, or boundary that does not exist. |
| S4 | Two or more implementations meet the spec and differ at a boundary the requirements name. |

## Triage

Read each doubt. File no observation for a doubt.
For a stop, read the evidence files yourself. Confirm a stop only when the evidence supports its code.

- Confirmed: file a blocking observation, then revise the spec.
- Not confirmed: send a one-line reply to the seat. File nothing. Resume the agent.

Record each stop, its outcome, and the revision number as a `solo` decision.
Record a non-blocking mismatch as a `follow-up [impl]` todo. Keep the agent running.

## Blocking observation

File the observation before you revise the spec. Use a unique ID and the raw evidence paths.

```text
<gear> --host <host> spec spec-feedback file --task-folder <task-folder> --id <id> --evidence-path <raw-file>
```

Have the assigned author revise the spec. Review the revision delta with `converge:converge`. The independent finder writes checks that name the observation ID.
Use `stage: spec` for that review. Include the raw observations in `finder_paths` and name the checks destination.
Settle each choice at or above `debate_threshold` through `resolve`, then `debate` if `resolve` escalates it.

Then close the observation. Use `reviewed` when the revision is in the spec. Use `deferred` with a todo reference. Use `rejected` with a one-line reason.

```text
<gear> --host <host> spec spec-feedback close --task-folder <task-folder> --id <id> --disposition <reviewed|deferred|rejected> --evidence-ref <ref> --slate <slate> --converge-dir <dir> --checks <file>
```

After the close, use the host procedure to resume the agent with the new revision number.

## Invariant change

A revision that changes the invariant text needs the user's decision. Ask once with the user-question tool.
This question is allowed under `no_further_questions`.
Record the answer as a decision. After approval, run the lock command again. Without approval, have the same author restore the text.
Run the check command to compare the text with the lock.

```text
<gear> --host <host> spec spec-feedback invariants check --task-folder <task-folder>
```

## Observation limit

One run files at most 5 blocking observations. The sixth `file` call is refused.
After the fifth observation, handle a further confirmed stop as follows.

1. File nothing. Record the stop as a `solo` decision.
2. Write the raw evidence as observations for the intake check.
3. Leave `impl` for `spec-review` with the leave arguments that `state current` prints.

## Exit

Keep open `follow-up [impl]` todos outside the reviewed spec.
Run the exit gate. Close each open observation it reports.

```text
<gear> --host <host> spec spec-feedback impl-gate --task-folder <task-folder>
```

## Host mechanics

### Claude Code

Reserve with `cli coordination reserve impl impl`. Start through Agent. Resume through SendMessage to the saved agent ID.

### Codex

Use [Codex writers](codex-writers.md) for each dispatch, stop and release. Include the worker brief in the task.
Keep a confirmed stop paused through revision review, observation closure and required approvals.

### Pi

Reserve with `cli coordination reserve impl impl`.
Use `bootgear_worker_start` with role `impl`. Send more work through `bootgear_worker_followup`.
Use `bootgear_worker_resume` with the same worker ID after a reload.
The Pi extension runs the main waiting poll with its own wait. Do not start duplicate waits.
