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
| `blocked` | A required permission is missing, or standalone review lacks acceptance or a remedy choice. |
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
Standalone, use a matching registered project skill.
Give overrides the request, both active run paths, limits, latest test evidence and assigned goal-only cases.
Require independent discovery before case checks. Require evidence and a result for each case.
Require the same handback and independent requirement checks, even without a spec. Preserve memory-ledger access.
Overrides own their instructions. Only workers they start through Converge receive Converge role inputs.

### Choose depth and start the slate

Use the caller's depth or `full`.

- `quick`: lenses `correctness,contract,tests,consistency`. Use main, F, R1, and C. Skip gap hunt.
- `full`: lenses `correctness,security,architecture,tests,contract,consistency`.
  Use main, F, R1, R2, gap hunter, and C.

Add `simplicity` to `full` when the caller requests it.
Reuse seats. Keep the depth's role budget. A later debate uses its own budget.

Use `converge:converge` for coordination, role delivery, recovery and independent coverage.
Open a new slate with the selected lenses and worktree root. For quick reviews pass `--refuters 1 --no-gap-hunt`.
Set `stage: code` in the scope file. Pass it with `--advisor-brief` and the review input with `--artifact`.
Include the current diff, linked ticket, PR, standards and test evidence. Keep other readers’ checks private.
Bind the raw original request once.
In Engine, recover the raw request through `engine task reading status`. Include confirmed amendments separately.
Pass `--mode both` when the input has a PR body or ticket text. Otherwise pass `--mode finding`.
Pass [find-angles.yaml](references/find-angles.yaml).
For architecture, also pass [evaluate-angles.yaml](references/evaluate-angles.yaml).
Use the absolute [cutoff.yaml](references/cutoff.yaml) path as `--defaults`. Let Converge load these YAML files.

If `.bootgear/config/review-standard.md` exists, pass `--report-rule ID` for each rule at or above cutoff.
Use the order in the standard.

In Engine, export the settlement and pass it with `--settlement`.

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

Keep angle coverage for all selected lenses and require independent comparison with the original request.
Preserve proof of each original product check. Report missing tools and unchecked quotes.
From pass two, use the latest verdict for each PR statement. Exclude only unchanged, upheld statements with unchanged supporting code.
Check intervening patches, including reversions. Include uncertain cases. Keep ticket scope unchanged.
For PRs, supply eligible quotes and snapshot IDs through `filing_paths`, even when the eligible list is empty.
Put the previous diff and filtered assertion history in `finder_paths`.
List goal-only cases by assigned finder in one `finder_paths` file. Assign each case once.
Never pass the full prior render or other readers’ evidence. Keep prior reasoning out of all briefs.
For a `fix-now` re-review, limit scope to the patch and use one round.

### Report and route findings

Report each assigned case with its code evidence and result, including correct behaviour. Identify missing checks and unavailable evidence.
Use the current Converge cutoff and the full handback from `render --full`. Report follow-ups and their failed quotes before routing choices and repairs.
Keep trigger-frequency evidence for rare wrong output.
Keep each follow-up's `choice` with it. Keep factual disputes in Converge.
In Engine, hand each finding and its choice to `execute` for a decision before repair.
Standalone, ask `deputy:ask` about each choice and report the answer and cited slugs to the user.
If deputy is absent, record `no-deputy:not-installed`.
Route a surviving `request-against-itself` to the caller as a decision, regardless of its rating or missing choice field.
The caller follows its decision rules and records both quotes, input, choice, basis, authority, and reversal.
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
In Engine, use the repair decisions from `execute`. Apply only after settlement and explicit acceptance.

### Fix modes

In Engine, only the `fix` node applies or reverts claims. Under `accepted_only`, require explicit acceptance per claim.
A human can accept it. In Engine, `execute` can accept it under its repair rules. Re-review after a fix.

For `auto_within_permitted_mutations`, auto-apply only `fix-now` patches within permissions.
Handle findings, disputed, killed, choice, and out-of-permission claims under `accepted_only`.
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

Follow the printed wait instructions. Collect each result once.

### Codex

Use native tools for coordination. Collect each completed result once.
Follow Gear’s printed wait instructions. Start the foreground poll and wait up to 300 seconds in one `functions.exec` call.
Skip short checks. On input or timeout, keep the same poll and collect its result before another poll.

### Pi

Use `pi` for `<host>` and `bash` for main’s commands. Let the extension manage waits.
Use `bootgear_question` for permitted questions. Report cancellation or missing UI. RPC clients must answer Pi dialog requests.
