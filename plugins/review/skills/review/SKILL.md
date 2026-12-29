---
name: review
description: Review a change for defects or apply accepted feedback. Use for a diff, branch, pull request, or review comments.
---

## Inputs and outcomes

Take the diff, branch, or PR, linked ticket, and depth. In Engine, take both run paths, sub-task label, and `review_fix_mode`.
For authoring, take the context, fixed task folder, and current self-review checkpoint if present.

Each iteration, return the slate ID, Converge directory, render, and iteration count to `execute` or the standalone user.
Include ranked findings, status and choices, follow-ups with status, killed claims with evidence, `fix-now` patches, and `fix-checks`.
Include each refuted or disputed assertion with its refuting attack.
Include the original requirement rows, executed checks, results, and each unchecked quote with its reason.
Include the author's chosen readings, alternatives, and outstanding uncertainties. Keep unsettled readings open to challenge. Preserve settled conflicts and their reopening grounds.
Return follow-ups for caller recording.

| Outcome | Condition and handback |
|---|---|
| `handoff` | Engine has a `fix` edge. Return permitted `apply` or required `revert` claim IDs, even for only `fix-now`. |
| `comment_only` | Engine has no `fix` edge. Report all findings and `fix-now` claims as comments in any mode. |
| `clean` | The re-review or Engine pass has no findings, `fix-now`, or follow-ups. |
| `below_cutoff` | Only follow-ups remain. |
| `blocked` | Author check, confirmation, role, or coverage missing. Also use for a disputed finding or blocked Converge result. |
| `blocked` | A finding or `fix-now` lacks required acceptance, remedy choice, or permission. |
| `no_progress` | The same claim returns unchanged after a fix, without new evidence. |
| `iteration_cap` | Live claims remain at the cap and no other outcome applies. Default cap is 5. |

With a `fix` edge and no applicable fixes, return `clean`, `below_cutoff`, or `blocked` from the render.
Leave overall goal completion to the caller.

For apply-only, omit the loop outcome. Return one disposition per in-scope comment.

- `applied` with verification result.
- `accepted but not applied` with the conflict or failed check.
- `rejected or won't-fix` with the thread reason.
- `unclear` with the unresolved acceptance or intent.

## Procedure

For apply-only, go to Apply feedback. Otherwise complete the author checkpoint when applicable, select an override, then review.

### Author checkpoint

Before an independent slate or override, check related feedback since the last author check.
If it changed the artifact, renew through self-review with the independent reference.
Otherwise reuse only a public `clean` or `limit-reached` checkpoint for this handoff.
On an authoring path without an applicable checkpoint, invoke code-stage self-review with the complete diff and fixed task folder.
Keep its count on edits and retries. Return the author record and open references separately from findings.
Keep hypotheses and suspect lists private. The caller retains open items until independent disposition.

On `needs-selection`, return `blocked` with source-selection kind, candidates, scope, and missing confirmation.
A direct caller obtains confirmation. Engine uses clarify checkpoint mode.
On `unavailable`, return `blocked` with the diagnostic and mechanism. Do not bypass the check.

### Choose an override

In Engine, read the full decisions through the supplied session directory. Apply valid `review_override` and `review_fix_mode` amendments.
Use the override's bare skill or exact caller depth mapping. If unmatched, use this workflow.
Standalone, use a registered project skill that fits. Pass the test brief below and both run paths when active.
Require the same handback and a fresh test brief for each new or continued role. Allow memory-ledger access.
Require independent requirement evidence from overrides too, including trimmed or custom flows without a spec.

### Choose depth and start the slate

Use the caller's depth or `full`.

- `quick`: lenses `correctness,contract,tests,consistency`. Use main, F, R1, and C. Skip gap hunt.
- `full`: lenses `correctness,security,architecture,tests,contract,consistency`.
  Use main, F, R1, R2, gap hunter, and C.

Add `simplicity` to `full` when the caller requests it.
Reuse seats. Keep the depth's role budget. A later debate uses its own budget.
Coordinated slate: omit the slate, `--dir` and `--as`. Standalone slate: use the same `--dir` on every command, and omit it when the slate is in `~/.bootgear/converge`.

Run each bare verb in this doc with its route prefix.

```text
<gear> --host <host> converge converge <verb>
<gear> --host <host> cli coordination <verb>
```

