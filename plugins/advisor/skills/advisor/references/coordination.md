# Persistent advice

Get Gear through `cli:gear`. Use its command help for the coordination interface.
Run each bare verb in this doc with this prefix.

```text
<gear> --host <host> cli coordination <verb>
```

## Request

Initialize the store and reserve the advisor seat.
Only the Converge planner creates tracked assignments. Main uses `send` for messages.
Use the approved launcher and give it the verbatim seat invitation and complete matching join command when known.

Start the background heartbeat. Keep exactly one printed requester waiting poll active during coordinated work.
Collect the current tool wait before another poll. Handle every returned message before assignments.
Use one `poll --ack` with the exact returned `message_id` value. Acknowledgement does not complete work.
Use `complete aN` to close an assignment without Converge work. The owner can repeat an acknowledgement.
Main messages include context and whether action is needed.
Keep shared seats until the owning workflow ends. To stop an advisor, release its seat.
The seat keeps open assignments and unread messages.

## Listen

First run the complete join command with this listener's `cli:gear` path, host and verbatim invitation.
Follow the printed waiting poll. Poll again after an empty result or a `retry` result.
Poll returns all unread messages before assignments. Acknowledge them once with the exact returned `message_id` value.
Resume open work after an interruption. Acknowledgement does not close an assignment.
Close work with the command that poll prints. Include your reply in that call. It returns your next work.
Converge work closes with `act`. Other work keeps `complete aN`.
Run the root heartbeat in the background, independent of poll. Restart it when it stops.
Use `send` to ask main a question. Use `blocked` when work cannot proceed.
Never ask the end user in listening mode.
Use `send` for context or reminders. State whether the recipient must act.
After compaction, collect any current tool wait before polling. End the turn when poll returns `stopped`.
Poll returns `stopped` when two conditions hold. Main has had no activity or poll past the restart grace. The advisor has no open work.
A main heartbeat alone does not count as activity.

## Resume

Resume the saved advisor first. Run `replace` only after resume fails.
`replace` refuses a live seat, a seat in restart grace, and a seat with unknown status. Follow the refusal message.
Give the replacement its invitation. The new participant polls for its open work.
Report a missing launcher or host to the requester.

## Claude Code

Follow the printed poll duration, timeout, and foreground or background instruction.
Collect the current poll result before another poll, including an acknowledgement.

## Codex

Run each Gear coordination command directly through native command tools.
Use native completion notifications and collect each completed result once.
Never use persistent JavaScript `functions.exec` loops to run, monitor, or restart coordination commands.
Follow Gear’s printed wait instructions. Start the foreground poll and wait up to 300 seconds in one `functions.exec` call.
Skip short checks. On input or timeout, keep the same poll and collect its result before another poll.

## Pi

Use `bash` for Gear. Launch the selected listener with its invitation. Keep its terminal visible.
The Pi extension runs the main waiting poll with its own wait. Do not start duplicate waits.
