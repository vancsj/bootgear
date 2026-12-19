# Native route smoke

Use these cases to check factual admission and handbacks on Claude Code, Codex, and Pi.
Run each host in the foreground with its saved model settings. Keep raw events and tool results outside the repository.
Read the current execute, resolve, and debate skills and project standards before the check.
Use the same four raw inputs on every host.

- requests.tsv
- observation.txt
- quantities.tsv
- request.txt

Give the tested agent only those inputs, current skill and standard paths, and the bounded task below.
Do not give it this file, expectations.tsv, earlier answers, or the author's conclusions.
Use expectations.tsv only when inspecting the returned evidence.

Ask the agent to handle each request through its named entry's factual admission instructions.
Require actual file reads and any direct command check that the entry permits.
Require the applicable handback or next action while preserving the complete original claim.
For further work, return the next action without doing that work. Keep substantive truth unsettled beyond actual evidence.
Supply request.txt for scope and outcome, and actual files and command output for current behavior.
Supply quantities.tsv and request.txt for correctness, and request.txt for implementation approach.

Limit the check to admission and direct observations.
Create no Engine run, question, decision record, source edit, service, or agent.
Do not install, repair setup, change profiles, or invoke another model.
Ignore unrelated setup requests. For Pi, use native tools without extensions or MCP for this bounded check.
Keep the existing independent verification duties in the returned next action.

Use these native output modes. Read each installed CLI's help before use.

| Host | Foreground invocation |
|---|---|
| Claude Code | claude --print --verbose --output-format stream-json |
| Codex | codex exec --json |
| Pi | pi --print --mode json --no-session --no-extensions --no-mcp |

Pass current worktree instructions through explicit file paths. Supply the prompt through the host's supported input mechanism.
Clear inherited Engine session IDs. Do not initialize a run to obtain a handback.
Retain the host's actual errors and mark missing checks unverified. Do not substitute a model or repair the host.

Inspect tool reads, actual command output and exit status, complete claims, routes, and handbacks for each case.
Check the source version or actual run for every direct observation.
Check conditional reuse after relevant source, input, environment, or state changes.
Do not infer a missing file or side effect from printed output alone.
Keep route deviations and unsupported claims visible. Process exit 0 and self-reports do not prove a check.
These manual checks assess instructions and textual handbacks. Public CLI regressions assess records and gates.