Open the active slate in the coordination store. Use the slate ID and path from init for historical checks.

Initialize the coordination store. Use Converge `init` with the selected lenses and worktree root. For quick use `--refuters 1 --no-gap-hunt`.
Bind the raw original request with `--request "<text>"` or `--request-file <existing-request-file>`.
In Engine, recover the raw request through `engine task reading status`. Include confirmed amendments separately.
Pass `--mode both` when the input has a PR body or ticket text. Otherwise pass `--mode finding`. The mode adds lens `claims`. Never list it.
Pass [find-angles.yaml](references/find-angles.yaml).
For architecture, also pass [evaluate-angles.yaml](references/evaluate-angles.yaml).
Use the absolute [cutoff.yaml](references/cutoff.yaml) path as `--defaults`. Let Converge load these YAML files.

If `.bootgear/config/review-standard.md` exists, pass `--report-rule ID` for each rule at or above cutoff.
Use the order in the standard.

In Engine, export the settlement and pass it with `--settlement`.
If the task folder has an approved `converge.yaml`, pass it with `--config` on every visit.
For standalone advisor reviews, pass the user's approved launcher settings with `--settlement`.
Pass the review input path with `--artifact` and the scoped instructions with `--advisor-brief FILE`.
Before standalone launcher approval, use Converge's advisor startup steps. Show the effective worker counts.
Save the approved standalone config with the task. Use it for later visits and approved retries.
Follow Converge's launch failure path. Include advisor gaps in the handback.

```text
<gear> --host <host> engine task session read --section settlement --prose > <task-folder>/settlement.yaml
```

Add `--snapshot --pass <n> --base <original-base>`. Use the actual branch or PR base, including already committed changes.
Check that the full diff includes those changes. Never use HEAD when it hides the change under review.
From pass 2, use the prior snapshot slate with `--since`. This preserves repair ancestry separately from review scope.
On a `--since` refusal, keep the pass number. Ask `execute` to settle the baseline and record the decision.
Passes 1 and 2 review the whole change with full cutoffs. From pass 3, review only the patch.
Use `--full-scope` only when a person asks for full coverage. Never add a pass just to reach two.
Never add a final full review. Refresh affected requirement results and retain all rows and prior evidence links.

After successful Engine init, record the snapshot as a solo decision.

```text
review slate <slate> snapshot=<sha>
```

### Run Converge

Use Converge's seat roster. Ask each role to poll and submit its evidence with `act`.
Main keeps exactly one printed waiting poll active during coordinated work.
Restart it after each return except `done`. At `done`, check convergence, the gate and the render before finishing.
Native roles follow Gear's printed waiting or idle-exit step. Resume the saved owner when inactive with ready work.
Try resume before replacement. Keep advisor listeners and heartbeats active.
Give the finder the actual diff, linked ticket, and the selected lens rows from [lenses.md](references/lenses.md).
Give each finder the raw request. Keep unsettled author readings open to attack; preserve settled conflicts and their permitted reopening grounds.
Keep other readers' requirement results private until that finder completes its own check.
Keep agent rules in run records. Keep delivery obligations for the end of the run.
Require independent product `review-check` rows while checking, before review completion, even when no findings remain.
For one or two requirements, use short inline rows in one input. Link shared checks instead of repeating results.
Each row quotes the requirement and names the executed check, actual result, and outcome.
Full passes 1 and 2 check every product row. Patch passes begin with the finder reading the patch.
It names `affected` quotes, including `[]` when none changed. Recheck failed, unchecked, new and affected rows.
Keep other passes with their original pass numbers. If impact is uncertain, recheck the row.
Use a full review for a changed request or baseline.
The finder compares its product inventory against the whole raw request and sets `complete: true` only after that comparison.
Another existing reader, including r1, independently compares the inventory with the raw request through `review-check`.
It records `comparison` with only `missing` quotes, the executed `check`, and its `result`.
The assignment binds the inventory. Refresh work after an inventory change.
The gate checks this record and named gaps. It does not judge request meaning. Keep named gaps open until checked.
Keep feasible missing checks open. A failed check needs a finding and independent disposition.
For unavailable tools or access, record `unchecked` with the missing mechanism and actual diagnostic in `unavailable`.
Such checks permit unattended completion. Report each unchecked quote and reason. Never count them as passed.
On later passes, retain prior links. Keep unchanged pass numbers. Recheck failures and every row the patch can affect.
Read the changed behavior checks that apply. Give the cutter its selected cut dimensions. Skip unused lens rows.
Require find coverage for every selected angle. In full review, run gap hunt after find coverage, before escalation and cut.

