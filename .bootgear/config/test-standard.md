# test-standard

severities: [must, should]
cutoff: must

## R101 [must]
Run the relevant check for a claimed fix or behavior change and read its real output.

## R102 [must]
Classify each test failure. Cite its error text or stack trace.

## R103 [must]
A bug fix starts with a test that fails before the fix and passes after it.
Test helpers, fixtures, fake servers, quality gates and test runners need no tests of their own. When the product is a test tool, test its user-reachable behavior.

## R104 [must]
Check a change to how a plugin, its dependencies or its hooks install, load or cache in a fresh session on each affected host. Record the output.

## R105 [must]
Test valid inputs and common mistakes through the public command. Check required output fields, grouped problems, and unchanged stored state after a refusal. Do not test wording.
For a coordination change, test default lookup and delivery. Where it affects seats or retries, check the retained work and the refusal of the former occupant.
For a hook change, check the output and the unchanged store. Hold the store lock for the Stop guard test.
For a planner change, drive a nonempty slate through successive assignments.

## R106 [must]
Test forced and ordinary transitions separately. Check the bypassed controls, the skipped programs, the unchanged validation, and the force details in records, prose and JSON.

## R107 [must]
A cost claim compares complete matched tasks, with instruction reads, errors and recovery. Name what was not measured. Never count it as zero.

## R108 [must]
Keep a test if its failure can lose data, give a wrong result, block a user or grant forbidden access. Add one only when no existing test catches that failure.
Delete unreachable cases, duplicates, and checks for wording or removed formats. Merge inputs for the same behavior into one table.
Before you delete a high-risk test, name the test that catches the same failure. If you are not sure, ask the maintainer.
Spawn a process only when the test checks the process itself.
