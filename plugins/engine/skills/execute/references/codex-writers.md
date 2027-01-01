# Codex writers

Main initializes coordination once. Use `<gear> --host codex cli coordination` before each command below.
Use `cli:gear` for Codex admission before each launch or resume. Keep the saved role and profile.
Use `impl` for implementation and repairs. Use `spec-author` for the assigned spec author.

## Assign work

1. Reserve each writer once with `reserve <seat> <seat> --writer`.
   Save the invitation privately. For a staged writer, retain its generation and retry reservation after capacity returns.
   Wait for an invitation before sending a task or starting a writer.
2. Before the first spawn and each later task, run `send --task-key=<key> -- <seat> "<task>"`.
   Use a stable run and task key. Reuse that key only for an identical retry.
   Include the goal, inputs, permissions, checks, changed inputs and expected handback, or reference an immutable private task file.
   For implementation, name the current spec, invariant lock and revision record.
3. Give a new writer only its role, limits, private `join <invitation>` command and the worker instructions below.
   Run `launched <invitation>` after successful spawn. Match the joined writer to its saved ID.
   A running writer receives tasks through its poll. Resume a confirmed ended writer by saved ID to poll.
   After failed resume, follow Gear's replacement checks. Save the replacement invitation and update the ID after join.
4. Collect the matching assignment result through main's current poll. Keep only one waiting poll active.
   Read all pages before acknowledging the exact delivery IDs. Handle any work returned by acknowledgement.
   Messages and stop reports leave the task open. Keep each writer through reviews that can require more work.

## Worker instructions

Run the join command separately. Poll immediately. Start work only on the assigned task.
Read all assigned inputs when new, after replacement or after compaction. On resume, reread the spec and revision record.
For long commands, set a long `exec` yield and loop on `write_stdin` within that call until the command finishes.
Report doubts through `send main`. Report a stop through `blocked` and end the turn.
Return the full handback or its private file reference with `complete <assignment-id> "<handback>"`.
Follow Gear's printed wait or turn end. Never start a second poll.

## Resume or finish

For a rejected stop, give the reason. For a confirmed stop, wait for approval and observation closure.
Use `send --resume-task=<assignment-id> -- <seat> "<decision and revision>"` before waking the same writer.
Keep the original task. Save required changes in its referenced sources.

At last use, including early failure, cancellation and terminal exit, run `release <seat> --finish-writer <invitation>`.
For a staged request use `release <seat> --staged-generation <generation>`.
For an authorized cancellation of open work, add `--cancel <assignment-id>`.
These commands withdraw launch authority. They grant no permission to interrupt a running agent.
