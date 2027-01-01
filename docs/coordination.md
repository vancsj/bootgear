# Coordination

The coordination store lets one main session share work with other participants.
The `cli` plugin owns the store. Engine, Converge and Advisor use it.

## Store

- Each shared host ID has one store. The shared host ID is the host session ID.
- The default root is `~/.bootgear/coordination`. `BOOTGEAR_COORDINATION_DIR` overrides it.
- The store is the directory `<root>/<shared host ID>`. An external participant gets a link under its own host ID.
- The index `store.json` is small. It holds seats, request keys, ID counters, the active slate, the stopped map, and record references.
- Records are assignments, deliveries, and slates. A change writes a new revision. A revision never changes.
- Each assignment reference carries its status. Older references require a record read until publication supplies the status.
- Workers load record bodies on demand. Acknowledging a delivery does not set the assignment status.
- Participant evidence is kept apart from the index. Liveness data never changes the index.
- A writer saves new record revisions first. Then it replaces the index in one atomic step. A failed write leaves the old index in place.
- Locks have a bounded wait. A busy store refuses the command.
  The root lock covers init and join. The store lock covers each index change. Each evidence file has its own lock.
  When both locks apply, the store lock comes before the evidence lock.
- Status readers take no store lock. The planner runs outside the store lock. If verified inputs change during planning, discovery, or report publication, poll returns `retry`.
  The requester wait repeats poll while time remains. Stable-input failures keep their diagnostics.
- Waiting polls check the index, active slate and participant evidence every quarter second. They check queued input when available.
  They repeat the full check on change, on retry or at the deadline.
  They also check every second with an active planner and every three seconds otherwise.

## Seats and participants

- A seat has a role, an invitation or an occupant, a generation, and an optional mechanism: `advisor` or `native_subagent`.
  Init creates the `main` seat. Nobody can replace or release it.
- A participant is a host, a shared host ID, and a participant ID.
  A native participant shares the host ID of main and has its own participant ID.
  An advisor is a separate session with its own host ID.
- A seat is reserved, occupied, then released or replaced. The generation rises on each join, release, and replace.
  Evidence of an older generation never marks a new occupant live.
- One participant holds one seat in a store. An `advisor` seat needs an external session.
  A `native_subagent` seat needs a native participant. A participant on an active slate cannot change seats.
- Release removes the occupant. Replace gives the seat a new invitation.
  Both keep the unfinished assignments and unread deliveries on the seat.
  Replace of an occupied seat needs a known status that is not live and is past the restart grace.
  An empty seat needs no check.
- A released, replaced, or idle-exited participant gets `stopped` from its next command.
- A linked advisor stops itself on poll when two conditions hold. Main is inactive past the restart grace. The advisor has no open assignment.

## Assignments, deliveries, and slates

- An assignment is tracked work. The executor seat does it. The receiver seat gets the result.
  A poll creates it when it admits a planner batch. Converge `act` admits it through the same poll.
  Codex main can also assign an outer writer task.
- A delivery goes to a seat. Its kind is assignment, message, blocked, or result.
  The recipient acknowledges its own deliveries. An acknowledgement never closes an assignment.
- Poll returns unread messages, blocked reports, and results first. Then it returns unread assignments, then open work.
- Discovery returns `state`, `ready` and `dependencies` from one snapshot. Gear caches them together.
  A `working` slate can have no ready actions. A `done` slate must have none.
  Once deliveries and assignments clear, `done` wakes main for final checks. Participant polls keep their usual behavior.
- A slate record names a planner, keeps the workflow events, and maps participants to seats.
  One slate is active at a time. Main opens, finishes, or aborts it. Finish needs all assignments of the slate closed.
  Abort cancels its open assignments and acknowledges deliveries linked to its assignments.
  It records incomplete coverage and frees the active slot.
  Converge keeps its claim ledger for each slate in the store. The slate record does not hold it.
- The planner decides what work exists. The store checks each plan, authorizes seats, and records the result.
  A plan is a batch, an advisor launch, or a completion workflow.
  An advisor launch is the only path that starts an advisor. Main runs it.
  The planner exits 0 with the plan on stdout. Exit code 3 is a domain refusal: stderr holds the refusal text, and the caller sees it without a failure prefix. Any other non-zero code is a planner failure.

| Object | Created by | Changed by |
|---|---|---|
| Seat | main: init, reserve | main: replace, release. The joiner: join |
| Assignment | poll that admits a plan, or main's writer task | executor completes work. Main aborts a slate or cancels a writer task |
| Delivery | send, blocked, complete, Converge `act`, admitted plan | recipient: acknowledgement. Main: slate abort for linked work |
| Slate | main: Converge init | executor: Converge `act` and `complete` add events. Main: finish, abort |

## Native waits and capacity

Codex main and advisors use the full poll interval. Native Codex workers use its whole minutes.
One tool call collects the command output and exit status. Each full empty interval returns control to the model.
Eleven consecutive empty intervals end the turn. A delivery resets the count for the current generation.
Claude native waits depend on cache and capacity evidence. Pi manages its own workers.

