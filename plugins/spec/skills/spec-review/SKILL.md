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

### Choose an override

In Engine, read settlement through the public session command. Use `spec_review_override` with the latest valid amendment.
Use its bare name or matching stage. Otherwise use this workflow.
Standalone, delegate once to a matching registered project skill. Require the same handback.
Require independent requirement evidence from overrides too. Keep this check when the flow has no separate spec stage.

Pass the override the request, amendments, paths, limits, standards and current test evidence.
The override owns its instructions. Only workers it starts through Converge receive Converge role inputs.

### Start or resume the slate

Use `converge:converge` for coordination, role delivery, recovery and independent coverage.
Resume the active slate. Open a fresh slate on each later visit. Retain the judges across visits.
Set `stage: spec` in the scope file. Pass it with `--advisor-brief` and the primary document with `--artifact`.
Include confirmed intent, primary documents, open questions, base commit and raw sources.
Include this rule in `limits` for all judges.
The stated goal alone cannot refute a demonstrated failure or justify withdrawal.
Keep author notes, transcripts and other readers’ results private. Leave unsettled readings open to challenge.
For observations, read [observations.md](references/observations.md). Put the observation file in `finder_paths`.
Pass the project root, bound request, `--mode both` and these lenses.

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

```text
<gear> --host <host> engine task session read --section settlement --prose > <task-folder>/settlement.yaml
```

Report unchecked requirements with each diagnostic.
Keep eligible inline edits separate from automatic fixes. Never use fix-now or fix-check for this review.

### Render, map, and gate

```text
<gear> --host <host> <converge-plugin> converge render <slate> --dir <converge-dir> --full --prose > <converge-dir>/<slate>.md
```

Read public status. Apply the cutoff, then map in order.

Apply routes 2 and 3 before ordinary follow-ups. Route other follow-ups before choices or patches.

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
5. Does a prescribed step, named pattern or existing code defeat the spec’s single correct result?
   Without a later implementation and code review, send the finding to `revise`.
   Otherwise defer it as `goal-only`. Keep the finding and failed links.
   Return its location, input and expected result without edits or another round.
6. Missing or conflicting spec results require revision. Other simplicity costs stay follow-ups.
7. Send other choices to `choices` and other findings to `revise`.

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
Run `<gear> --host claude engine task <command>` and `<gear> --host claude spec spec-feedback <command>`.
Use `converge:converge` through the declared dependency. If needed, run `/plugin install cli@bootgear`.

### Codex

Use `codex` for `<host>` and `$CODEX_SESSION_ID` for `<run-id>`.
Invoke skills by public name. Take the absolute path from `cli:gear`.
Run `<gear> --host codex engine task <command>` and `<gear> --host codex spec spec-feedback <command>`.
If needed, run `codex plugin add cli@bootgear`.
If a required sibling is missing, return `blocked` with the diagnostic and `cli:setup` for `spec`. Resume after verification.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