Name host user principles, project principles, and standards for each role. Include settlement principles in Engine.
Tell each role to read applicable files first.

Give finder, gap hunter, and cutter these claim rules.

- Apply this PR assertion scope to every filer. Check each load-bearing statement on the first pass.
  Later, skip a statement only if its last check was `upheld` and both text and supporting code stayed unchanged.
  Read the source and intervening patches independently. Recheck uncertain cases, edits and reversions. Keep ticket checks unchanged.
- Before filing, name one concrete input, its required outcome, and the wrong outcome. Cite the request or contract.
- For a request conflict, quote both statements and their common input. Use `request-against-itself`.
- For maintenance costs, name a concrete change and avoidable work. File no wording claim.
- For code structure, cite the existing cost. A runtime failure is unnecessary.
- Keep conflicting required outcomes and false comments that would mislead a later change.
- Skip ambiguity, undefined terms, names, length, style, and peer differences alone.
- For lens `claims`, file each load-bearing statement due under that scope as one claim. Quote it in `claim` and cite its source in `evidence`. Set `loc` to `<source>:<line>`, such as `ticket:12`. The cutter rates no assertion.
- In `claim`, name the expected behavior or rule, who relies on it, and the consequence or maintenance cost.
- In `trigger`, name the caller action, input, or state.
- In `evidence`, cite the requirement or contract and the source path to the result. Mark any unverified link.
- Set the tier from the checks you ran. For test gaps, name a wrong result that can pass.
- Preserve relevant context when widening or revising. Include new source anchors, trigger details, and unverified links.

The cutter rates the current text and any updated trigger or evidence. For `cosmetic`, explain which outcomes and actions stay intact.
For wrong-output, cite trigger frequency in size evidence. Use rare only for an evidenced uncommon combination.
Use one or many for ordinary or unknown frequency. Security and data-loss keep their population rules.
Where a claim breaks a project review rule, tag `--rule R###`. Keep its unmet requirement open independently of claim ranking.
Rare wrong-output remains a follow-up unless an independent failed check proves an explicit requirement failure. Keep other rule violations at or above the standard cutoff, even without runtime effects.
Use Converge cutoff for other claims. For `simplicity`, compare one complete smaller design or explain why none meets every requirement.
Cost reductions stay follow-ups in code review.
Give every role the settled conflict projection from the current exported settlement.
Reopen only for a new request quote, an incorrect decision fact, or security or data-loss evidence.
Cite the conflict reference and new ground. Keep defects against the chosen outcome open.

Fill this block yourself before each new or continued finder or gap hunter brief, and for overrides.

```text
Tests already ran:
- latest test: <recorded command>; result: <one recorded result line>
```

Use the latest recorded command, even if narrow. Exclude exit code and record path. Do not combine commands.
Use `none recorded` if absent. Tell roles to skip covered runs and probe gaps when needed.

From pass two, give the finder the previous render, current review diff and `previous_diff` from init.
For skipped PR statements, follow earlier renders to the latest check. Never reuse an older verdict after a later change.
Give filing roles only eligible PR quotes and their snapshot IDs as candidates. Keep normal angle coverage.
Give no prior evidence, reasoning or render to the gap hunter or cutter.
Require out-of-diff findings to show a behavior change caused by the diff. Keep the assertion scope above.
For a `fix-now` re-review, use one round and limit findings to patch-caused problems.

Include the diff, linked ticket, and test summary in the gap hunter's brief file.
Give it no render: its work lists the filed claims.
Ask what every lens missed and whether the diff omits requested work or adds unrequested work.
In an advisor brief, ask this for work with a `gap-hunt` item, and name no role.

### Report and route findings

Follow Converge cutoff and render. Use the current render for disposition.
Route current explicit failed requirements before rarity; preserve verified fixes. Use the current cutoff and render.
Route follow-ups before choices and repairs. Keep rare wrong-output follow-ups with their trigger-frequency evidence.
Start no repair or another review for a rare wrong-output follow-up alone.
Keep each follow-up's `choice` with it. For each finding with a choice, ask `deputy:ask` before routing.
Cite answered slugs and report the answer. If deputy is absent, record `no-deputy:not-installed`.
In Engine, return choices for `review-debate`. Standalone, return them to the user. Keep factual disputes in Converge.
Route a surviving `request-against-itself` to the caller as a decision, regardless of its rating or missing choice field.
The caller applies the current debate threshold and records both quotes, input, choice, basis, authority, and reversal.
Preserve existing reading choices. Export the current settlement for later slates.

