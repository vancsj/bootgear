# review-standard

severities: [must, should]
cutoff: must

Review a Python file or script of 500 lines or more. Check if it holds responsibilities that can move to focused modules.

## R001 [must]
A skill names what it hands back, to whom, and each outcome it can end in. It states the output shape when another skill depends on it.

## R002 [should]
A pointer to a reference doc gives the condition for reading it. Name another skill without `/` or `$`, and never name its files or headings.

## R003 [must]
A plugin that calls another plugin declares the dependency for Claude. Its Codex skill says what to do when the sibling is missing.

## R004 [must]
Shared behavior has the same tests on Claude Code, Codex and Pi. A change updates all of them.

## R005 [must]
Built-in state machines, angles and skills name no skill, path or convention of one project.

## R006 [must]
Validate the whole input before writing. A refused command exits with a clear message, changes nothing and never writes part of the data.

## R007 [must]
A substituted command argument must never read as an option.

## R008 [should]
Help and usage errors show the legal values and one correct example. An unknown subcommand also lists the other subcommands. The provider owns the legal values.

## R009 [must]
Report all problems of the same kind in one message. Name each offending item.
Seat authorization and state changes use the same lock. Compaction reads committed state.

## R010 [must]
`--json` and `--prose` override the default short prose, then `BOOTGEAR_OUTPUT` applies.
A command that completes a workflow step ends with the next step, as a `next` field in JSON. Name only a step that the caller's role can do. Hand other steps to the role that owns them. Show a reminder only when it changes what the caller does next.
A skill does not repeat state-dependent branches, gates or next commands that the CLI prints.
Role work comes from the current saved state, with its evidence, definitions and valid action inputs. Refresh stale work before a retry. Leave evidence and judgment fields for the role to fill.
A generated role command names the role's own executing host, also in delegated work. An ordinary coordination command finds the store and active slate from the current host and seat.
When an advisor launch fails, report the coverage gap and keep the independent role work.

## R015 [must]
The size of a default print depends on the open work, not on the length of the run.

## R011 [must]
Check a claim about a host, tool or flag against its docs or real output before you state it.

## R012 [must]
The repository holds no personal information, company information or local paths. Flag what the script cannot match.

## R013 [must]
A forced transition needs a reason and bypasses workflow controls only. It skips the bypassed gate programs and their fallback transitions.
It keeps role checks, valid destinations, open runs and ledger validation. It records and shows the reason, the destination and the bypassed controls.
Ordinary transitions stay unchanged. Force grants no permission to change or deliver an artefact.

## R014 [must]
Read-only limits apply to the target artefact. Workflow records and the memory ledger stay writable. All other write limits and the independence of the judge stay.
