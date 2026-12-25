# State machine

Every engine run moves through a state machine: a YAML graph of named nodes and legal edges. The machine lives in the run's [session ledger](session-ledger.md). `task state transition` refuses an illegal move instead of logging it. `--force` with a recorded reason bypasses the workflow gates only. The machine enforces only which moves are legal. The work inside a node is still done by skills (`execute`, `resolve`, `debate`, the domain `spec`/`test`/`review` skills), which call `transition` when they finish.

`plugins/engine/src/engine/state.py` owns the `transition`, `current`, `amend`, `show`, `validate`, and `diagram` commands. `state_rounds.py` owns `rounds`.
`state_machine.py` validates the graph and renders its diagram. `session_ledger.py` handles shared ledger I/O.

## Built-in workflows

![The ticket-to-pr workflow with its returns and side steps](../assets/engine-ticket-to-pr.svg)

| Task type | Main path | Returns and side steps |
|---|---|---|
| `ticket-writing` | inspect → ticket → ticket-review → succeeded | ticket-debate; back to ticket |
| `ticket-to-pr` | inspect → spec → spec-review → impl → test-code → e2e-test → review → delivery → succeeded | See the diagram |
| `triage` | inspect → triage → triage-review → succeeded | triage-debate; back to triage |
| `change-review` | inspect → review → succeeded | review-debate, fix; from fix to spec, spec-review and spec-debate for a gap in the spec |
| `design-doc` | inspect → spec → spec-review → succeeded | spec-debate; back to spec |
| `artefact-review` | inspect → criteria → assess → challenge → verify-facts → judge → coverage → report → succeeded | See [artefact-review.md](artefact-review.md) |

Every step can also end the run as `failed`.

## Operations

Try a built-in workflow unchanged first. If removing steps is enough, trim a copy and keep the original `task_type`.
Only if neither fits, write a graph for this run and omit `task_type`.
At sign-off, show the choice and the reason.

Keep the text, operation, skill and gates of each retained step.
Remove skipped steps and their edges, branches, checks and round references.
Reconnect continuing results by name and update their branch and check destinations.
Compare the copy with its source using `task state validate <copy> --preview --against <built-in>`.
When a project replaces the built-in, use that replacement as the source.
This example checks an existing change. The review gate runs before lint.

```yaml
start: audit
nodes:
  audit:
    uses: review
    input: change
    next: {pass: succeeded, choice: choose}
    exit_checks:
      pass: {argv: [npm, run, lint]}
  choose: {uses: decide, max_visits: 3, next: {done: audit}}
```

`start` inserts clarification and both terminals. Each result maps to a destination.
Choose `clarify`, `inspect`, `author`, `test`, `review`, `decide`, `fix` or `deliver`.
A plain step needs only `do`, `leave` and `next`. An operation grants no permission.

| Operation and input | Default checks or requirements |
|---|---|
| author design | Both done and inline check for absence of task.md. Supply work_dir and spec_skill. |
| author spec, review spec | Inline and pass use the feedback gate. The author needs spec_skill. |
| author implementation | Done runs impl-gate. Gap runs intake with --store-limit-reached. |
| fix change | Gap and missing run intake for spec-review and spec respectively. |
| review change, design, ticket, document or evidence | Pass runs the Converge gate. Change requires review_skill. |
| author diagnosis, review diagnosis | Supply triage_cutoff. Author needs test_skill. Review checks the report and returns to revise on refusal. |
| author ticket | Only this operation can write the owned ticket. |
| test | Supply test_skill. Use change or reproduction as input. |
| artefact.<stage> | Each pass checks the corresponding formal review record. Supply artefact_review. |

Supply task_folder for change, implementation, spec and formal review inputs.
Use `rounds: {limit: 2, since: build, exits: [revise, choice], on_refuse: cap}` on a review.
Define the named exits and the counting node. The cap uses done at the limit and retry below it.

The result name selects the default gate. For example, a review uses `pass` for the Converge gate.
Use `exit_checks` for extra commands. Give each command its own optional `on_refuse`.
Steps with node-level command additions or replacements run checks in the caller's directory and environment.
In a complete graph, put destination checks under `reminder.exit_checks`.
Use `replace_checks: {pass: [[check, --strict]]}` to replace the defaults or `{pass: []}` to remove them.
An empty argv is invalid. A forced transition skips the whole group and its fallbacks.

Run `task state validate flow.yaml --preview`. For a copy, add `--against original.yaml`.
Check the commands, argument sources, side effects and routes. A notice never blocks execution.
Code and design edits need independent review of that input before delivery or success.
The fixed inline patch routes and round caps still apply. A document without review gets a warning.
For an explicit exception, set a nonempty `review_reason` on the graph. The saved graph retains it.

