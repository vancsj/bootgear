---
name: spec-review
description: Independently review requirements, design, or a ticket. Use before implementation or ticket delivery.
---

## Inputs and outcomes

Take the request, confirmed amendments, primary artifacts, base commit, and project root.
In Engine, take the session directory and node visit `<n>`.
Read primary Open questions. Verify current behavior with evidence.
Accept an optional raw inventory as `observations_path`.

Return the render path, slate, directory, and results to `execute` in Engine or the standalone user.
Return original requirement rows, executed checks, results, and each unchecked quote with its reason.
Return unresolved readings as open to challenge. Preserve settled conflicts and their permitted reopening grounds.

| Result | Handback |
|---|---|
| `blocked` | Missing role, evidence, request, coverage, resumable slate, or passing gate. Include the diagnostic and affected IDs. |
| `revise` | Claim IDs and text for author revision. |
| `choices` | Claim IDs and text for caller decisions. |
| `inline` | Claim IDs, text, and eligible patches. These permit `ready`. |
| `unchecked` | Follow-ups with reason `unverified`, without attack. |
| `deferred` | IDs and text for implementation and code review. |
| `follow-up` | Other follow-ups, each with status. |
| `ready` | Revise and choices are empty and the required gate passes. |

With observations, also return `observations_path`, `checks_path`, and independent `checks`.
When the machine caps `spec-review` visits, any `revise` or `choices` at the last allowed visit returns `blocked` with those claims.

Use the current machine in Engine. Send choices to debate then drafting. Send revise to drafting.
Only `ready` permits implementation or ticket delivery.
For ready with inline patches, return through drafting. Use the same slate and required exit gate after application.

## Procedure

### Choose an override and brief roles

In Engine, read settlement through the public session command. Use `spec_review_override` with the latest valid amendment.
Use its bare name or matching stage. Otherwise use this workflow.
Standalone, delegate once to a matching registered project skill. Require the same handback.
Require independent requirement evidence from overrides too. Keep this check when the flow has no separate spec stage.

Fill this block yourself for each new or continued role, advisor request, and override.

```text
Tests already ran:
- latest test: <recorded command>; result: <one recorded result line>
```

Use the latest recorded command, even when narrow. Exclude exit code and record path. Keep separate commands separate.
Use `none recorded` if absent. Pass these instructions to overrides and require the block in each role brief.
Tell roles to skip covered runs and probe gaps. Allow memory-ledger reads and writes within role limits.

Give each role confirmed intent, primary artifacts, relevant repo evidence, standards, and role scope.
Include raw observations when present. Keep author notes, transcripts, hypotheses, private lists, and other role reasoning out.
Retain each advisor listener's earlier slate context.
Name host user principles and project principles and standards, when present. Include settlement principles in Engine.
Tell roles to read them before finding, attacking, or cutting.

### Start or resume the slate

Use separate finder, refuter, gap hunter, and cutter roles. Resume an existing slate through public role work.
Each later visit starts a new slate. Reuse the seated native judges and advisors.

Initialize the coordination store. Open one active slate with Converge.
Use the returned invitations and role profiles. Let each role poll and act on its own work. `act` completes each assignment.
Main keeps exactly one printed waiting poll active during coordinated work.
Restart it after each return except `done`. At `done`, check convergence, the gate and the render before finishing.
Native roles follow Gear's printed waiting or idle-exit step. Resume the saved owner when inactive with ready work.
Try resume before replacement. Keep advisor listeners and heartbeats active.
For an advisor, pass the primary artifact with `--artifact`. Pass its scope and other input paths in `--advisor-brief FILE`.
One advisor brief serves every advisor seat. Name no role in it.

Supply the project root, `--mode both`, and lenses. The mode adds lens `claims`. Never list it.
Bind the raw original request with `--request "<text>"` or `--request-file <existing-request-file>`.
Give independent readers the raw request and primary sources. Keep other readers' results private before their own checks.
Keep unsettled interpretations open to attack. Give all roles the settled conflict projection from the exported settlement.
The independent finder records one `review-check` row per quoted product requirement while working.
Keep agent rules in run records. Keep delivery obligations for the end of the run.
Each row names an executed check and its actual result. Use one short input for one or two requirements.
Link shared results. Retain every row on later visits. Full reviews check all rows.
In patch scope, read the patch and name `affected` quotes, including `[]` when none changed.
Recheck failed, unchecked, new and affected rows. Other passes keep their original pass numbers.
If impact is uncertain, recheck the row. Use a full review for a changed request or baseline.
Before completion, compare the inventory against the whole raw request and record `complete: true`.
Another existing reader, including r1, records an independent inventory comparison through `review-check`.
Its `comparison` names only `missing` quotes, the executed `check`, and the `result`.
The assignment binds the inventory. Refresh work after an inventory change.
The gate checks this record and named gaps. It does not judge request meaning.
Keep feasible missing checks open. A failed check needs a finding and disposition.
For unavailable tools or access, use `unchecked` with the missing mechanism and actual diagnostic in `unavailable`.
An unattended run may end with these rows. Report each unchecked quote and reason; never count them as passed.

