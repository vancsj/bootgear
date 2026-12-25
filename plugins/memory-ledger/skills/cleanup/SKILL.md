---
name: cleanup
disable-model-invocation: true
description: Remove stale or weak entries from the memory ledger. Use when a person asks for a ledger cleanup.
---

## Inputs and outcomes

Only a person starts this skill. It takes two optional arguments.

| Argument | Effect |
|---|---|
| `all` | Take all entries, not only those added or changed since the last finished cleanup. |
| `yes` | Do not ask before the removal. |

Return one result to the person.

- Cleaned — the report. A run with nothing to remove is also cleaned.
- Declined — the plan. Nothing is removed.
- Stopped — the command or judge that failed, and what is already removed.

## Procedure

Get the absolute Gear path from `cli:gear`. Use these commands under `<gear> --host <host> memory-ledger ledger`.
Each `cleanup` command prints its result and the next command.

1. Run `lint`. Keep the problem count.
2. Run `cleanup start`. Add `--all` for the `all` argument.
   If it skips a ledger with no commit, run the printed `save` command. Then run `cleanup start` again.
   If no entry is in scope, go to step 9.
3. Start two judges. Give each judge the review file, the rule file of each ledger, and the judge rules.
   For a large review file, split it into parts. Give each part to two judges.
   Do not give a judge your opinion or the verdicts of the other judge.
4. Plan to remove a local entry only if both judges say `remove`. Keep all other entries.
   Use the group of the first judge.
   For a shared or deputy entry with two `remove` verdicts, only propose the removal.
5. Search the current project and each path that the person names for `ledger:<slug>`.
   Keep each planned entry that has a match.
6. Show the counts, the groups and examples of each group. Name each rule file that differs from the default.
   Ask once before the first removal. With `yes`, do not ask.
   If the person says no, stop. Do not run `cleanup finish`.
7. Write the plan file, one line for each entry: `group<TAB>slug<TAB>remove<TAB>remove`.
   Run `cleanup remove --plan <file>`. If the plan is empty, go to step 9.
8. Run `lint` again.
9. Run `cleanup finish`.
10. Report:
    - the count and examples of the removed entries for each group
    - each restore command
    - each entry with two different verdicts or an `unsure:` reason
    - each planned entry that stayed, with its reason
    - the proposed removals for the shared and deputy ledgers
    - each rule file that differs from the default
    - the `lint` count before and after

## Rules

Judge rules:

- Apply the rule file of the entry's ledger to the question and the claims.
- Use the `Ref`, `Repo` and `Evidence` lines only to find the source for a truth check.
- Do not run the `Evidence` lines in bulk.
- Do not edit or sign an entry.
- A claim that is no longer true on mainline or in the installed version is a reason to remove.
- Keep a stale entry if one of its answers is true.
- A signature count is not a reason to keep.
- If you are not sure, say `keep`. Start the reason with `unsure:`.
- Return one line for each entry: ledger, slug, `remove` or `keep`, group, and a short reason.
- A group names one removal reason with `a-z`, `0-9` and `-`, for example `stale`.

Safety rules:

- Remove only from the local ledger. For the shared and deputy ledgers, only propose.
- Remove entries only with `cleanup remove`. Do not delete or edit ledger files by hand.
- Do not push.

## Fallbacks

If two judges cannot start, remove nothing. Do not run `cleanup finish`.
If `cleanup remove` refuses the plan, correct the lines that it names. Never add a verdict that a judge did not give.
If another command fails, report its output and stop.
For a missing ledger root, direct the person to the memory-ledger setup skill.

## Host mechanics

Get the absolute path from `cli:gear`. Gear reads the session ID from the environment.
Install a missing `cli:gear` with `/plugin install cli@bootgear` on Claude Code or `codex plugin add cli@bootgear` on Codex.
Read only the current host's section.

### Claude Code

Use `--host claude`. Use two new subagents as the judges.

### Codex

Use `--host codex`. Use two clean `spawn_agent` roles as the judges.

### Pi

Use `pi` for `<host>`. Get Gear from `cli:gear`. Use `bash` for each Gear command.
Use `bootgear_worker_start` with the role `judge`, the task, and a `provider/model` and effort for each judge.
Use `bootgear_worker_status` and `bootgear_worker_wait` with the worker ID. A timeout leaves the worker active.