After approval, put the definition in the settlement's literal `state_machine` block.
Init stores the expanded graph. Recall and transitions use the stored version.
An amendment compares against the active version and preserves the current gate.

### Optional test records

```yaml
start: run
nodes:
  run:
    uses: test
    input: change
    test_record: true
    test_commands: [[npm, test], [npm, run, lint]]
    next: {pass: succeeded}
```

The example requires both commands in the same working directory.
Each pass or no_suite exit runs `task test gate --expect passed`.
With no `test_commands` list, all commands attempted on this visit count. At least one must run.
A retry supersedes the previous result for that command as soon as it starts.
A new program that cannot start adds no suite. A failed retry invalidates its earlier result.
The runner uses the caller's environment. It has no default time limit.
Set `ENGINE_LEAVE_CHECK_TIMEOUT` in seconds to limit both tests and checks. Leave checks default to 120 seconds.
The gate requires completed zero exits, saved output and unchanged files in the working directory.
In Git it checks tracked and non-ignored files. Elsewhere it checks regular files under that directory.
A zero exit cannot establish test coverage.
No fixed workflow enables this option. Force skips the gate without recording success.

## Complete graph schema

```yaml
name: example-review
description: a minimal machine with one gated review loop.
nodes:
  clarify:
    next: [review]
  review:
    reminder:                          # optional
      do: "Review the change with review."
      leave: "`converge gate` exited 0 for this review's slate."
      exit_checks:
        succeeded:
          argv: [converge, gate, "{slate}", --dir, "{converge_dir}"]
      branches:
        fix: "An accepted finding requires a correction."
        succeeded: "The review is clean."
    next: [fix, succeeded]
  fix:
    max_visits: 3                      # optional
    reminder:
      do: "Apply the accepted findings."
    next: [review]
  succeeded:
    terminal: true
  failed:
    terminal: true
```

Each node may have these fields:

- `next`: the list of legal destinations. Every non-terminal node must have a non-empty list. A terminal node has none.
- `terminal`: a boolean, false by default. Only `succeeded` and `failed` may be terminal, and both must be.
- `max_visits`: a positive integer, allowed only on a non-terminal node. `transition` refuses to enter the node once the run has entered it that many times. Entries are counted from the `## state` log across every machine version, and the start node gets one implicit entry at `init`.
- `reminder`: an optional mapping.
  - `do`: one line saying what to do in the node, naming the skill in its call form.
  - `branches`: one line per destination saying what it means. Its keys must match `next` exactly.
  - `leave`: one line saying what must be true before leaving the node. It turns on the leave gate.
  - `leave_check`: an argv list the engine runs when the node is left. It requires `leave`, and only a node with one exit may use it. Its only braces may be `{name}` placeholders, with `name` matching `[a-z_]+`.
  - `exit_checks`: a mapping from a `next` node to `{argv, on_refuse}` or an ordered list of these checks. It requires `leave`. The engine runs a check only when the run takes that exit, so a node with several exits names each gated exit here. `argv` follows the `leave_check` rules. `on_refuse`, when set, names a `next` node that has no exit check of its own: a non-zero exit moves the run there instead of stopping. Use `leave_check` and `exit_checks` on one node: refused.

Every machine has these fixed nodes. `clarify` is the only start node. `succeeded` and `failed` are the only terminal nodes, and they match the two outcomes of `session close`. There is no shared sub-machine. `spec-debate`, `triage-debate` and `review-debate` are ordinary nodes, and each declares its own exits.

`task state validate <path>` checks a machine against these rules. It also checks three more things:

- Every `next:` target exists.
- Every node is reachable from `clarify`, counting the implicit `failed` edge.
- `succeeded` is reachable.

It also refuses two node names that map to the same Mermaid ID, because `-` and `_` become the same character in a Mermaid ID. `validate` rejects a `reminder.skill` field. When a machine already in a ledger has one, `do` is printed with `Call the <skill> skill.` appended on the same line. `task state diagram <path>` prints `stateDiagram-v2` source for a valid machine only. It labels each edge with its `branches` text.

### The universal failed edge

Every non-terminal node can move to `failed`, even though no `next:` list names it. `validate` counts this edge for reachability, and `transition` always accepts `--to failed` from a non-terminal node. Every other destination, `succeeded` included, must be in the current node's `next:` list. A move to `failed` skips the node's `leave` gate and its checks (`leave_check` and `exit_checks`), so a run can still fail when the condition cannot hold.

