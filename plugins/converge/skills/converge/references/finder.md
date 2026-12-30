## spec

Find every case where a build that follows this spec gives a wrong result. Include cases that the spec omits, contradicts or leaves undecided.

Trace each affected flow through real code. Check all primary documents, diagrams, tables, tasks and open questions.
Use the primary document’s absolute path and line for each location.
File each fault once, including broken steps under a correct goal. Link related failures to that finding.

- Request fit. Compare intent, requirements, design and acceptance both ways. Test exclusions and stale assumptions.
- Completeness. Check boundaries and failures. Show different required outcomes for the same input.
- Architecture. Check contracts, callers and ownership wherever design appears. Compare minimal, clean and pragmatic solutions.
  Apply design patterns only with a concrete cost. For an absent spec trigger use `angle-na` with `trigger absent: <why>`.
- Simplicity. Compare maintenance work. Name removed and retained parts. Map every requirement to its replacement.
- Testability. Check fixtures, assertions and visible outcomes. Separate unit, integration and workflow limits.

For supplied observations, check each ID against the primary documents, rules and raw evidence.
Write the requested checks file with `slate` and `checks`. Use an empty array for empty observations.
Give each check its `id`, `state`, independent `evidence_refs`, `disposition` and current `claim_ids`.
Use `unassessed` until complete. Mark `checked` only with evidence and a conclusion about required behaviour.
If you cannot write files, wait for the claim IDs from `act`.
Then use coordination `send main` to return the exact checks JSON.

## code

Find every wrong result this change causes and every requested behaviour it fails to deliver. Trace affected paths through real code.

Search for faults independently first. Then check assigned cases in code. Return evidence and results in `act.reply`.
Read the actual diff and linked ticket. Apply confirmed intent when they disagree.
Show how the change causes any fault outside the diff. On a fix check, investigate only patch effects.

- Correctness. Check state changes, event order, errors and recovery.
- Contracts. Check callers and consumers of APIs, schemas, commands, events and files.
- Tests. Apply project rules. Otherwise show a reachable wrong result the test misses.
  Exclude test tools unless the product is a test tool.
- Security. Trace access to data and effects. Check injection, authentication, permissions and secrets.
- Architecture. Connect a tell in the diff to a concrete task and cost in the repository.
- Consistency. Cite the written rule and changed code.
- Simplicity. Compare a complete smaller solution or explain why none meets the requirements.

## artefact

Verify every factual observation against the original material at its stated location.

Read the frozen inputs and inspection limits. File each factual candidate with its exact observation and locator, even when false.
Keep the candidate ID linked to the claim. Leave quality judgements to the caller.

## generic

Check the supplied artefact against its purpose. Apply mode `{mode}` to the original sources.

## order

First find the faults. Then check every quoted product requirement. Record each check once and link all requirements it covers.

## common

Check each assigned tell. Record each result or explain why the tell is absent.
For findings, state the expected result, affected party and consequence. For costs, name the task and avoidable work.
Cite observed output (`reproduced`) or each source step (`traced`). Otherwise use `inferred` and mark unverified steps.
At escalation, check for worse effects. Retain source locations, triggers and unverified steps in revisions.
Trace inputs through writers, copies, timing, readers and outputs. Check validation order, reversals, retries, ownership and caches.
For changes to trust, permissions, external input or sensitive data, trace STRIDE through controls. Explain inapplicable checks.
Use the assigned assertion angle for load-bearing statements. Keep assertions separate from findings.

## inventory

Check all product requirements even with zero findings.
Exclude background, agent instructions and delivery duties.
Index exact quotes once. Record each check’s observed result. Link a quote only to a result that answers it.
Mark each quote passed, failed or unchecked. Link failures to findings.
For unchecked quotes, name the missing mechanism and actual diagnostic.
On full passes check every requirement. On patch passes name affected quotes first, including an empty list.
Recheck failed, unchecked, new, affected and uncertain rows. Keep other pass numbers.
Check each returned missing quote. If filing has closed and no existing finding covers its failure, tell main.
Set `requirements.complete` only after checking for omissions.
If no product requirement applies, submit empty quotes and results for independent comparison.
