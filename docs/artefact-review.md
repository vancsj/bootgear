# Artefact review

Artefact review assesses documents, presentations, tickets and other outputs against their purpose and audience.
The workflow returns an evidence-linked quality report with explicit inspection limits.
Review completion does not grant publication approval.

## Workflow

```mermaid
flowchart LR
  clarify --> inspect --> criteria --> assess --> challenge
  challenge --> verify-facts --> judge --> coverage --> report --> succeeded
  criteria -.-> inspect
  assess -.-> inspect
  assess -.-> criteria
  challenge -.-> inspect
  challenge -.-> assess
  verify-facts -.-> inspect
  verify-facts -.-> assess
  judge -.-> inspect
  judge -.-> assess
  coverage -.-> inspect
  coverage -.-> assess
  report -.-> inspect
```

Dotted edges are back edges. A changed input or inspection evidence returns the run to `inspect`. New evidence or a supported challenge returns it to `assess`. Applicability that conflicts with the request returns it from `assess` to `criteria`. Each stage has `max_visits: 3`.

Inspection records the audience, purpose, reader task, delivery mode and available representations.
Criteria selection fixes applicability before a fresh reviewer assesses the output.
A separate challenger checks the whole assessment, positive states, severity and missed defects.
Converge settles factual claims. Resolve or debate settles contested quality judgements.
Coverage accounts for every criterion, candidate and inspection limit before the report completes.

## Rubric and configuration

The default rubric covers audience fit, narrative, accuracy, completeness, readability and presentation access.
Supplied narration forms part of the presentation context.
Each criterion receives one state: Meets, Needs change, Cannot judge or Not applicable.
The report gives useful quality judgements without an aggregate score or readiness certificate.

User, project and task configuration can change criteria and finding angles.
Disabled entries need reasons. Reports disclose overrides and default, effective and input digests.
Typed evidence separates inspected content, supplied narration, direct calculations, observed output, checked sources, Converge claims and memory. Memory alone cannot support a certain claim.

## Enforcement boundary

The public task CLI binds inputs and configuration to a review revision.
A changed input needs `prepare --refresh` with a reason, which creates a new revision.
Stage records bind their prerequisites, so upstream changes invalidate later records.
The state machine checks each forward exit through the matching stage gate.
Gates validate declarations, identities, references and dispositions.
Independent reviewers judge meaning and quality; a successful gate cannot prove either.

The review keeps supplied outputs unchanged.
Its complete report includes retained, dropped and uncertain candidates, evidence and limits.
Both hosts share the workflow, defaults and completion contract.
