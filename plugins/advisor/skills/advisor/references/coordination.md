# Persistent advice

Get Gear through `cli:gear`. Use its command help for the coordination interface.
Run each bare verb in this doc with this prefix.

```text
<gear> --host <host> cli coordination <verb>
```

## Request

Initialize the store and reserve the advisor seat.
Only the Converge planner creates tracked assignments. Main uses `send` for messages.
Use the approved launcher and give it the seat invitation.

Start the background heartbeat. Keep exactly one requester `poll --wait 300` active during coordinated work.
After each return, start the next poll. Handle messages before assignments.
Use `poll --ack mN` to acknowledge delivery. Acknowledgement does not complete work.
Use `complete aN` to close an assignment. The owner can repeat an acknowledgement.
Main messages include context and whether action is needed.
Keep shared seats until the owning workflow ends. To stop an advisor, release its seat.
The seat keeps open assignments and unread messages.

## Listen

Use `join <invitation>` to take the seat.
Poll with a wait interval. Poll again after an empty result or after completion.
Poll returns messages before assignments. Acknowledge delivery with its `mN` ID.
Resume open work after an interruption. Acknowledgement does not close an assignment.
Complete work with its `aN` ID and include your reply in that call.
Run the root heartbeat in the background, independent of poll. Restart it when it stops.
Use `send` to ask main a question. Use `blocked` when work cannot proceed.
Never ask the end user in listening mode.
Use `send` for context or reminders. State whether the recipient must act.
Run poll after compaction. End the turn when poll returns `stopped`.
An idle advisor can end its pairing after the requester stays offline past the grace period.

## Resume

Try to resume a stale advisor. If it cannot resume, replace its seat and give the replacement its invitation.
The new participant polls for its open work. Report a missing launcher or host to the requester.

## Codex

Run each Gear coordination command directly through native command tools.
Use native completion notifications and collect each completed result once.
Never use persistent JavaScript `functions.exec` loops to run, monitor, or restart coordination commands.