The smaller known limit from the active slate and Codex main bounds the native pool.
Waiting and unknown owners occupy places. Issued native invitations and pending joins reserve places.
Advisors and staged requests occupy none. External advisor reservations carry their mechanism before launch.
When a limit falls, issued workers can join vacant places in turn.
An idle worker yields at full capacity. Without a known limit, host admission can reveal pressure.
Main can request one idle poll to yield. The signal expires with that poll's lease.
Work takes priority. A turn end keeps the binding for recovery. Slate closure stops only its native roster.

## Codex writers

Main assigns each implementation or spec task to a native writer outside the review roster.
The writer and task key identify one assignment. Acknowledgement retains the work until completion or explicit cancellation.
A blocked assignment pauses during revision review. Main approves resumption against the same assignment ID.
Saved pages remain readable. Only the current open task can direct work while it has approval.
Cancellation retires the linked approval. Other unread mail waits for the next writer on that seat.
Only completion delivers the matching handback. A retained writer alone creates no reply obligation.
An idle writer after handback leaves Engine's unfinished-run reminder active.
Final release matches the invitation or the unissued generation. Cancellation also matches the open assignment ID.

## Liveness

Each participant has two separate properties. Readers derive them from evidence.
Liveness is `live`, `not-live`, or `unknown`. Activeness is `active`, `inactive`, or `unknown`.

A participant is active when any of these holds:

- A native child started, resumed, used a tool or ran a model request within 15 minutes and has not stopped.
- A main or advisor tool or model request is in flight since the last Stop.
- Main or advisor activity follows the last Stop within 120 seconds.
- A poll lease is fresh.
- Native status was `running` within 15 minutes and no later stop supersedes it.

A participant is live when its heartbeat is fresh or when it is active. A heartbeat proves liveness only.
Gear reports `unknown` when it lacks reliable evidence.

- Evidence is missing or unreadable.
- A binding changed during the read.
- A native status check has no answer.
- An open child has no current activity evidence.
- The seat has no participant.

Unknown never means dead. Replace refuses an occupied seat with unknown status.
- A heartbeat that ends its wait, or a restart request, sets a restart marker. Replace refuses the seat during the restart grace.
- Evidence comes from the heartbeat, the poll lease, hook activity, and native status.
  Hook events from a child map to that child. Heartbeats and empty polls do not count as activity.
  Work returned by a native poll renews an open turn.
  The hook reads native status from the agent-list tool call of main. It uses the query start time.
  Stop clears outstanding requests. Late completions cannot reopen a stopped turn.
- Main requests native status for an unknown owner with pending work, including ready actions before assignment.
  The report names ListAgents, collaboration.list_agents or bootgear_worker_status.
  An inconclusive check has a 300-second retry interval. A partial list cannot authorize replacement.
  Codex links the task path from a spawn result to the invitation in its join command.
  An unmatched path cannot prove absence. Main checks completion notifications when status is unavailable.
  Main can resume a confirmed inactive or absent owner. Confirmed loss and failed resume allow release and reservation.
  A waiting poll reports changed unknown or refresh states immediately. Repeated states wait for work or timeout.
- Main can receive `main-work`, `blocked`, `unknown`, `native-status-refresh`, `unavailable`, `done` or `idle`.
  A live advisor with a poll age below the heartbeat TTL gets no resume advice.
  Other inactive owners of open work are `blocked` when their status is known. Otherwise they are `unknown`.
  Each reported row has a recovery line.

## Hooks

The `coordination-hook` handler runs on all hosts for tool, subagent, prompt, and stop events.
Claude also sends tool failures. Codex also sends model requests. The handler has three duties.

- Record evidence. Each event updates the evidence of its participant.
- Bind the caller. A Gear coordination command in a Bash call has no caller identity from the host.
  The hook rewrites the command to carry the participant ID of the event.
  A command without this binding refuses, so a chain, pipe, or redirect cannot act as a participant.
  The hook denies main-only verbs for a native participant. It denies a `join` that uses shell substitution.
- Guard main. While coordination is active, main gets a reminder after tool use, on prompt submit, and on Stop.
  The reminder appears when main has no fresh poll or its report shows open work.
  At `done`, main follows the final checks without another waiting poll. New work restores the poll requirement.
  Stop with a reminder is blocked once. An idle main is never blocked. The guard takes no store lock.

The `advisor` hook keeps a linked advisor listening. It blocks Stop until the advisor polls.
It also reminds a paired session to poll after compaction and to restart its heartbeat.

## Verbs

Callers run `<gear> --host <host> cli coordination <verb>`.

| Verb | Who may run it |
|---|---|
| `init`, `reserve`, `replace`, `release` | main |
| `join` | a session or native participant that holds the invitation |
| `heartbeat` | a seated participant. Main and advisors run it. |
| `poll` | a seated participant |
| `capacity`, writer controls | Codex main |
| `send` | a seated participant, to another existing seat |
| `complete` | the executor seat of the assignment |
| `blocked` | a seated participant that is not main |

Converge `act` is the work command. Its executor runs it. One call sends all actions of an assignment, completes it, and returns the next work. Every other Converge verb belongs to main.