```text
request-fit,clarity-completeness,architecture-fit,simplicity,testability
```

Pass absolute [angles.yaml](references/angles.yaml) and [design-patterns.yaml](references/design-patterns.yaml) paths in one `--angles`.
Pass absolute [cutoff.yaml](references/cutoff.yaml) as `--defaults`. Let the CLI load these files.
In Engine, read the round number with the round check. Use `--pass <round>` at round 2 and later. Omit it at round 1.

```text
<gear> --host <host> engine task state rounds --node spec-review --limit 2 --entry-node impl
```

Read the `ROUND` line and ignore the exit code. Omit `--entry-node` when the machine has no `impl` node.
Omit `--snapshot` and `--since`.
In Engine, export the current settlement before each slate and pass it with `--settlement`.
Standalone, retain `whole-design-return:` in the run decision record and pass the resulting review context with the settlement.
If the task folder has an approved `converge.yaml`, pass it with `--config` on every visit.
For standalone advisor reviews, pass the user's approved launcher settings with `--settlement`.
Before standalone launcher approval, use Converge's advisor startup steps. Show the effective worker counts.
Save the approved standalone config with the task. Use it for later visits and approved retries.
Follow Converge's launch failure path. Include advisor gaps in the handback.
Use Converge's seat roster and retain invited advisors until the outer review ends.

```text
<gear> --host <host> engine task session read --section settlement --prose > <task-folder>/settlement.yaml
```

Use only the selected lens sections of [lenses.md](references/lenses.md) when briefing.
When observations are supplied, read [observations.md](references/observations.md) for independent checks and the gate.
Skip other reference sections. Apply architecture checks wherever architecture appears, even in requirements alone.
Check hidden assumptions in prose, diagrams, tables, and tasks. Trace STRIDE when trust, permissions, external input, or sensitive data changes.
Mark a check inapplicable only when the affected mechanism is absent.

Cover each find angle from both files or record inapplicability. For an absent spec-only trigger, use `angle-na` with `trigger absent: <why>`.
Run gap hunt for missed concerns and request fit in both directions.
Give the gap hunter no render and no other role's evidence. Its work lists the filed claims.
Keep normal escalation, cuts, attacks, finder replies, narrowing, withdrawal, verdicts, coverage, and gates.

### Write and rate claims

Use these rules for lens and gap-hunt claims.

- Before filing, name one concrete input, its required outcome, and the wrong outcome. Cite the request or contract.
- For a request conflict, quote both statements and their common input. Use `request-against-itself`.
- File no wording claim. For a cost claim, name a concrete maintenance task and avoidable work.
- Keep conflicting required outcomes and false instructions that cause different behavior.
- Skip ambiguity, undefined terms, names, length, style, and peer differences alone.
- Set `loc` to the primary artifact's absolute path and line.
- In `claim`, state expected behavior, dependent party, and visible consequence. In `trigger`, name the action or input.
- In `evidence`, cite the governing requirement or contract and each path step. Name unverified links. Set the checked tier.
- For lens `claims`, file each load-bearing statement of the artifact as one claim. Quote it in `claim` and cite its line in `evidence`. The cutter rates no assertion.
- Keep context on replacement. Include any new anchors, trigger details, and unverified links.

Rate the current claim and its updated trigger and evidence. For `cosmetic`, name the outcomes and actions left intact.
Use `wrong-output` for required implied behavior, false design assumptions, or incompatible required outcomes.
Use `clarity` for proven maintenance costs without wrong output. Keep local implementation choices out of findings.
For a whole-design reduction, write removed parts, retained parts, and a replacement for every requirement.
Refuters must try to break that complete alternative before any low-impact cut can discard it.
Keep material contract defects visible. Apply the cutoff before routing choices or repairs.

Use production remedy difficulty from public status. Cite paths, callers, scope, and migration needs.
Measure artifact patch difficulty separately. Document size cannot determine production remedy difficulty.
For inline correction, submit a real unified diff. Use only CLI-derived `artifact_patch_eligible`.
Use no fix-now or fix-check treatment. The cutoff disables automatic cheap fixes.
Every visit retains material wrong output, security, and data loss. Text polish alone never triggers another visit.
For wrong-output, cite trigger frequency in size evidence. Use rare only for an evidenced uncommon combination.
Population alone does not prove rarity. Use one or many for ordinary or unknown frequency.
Security and data-loss keep population rules. Keep rate counts and crafted reach separate.

