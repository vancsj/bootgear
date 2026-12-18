# Converge

Converge checks factual claims through independent finding, refutation, and evaluation.
It records evidence and verdicts in a slate and computes which findings meet the cutoff.

Get Gear through the CLI plugin. Initialize one coordination store per shared host.
Open a slate with `gear converge converge init`, a `--mode` (`finding`, `claim`, or `both`), and the applicable lenses and angles.
Give the returned invitations to their assigned participants.
Only the Converge planner creates tracked assignments. Main sends messages for other communication.
Each participant joins once and polls the store. It sends all actions of an assignment in one `act` call. That call completes the assignment.
Poll returns communication before assignments. Acknowledgement marks delivery; completion closes work.
Completing a gap-hunt assignment records `gap-hunt-done`. `last: true` in an action closes a fresh-eye batch.

Main reads results through the same poll command. Main renders the slate and runs its gate.
Main then closes the slate with `gear converge converge finish`. It needs phase `done`.
Main can abort an unfinished slate with a reason. Its coverage stays incomplete.
A later review opens a new slate in the same store.
Use `init --corrects` and `--correction-reason` for a recorded mistake. Keep the source mode and lenses.
The new review uses independent checks and leaves the source evidence unchanged.

The [Converge skill](skills/converge/SKILL.md) describes the role rules and handback.