After a patch-only pass, read [patch-checks.md](references/patch-checks.md) to record the previous slate's fix checks.
Finish the active slate after its gate. Use its saved ID and directory in the handback.
In Engine, record this solo decision and supply the selected exit's public leave inputs.

```text
review slate <slate> converge_dir=<converge-dir> snapshot=<sha> <render counts>
```

Read the effective machine and fix mode. Return after this pass in Engine.
Standalone defaults to `accepted_only`. Apply accepted feedback and re-review on a new slate until an outcome applies.
Report standalone `fix-now` without applying patches.

### Apply feedback

For apply-only or a standalone fix, use the acceptance rules below.
Before a fix needing acceptance, ask `deputy:ask`. It gives advice only.
If it is absent, record `no-deputy:not-installed` and ask the user as usual.
After applying a fix, run the suite `test` would select for the change. Report the result.

## Rules

Keep independent review read-only for the artifact. Allow assigned records and memory-ledger reads and writes.
Preserve other write limits and role independence. Keep private author analysis out.

### Acceptance

Require explicit agreement on the individual comment, such as “do this,” a thumbs-up, or `resolved-as-agreed`.
Questions, pushback, silence, overall PR approval, `resolved-as-rejected`, and `won't-fix` give no acceptance.
A survived finding still needs external acceptance. Report ambiguous acceptance or intent as `unclear`. Do not apply it.
In Engine, let the caller use `resolve` or `debate` with its authority. Apply only after settlement and explicit acceptance.

### Fix modes

In Engine, only the `fix` node applies or reverts claims. Under `accepted_only`, require explicit acceptance per claim.
A human can accept it. In Engine, `execute` can accept it after resolve or debate. Re-review after a fix.

For `auto_within_permitted_mutations`, auto-apply only `fix-now` patches within permissions.
Handle findings, disputed, follow-up, killed, choice, and out-of-permission claims under `accepted_only`.
In `fix`, apply and test eligible patches. Re-review and record `fix-check`. On failure, the `fix` node reverts that patch.
Standalone automatic mode reports all claims without applying them. Apply-only still uses individual acceptance.

Keep production changes, outward sends, irreversible actions, goal sign-off, and mutation permission out of deputy.

## Fallbacks

If required self-review is missing, return `blocked` and name it.
On blocked Converge, stop and name the missing role. Claims start `survived`. Require the fresh-eye batch.

## Host mechanics

Get Gear from `cli:gear`. Use `<gear> --host <host> engine task <command>` or `<gear> --host <host> converge converge <command>`.
Use `claude` and `CLAUDE_CODE_SESSION_ID` on Claude Code. Use `codex` and `CODEX_SESSION_ID` on Codex.
Keep `session_dir`. Omit `--dir` for `~/.bootgear/session`. Add it for a custom directory.
If the CLI is absent, install `cli@bootgear` through the host.
On Codex, report `cli:setup` for `review` if a sibling is missing. Resume after verification.

### Claude Code

Follow Gear's printed duration, timeout, and foreground or background instruction.
Collect a backgrounded poll once before another poll starts.

### Codex

Run each Gear coordination command directly through native command tools.
Use native completion notifications and collect each completed result once.
Never use persistent JavaScript `functions.exec` loops to run, monitor, or restart coordination commands.
Follow the printed Codex wait instructions for the foreground poll. Keep the same poll when input arrives.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `bootgear_worker_start` with the role, independent task, and assigned `provider/model` and effort.
Use `bootgear_worker_status` and `bootgear_worker_wait` with the worker ID. A timeout leaves the worker active.
Use `bootgear_worker_followup` for another task. Use `bootgear_worker_resume` after reload.
Use `bootgear_worker_abort` only for an authorized cancellation.
The Pi extension runs the main waiting poll with its own wait. Do not start duplicate waits.
Use `bootgear_question` for permitted questions. Report cancellation or missing UI. RPC clients must answer Pi dialog requests.
