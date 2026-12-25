# test-standard

severities: [must, should]
cutoff: must

## R001 [must]
You must verify a claimed fix or behavior change. Run the relevant check. Read its real output.
Do not state the result from a reading of the code only.

## R002 [must]
You must classify each test failure with the evidence that supports the classification. The evidence is the actual error text or stack trace.
Do not guess the classification from the test name or from a hunch.

## R003 [should]
A script should have at least one runnable example for its own behavior. The behavior can be a CLI flag, an exit code, or a validation rule.
The example should be a worked-through invocation with real output. A written description of the expected behavior is not enough.
This example need not be an automated test.

## R004 [must]
A bug fix must start with a test that reproduces the bug.
The test must fail before the fix. The test must pass after the fix.
Test helpers, fixtures, fake servers, quality gates and test runners need no tests of their own.
When the product is a test tool, test its user-reachable behavior.

## R005 [must]
You must check a change to how a plugin is installed, loaded or cached. Check it in a fresh host session on each affected host.
You must record the real output.
Such a change can be to the manifest, dependencies, hooks, `bin/` script wrappers, or marketplace entries.

## R006 [must]
Test valid caller inputs and common caller mistakes through the affected public CLI.
Verify required output fields, grouped problems, and unchanged persistent state after a refusal.
Cover shared behavior on all supported hosts. Do not test document wording as behavior.
For coordination changes, test default lookup and delivery through the public commands.
Where a change affects seat replacement or retries, check retained work and refusal of the former occupant.
For hook changes, verify the output and unchanged store state. Check the Stop guard with the store lock held.
For planner changes, drive a nonempty slate through successive assignments.

## R007 [must]
Test forced and ordinary transitions separately.
Verify bypassed controls, skipped programs, unchanged validation, and force details in records, prose, and JSON.

## R008 [must]
Compare complete matched tasks when claiming reduced task costs.
Include instruction reads, discovery, action preparation, submissions, errors, and recovery.
Separate measured proxies, observed calls and retries, inferred counts, and unavailable measurements.
Do not count an unavailable measurement as zero.

## R009 [must]
Keep a test if a failure can lose data, give a wrong result, block a user, or grant forbidden access.
Add a test only when no existing test catches that failure.
Delete unreachable cases and duplicate checks. Remove checks for old words, removed formats, or document wording.
Check required fields, exit codes, commands, or unchanged data instead of exact wording.
Merge inputs for the same behavior into one parameter table. Keep representative inputs with clear case names.
For each high-risk deletion, name the remaining test that catches the same failure.
Mark uncertain cases as `delete?`. Record the unknown and ask the maintainer to decide.
Spawn a process only when the test checks the process itself.