### Render, map, and gate

```text
<gear> --host <host> <converge-plugin> converge render <slate> --dir <converge-dir> > <converge-dir>/<slate>.md
```

Read public status. Apply the cutoff, then map in order.

Apply decision routes 2–3 before ordinary follow-up handling. Send other follow-ups to follow-up before choices or patch checks. Send reason `unverified` to `unchecked` as usual.
Rare wrong-output stays a follow-up unless an independent failed check proves an explicit requirement failure.

1. Missing role, coverage, evidence, open claim work, or failed gate gives `blocked`.
2. A request conflict receives independent factual challenge, then goes to `choices`. The cutter cannot discard it as wording.
   Main applies the current debate threshold and records both quotes, input, choice, basis, authority, and reversal.
   Store the conflict in the existing reading choice and the decision in run history. Export the settlement again for later slates.
   Reopen only with a new request quote, an incorrect decision fact, or security or data-loss evidence.
   Cite the conflict reference and new ground. A deviation from the chosen outcome remains an ordinary defect.
3. A surviving complete `whole-design-alternative` with reason `whole-design reduction` goes to `revise`, regardless of choice or rating.
   Record `whole-design-return: <claim and slate>` in run decisions when taking this return. Export the settlement again.
   Permit one such return per run within the current round cap. Later reductions stay follow-ups. Preserve explicit force.
4. A disputed finding or a refuted or disputed assertion gives `revise`. Include the refuting attack.
5. Other simplicity cost findings stay follow-ups. A choice in another finding goes to `choices`.
6. Other findings go to `revise`.

Send follow-ups with reason `unverified` to `unchecked`. Use `follow-up` for the rest.
At the last allowed visit of a capped machine, block on remaining revise or choices. Before ready, run the public Converge gate.
If observations apply, run their public gate too. Use only the selected exit's public check inputs.
Finish the active slate after its gate.
Keep the slate and directory in all results.

## Rules

Keep code and artifacts read-only. Main writes only init on the slate. Each other role writes its own events.
Allow assigned records and memory-ledger reads and writes. Preserve other write limits and independence.
Use authoritative intent to decide desired behavior. Use code, tests, and contracts for current behavior.
Apply the settlement's source order for contested facts. Leave choices and disputed intent with the caller.
A sound contract detail can defer even if its remedy spans components or its patch is large.
A passing rerun or empty claim list alone cannot prove coverage. A factual result grants no mutation or delivery permission.

## Fallbacks

Return `blocked` for unavailable roles, public capabilities, or evidence.
Include actual diagnostic, missing mechanism, pending work, and next action. Keep missing request evidence explicit.

## Host mechanics

Read only the current host's section. Use `converge` for `<converge-plugin>`.
Keep `session_dir`. Use `--dir` only for a custom session directory.

### Claude Code

Use `claude` for `<host>` and `$CLAUDE_CODE_SESSION_ID` for `<run-id>`.
Invoke skills through Skill. Take the absolute path from `cli:gear`.
Follow Gear's printed duration, timeout, and foreground or background instruction.
Collect a backgrounded poll once before another poll starts.
Run `<gear> --host claude engine task <command>` and `<gear> --host claude spec spec-feedback <command>`.
Use `converge:converge` through the declared dependency. If needed, run `/plugin install cli@bootgear`.

### Codex

Run each Gear coordination command directly through native command tools.
Use native completion notifications and collect each completed result once.
Never use persistent JavaScript `functions.exec` loops to run, monitor, or restart coordination commands.
Follow the printed Codex wait instructions for the foreground poll. Keep the same poll when input arrives.
Use `codex` for `<host>` and `$CODEX_SESSION_ID` for `<run-id>`.
Invoke skills by public name. Take the absolute path from `cli:gear`.
Run `<gear> --host codex engine task <command>` and `<gear> --host codex spec spec-feedback <command>`.
If needed, run `codex plugin add cli@bootgear`.
If a required sibling is missing, return `blocked` with the diagnostic and `cli:setup` for `spec`. Resume after verification.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `bootgear_worker_start` with the role, independent task, and assigned `provider/model` and effort.
Use `bootgear_worker_status` and `bootgear_worker_wait` with the worker ID. A timeout leaves the worker active.
Use `bootgear_worker_followup` for another task. Use `bootgear_worker_resume` after reload.
Use `bootgear_worker_abort` only for an authorized cancellation.
The Pi extension runs the main waiting poll with its own wait. Do not start duplicate waits.
