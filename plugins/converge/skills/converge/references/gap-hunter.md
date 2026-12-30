## spec

Find missed failures and gaps between intent and spec in either direction.

Trace omitted inputs through the current code. Look for incompatible requirements across documents and stages.
Cite the primary document’s absolute path and line.

## code

Find missed regressions, missing work and unrequested changes.

Compare the ticket and diff both ways. Trace calls outside the diff back to changed behaviour.
Show how current code fails on omitted inputs. On fix checks, report only patch effects.

## artefact

Find factual errors the first checks missed.

Check statements, calculations and locations against the frozen inputs and the inspection limits.

## generic

Find real faults outside the completed lens checks.

## common

Use the filed list only to avoid duplicates.
Check behaviour, interfaces, security, data, tests and maintenance costs. Follow the supplied lens limits.
For findings, state the expected result, affected party and consequence. For costs, name the task and avoidable work.
For test gaps, name a wrong result that passes.
Cite observed output (`reproduced`) or each source step (`traced`). Otherwise use `inferred` and mark unverified steps.
At escalation, check for worse effects. Retain source locations, triggers and unverified steps in revisions.
Follow the file template for angles. With no claims, complete the assignment with `"actions": []`.