## Override tiers

`clarify` resolves the machine once, before it writes the settlement:

1. **Built-in**: `plugins/engine/state-machines/<task_type>.yaml`. There is one for each task type: `ticket-writing`, `ticket-to-pr`, `triage`, `change-review`, `design-doc` and `artefact-review`. The files are `ticket-writing.yaml`, `ticket-to-pr.yaml`, `triage.yaml`, `change-review.yaml`, `design-doc.yaml` and `artefact-review.yaml`. Each starts with `clarify -> inspect`. Exit checks gate the forward exits:

   - Each review node runs `converge gate` on its forward exit.
   - Each `artefact-review` stage runs the `task artefact gate` for that stage.
   - A move from code work back to spec review runs `spec-feedback intake`. A move from spec work to implementation or fix runs `spec-feedback gate`.
   - In `ticket-to-pr`, each exit of `spec-review` toward `spec` or `spec-debate` runs the [round check](#the-round-check) and falls back to `spec-cap`. `impl` leaves for its validation node through `spec-feedback impl-gate`. `impl` leaves for `spec-review` through `spec-feedback intake --store-limit-reached`.
   - `design-doc` leaves `spec` only when no `task.md` exists.

   Every `fix` node, plus `review-debate` in `change-review`, sets `max_visits` so the review and fix loops end.
2. **Project**: `.bootgear/config/state-machine-<task_type>.yaml`. When this file exists, it replaces the built-in machine completely. It is not merged. People own it, and no skill writes it.
3. **Per-run**: `clarify` can adjust the resolved machine for this run. For example, it drops `fix` and the spec nodes from a review of someone else's PR. It validates the result, shows the diagram and every `leave_check` argv for the user to approve, and records the complete machine in the settlement's `state_machine: |` block scalar.

For operation definitions, the retained operations and inputs determine the required skills and default gates.
Renaming a step keeps its operation. For complete graphs without operations, the step names determine skill requirements.
For trimmed and task-specific operations, the reminder names the settled skill even with custom `do` text.

After the settlement is written, the tiers are never resolved again. The run's machine starts as the settlement machine, which is v1. Only `amend` can change it.

## Transition

```text
task state transition --dir <session-dir> --to <node> --reason "<why>" [--confirm-leave] [--leave-arg name=value ...] [--force]
```

`transition` reads the machine in force and `current:` from the ledger. It refuses the move in any of these cases. [Force](#force) lists what `--force` bypasses:

- The ledger is closed.
- The current node is terminal.
- The destination is not a node, or it is neither in `next:` nor `failed`.
- The destination has reached its `max_visits` limit.
- The current node has a `leave`, `--confirm-leave` was not passed, and the destination is not `failed`.
- The exit taken has a check that fails, and that exit has no `on_refuse`.
- The exit taken has `on_refuse`, its check fails, and the `on_refuse` node has reached its `max_visits` limit.

When the exit taken has an `on_refuse` and its check fails, the move goes to that node instead. The log line reads `- <ts> <from> -> <fallback> (<reason>; <first line of the refusal>)`. The output prints the refusal under `REFUSED`.

On success, it makes one atomic write. The write updates `current:` and appends `- <ts> <from> -> <to> (<reason>)` to the `## state` log. When a check ran, the log line ends with `[leave_check exit 0: <argv>]`. A refused move with no `on_refuse` writes nothing.

`transition` does not check that the goal is actually met. When the destination is terminal, it prints a `CONFIRM` line that asks the caller to confirm the goal's matching condition. It then prints the `session close` command as the next step. `session close` refuses to run until `current:` equals the outcome.

### Force

`--force` moves the run past workflow gates. The reason is required. It bypasses these refusals:

- A destination that is not in `next:`.
- A reached `max_visits` limit.
- A missing `--confirm-leave`.
- A `leave_check` or exit check, and its `on_refuse` fallback. The program does not run.
- A terminal current node on an open ledger.

It keeps these checks. The ledger must be open. The destination must be a node of the machine. The settlement and the `--leave-arg` values must be valid.

The log line ends with `[force requested=<node>; bypassed=<controls>]`. The prose and JSON output show the force, the requested node, the reason and the bypassed controls. A forced move grants no artefact permission.

### The leave gate

`leave` is enforced only by the caller's word: `--confirm-leave` is a bare flag. The gate guarantees that the model cannot leave a node for any destination other than `failed` without deliberately asserting that the condition holds. `leave_check` adds a check the engine runs itself:

- Each `{name}` placeholder is filled from exactly one `--leave-arg name=value`. The reserved placeholders `{task_folder}` and `{session_dir}` are the exception. The engine fills `{task_folder}` from the settlement's `task_folder`. It fills `{session_dir}` from the directory of the run's ledger. `transition` refuses `--leave-arg task_folder=...` and `--leave-arg session_dir=...`. `transition` refuses a missing arg, an extra arg, a repeated arg, an empty value, a multi-line value, or a value that starts with `-`. These refusals are skipped for `--to failed`, because the check does not run. `transition` refuses `--leave-arg` when the exit taken has no check.
- Registered Gear commands resolve through `gear.toml` on all hosts. Other commands resolve through `PATH`. The check runs without a shell and with no stdin, in its own process group. Its timeout is 120 s, or the value of `ENGINE_LEAVE_CHECK_TIMEOUT`. On a non-zero exit, the move goes to `on_refuse` when set, else `transition` refuses it. A timeout always refuses. A refusal quotes the last 40 lines of output.
- A passing check never replaces `--confirm-leave`, and `--confirm-leave` never bypasses a failing check.

A `leave_check` is code that the engine runs, so the approval of the check at `clarify` is the point of trust.

### The round check

```text
task state rounds --dir <session-dir> --node <node> --limit <n> [--entry-node <node>] [--at-limit]
```

`rounds` is read-only. It counts the entries into `--node` in the `## state` log after the latest entry into `--entry-node`. Without `--entry-node`, it counts from the run start. The count includes the current visit.

- Exit 0 below the limit. Exit 1 at or over it. Exit 2 for bad input, with grouped problems.
- With `--at-limit`, exit 0 at or over the limit and exit 1 below it.
- The output names the round number on a `ROUND` line.

A machine uses `rounds` as an exit check. A refusal takes the exit's `on_refuse` fallback. In `ticket-to-pr`, the `spec-review` exits use `--node spec-review --limit 2 --entry-node impl`, so each excursion from `impl` has 2 rounds. The `spec-cap` node leaves to `impl` with `--at-limit` and to `spec` without it.

## Amend

```text
task state amend --dir <session-dir> --machine-file <file> --reason "<why>"
```

The settlement is write-once, so a machine that changes mid-run is appended as a new version. `amend` exits at once on a closed ledger. Otherwise it collects every problem and names them in one refusal:

- The current node is terminal.
- The reason is blank, spans more than one line, or contains ` -> `.
- The new machine file fails the full `validate` rules.

Only when the new machine is valid does it also refuse these:

- The current node is missing from the new machine.
- The new machine is identical to the machine in force.
- The new machine changes the current node's `leave`, `leave_check` or `exit_checks`.
- No `next:` path leads from the current node to `succeeded`.

On success, it makes one atomic write:

- It appends `- v<N> <ts> at <node> (<reason>)` to `## machines`, followed by the machine as YAML indented two spaces.
- It appends a decision: `[solo] AMENDMENT state_machine: v<N-1> -> v<N> (added: ...; removed: ...; ...), <reason>`.

The machine in force is the newest `## machines` entry. When there is none, it is the settlement machine. `record-decision` refuses a hand-written `AMENDMENT state_machine`. `task state show` prints the machine in force and its version, and it is the starting point for the next edit.

## How reminders reach the model

- **On entry**: `transition` and `amend` print the node's `do`, `branches`, `leave`, `leave_check` and `exit_checks`. In JSON mode, `do` is returned as `next`.
- **On demand**: `task state current` prints the current node and its full reminder from disk.
  - A node with no reminder prints `no reminder: work toward goal`.
  - A terminal node prints `terminal: close the ledger` and the close command.
  - At each iteration and after a compaction, `execute` uses the `recall` skill, which runs `session recall` and `state show`. It then runs `state current`, so a node's `do` is not lost when the context is compacted.
- **Hooks** in `plugins/engine/hooks/` (see [engine.md](engine.md#hooks)):
  - `SessionStart` adds the goal, the merged principles and the standards to the context of an open run. After a compaction, it also tells the model to run `recall`.
  - `Stop` tells the model to run `recall` before it ends a turn during an open run.
  - `PostToolUse` nudges the model when `## state` has recorded no transition for a while. It measures time from the last log line or from `started:`, never from file timestamps, because every ledger write changes those.
  - `PreToolUse` on the user-question tool denies a first question when the settlement sets `no_further_questions`.
  - `PreCompact` and `PostCompact` only observe.
  - Each hook finds the ledger by the host `session_id`. A run with a custom `--dir` registers in `~/.bootgear/session/.active/<session_id>.json`, so hooks still find it.
