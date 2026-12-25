# memory-ledger

memory-ledger is an append-only store of settled questions. Each entry is keyed by the
question it answers, and each answer carries the checks that re-establish it. AI sessions
re-run those checks and sign the result; confidence is computed from the signatures. It is
not a note store.

An entry must pass one test. Will an agent on a different task run into this while it works?
If not, do not write it.

An evidence check was chosen because it passes. A second run confirms the check, not the claim. A session therefore also tries one check that could disprove the claim.

## Components

| Part | Role |
|---|---|
| `plugins/memory-ledger/scripts/ledger.py` | CLI. Read: `resolve`, `show`, `list`. Write: `new`, `rival`, `vote`, `add-evidence`, `set-repo`, `promote`. Signatures: `sign`, `refute`, `assert`, `hash`. Upkeep: `lint`, `save`, `audit`, `rules`, `cleanup`, `doctor`, `resolve-roots`, `selftest`. Deputy ledger: `deputy-index`, `deputy-preference` |
| `plugins/memory-ledger/gear.toml` | Registers the ledger command and native hook handlers. |
| `scripts/ledgerlib/` | `config` (roots), `constants` (tunables), `context`/`identity` (host, signer), `model` (hash, confidence, refs), `store` (parsing, identity cache), `scoring` (resolver), `read`, `write`, `signatures` (sign, refute, assert), `gates` (write-time checks), `lint`, `gitops` (save), `audit`, `doctor`, `rules` (per-ledger WHAT-BELONGS.txt), `cleanup` (scope, removal, marker), `preference` (deputy commands), `selftest`, `nudge` |
| `skills/ledger/` | Usage skill; `references/mechanics.md` (commands, formats), `references/judgement.md` (choosing, verifying, contesting) |
| `skills/cleanup/` | Cleanup that only a person starts: two judges, consent and report |
| `skills/setup/` | Checks dependencies, creates both ledgers, wires the config; asks before any write outside the ledgers |
| `hooks/` | `nudge.py` (Claude) and `codex_nudge.py` (Codex), thin adapters over `ledgerlib.nudge` |

## Roots and config

![Portable facts go to the shared ledger, machine facts to the local ledger, and user decisions to the deputy ledger](../assets/memory-ledger-placement.svg)

The **shared** ledger can have a remote that reaches the team; the **local** ledger never leaves
the machine. They are separate git repositories, not folders in one, because history is
append-only: a local fact committed to a repo that later gains a remote cannot be removed.

- **Roots.** First set wins, per ledger: `--root`/`--local-root`, then
  `$LEDGER_ROOT`/`$LEDGER_LOCAL_ROOT`, then `memory.root`/`memory.local_root` in the config
  file, then `~/.memory-ledger/shared` and `~/.memory-ledger/local`. The deputy root
  (`--deputy-root`, `$LEDGER_DEPUTY_ROOT`, `memory.deputy_root`, default
  `~/.memory-ledger/deputy`) is opened only when a command names it, or by `cleanup`. The `deputy` plugin reads only
  `$LEDGER_DEPUTY_ROOT` or the default, not `memory.deputy_root`. Relative paths resolve
  from the caller's cwd.
- **Config file.** The first that exists of `./.memory-ledger/config.yaml`,
  `./.bootgear/config.yaml`, `~/.memory-ledger/config.yaml`, `~/.bootgear/config.yaml`. Flat
  YAML, one level of nesting; it may also set `repo` and `ref`.
- **Invariants.** The shared and local roots must differ. The deputy root must differ from
  both. Otherwise the CLI refuses. A root missing on disk is skipped. `new` requires exactly
  one of `--shared`, `--local` or `--deputy`, with no default; with only one ledger open, it
  writes there. Slug commands look in both ledgers. A slug in both is an error, never a
  first match: the command refuses, and `lint` reports it as `TWO-HOMES`.
- **Capability status** (`doctor --json`): `configured` when the shared root is a git repo,
  the local root is absent or a git repo, and the roots differ; `unconfigured` when there is
  no config file and no root exists; `broken` otherwise.

## Entry model

An entry is one Markdown file, `<root>/<folder>/<slug>.md`. Every folder has an
`_about.md`, an ordinary entry answering "What belongs here?".

```markdown
# example/area/topic
Q: Does the example project ship an example config file?
alt_terms: sample config

## a1 · yes, example.cfg at the root       conf 0.49 · checked <date>
Because: the example loader reads it.
Evidence: test -f example.cfg
    ✓ aaaa1111    <date>  h=abc123  e=1  (author)
    ✓ codex:bbbb2222  <date>  h=abc123  e=1
    ✗ cccc3333    <date>  h=abc123  e=1
    > example.cfg: No such file or directory
```

- **Identity** is the question. The resolver scores only `Q:`, the slug and `alt_terms`;
  `USE:` redirects to a canonical slug.
- **Answer** `aN`: a one-sentence claim, `Because:`, one or more `Evidence:` lines (a shell
  command or `<Tool>: <query>`), optional `Repo:` (the checkout the checks run in), optional
  `Ref:` (a branch, for code-scoped claims), optional `Asserted:`. The body is immutable and
  ids are never reused (max + 1), because answers cite each other by id.
- **Hash.** `h=` is the first 6 hex characters of sha256 over claim, `Because:` and `Ref:`.
  Editing any of them voids every signature on the answer; restoring the bytes restores
  them. `Evidence:`, `Repo:` and `Asserted:` are outside it, so `add-evidence` voids nothing;
  `lint` reports a replaced check as `EVIDENCE-REWRITTEN`. `e=N` is how many checks the
  answer had when signed, and a `>` block is that run's recorded output.
- **Signer** is the AI session, never the human. Claude: the first segment of
  the session id, overridable by `--as`. Codex: exactly
  `codex:<session_id>`. The CLI reads the session id from the environment:
  `BOOTGEAR_SESSION_ID`, else the session variable of the declared host.
  Pi uses `PI_SESSION_ID` and signs as `pi:<session_id>`.
  Claude and Codex check their own session variable first, then the other one. `--session-id`, placed before the subcommand,
  overrides it; the environment normally supplies it. `--as` may be omitted, and an
  unsafe session id or conflicting `--as` is rejected. Standalone or gear:
  `--as`, else the same session sources. The host is
  `--host`, else `$BOOTGEAR_HOST`, else the host whose session variable is set.
  With several set, it is the nearest `claude`, `codex` or `pi` parent process, else Claude.
  With neither set, it is standalone.
- **Write gates.** `new` and `rival` run each shell check (180 s timeout) and report the
  result without refusing on it, then record the author's `✓ (author)`. They refuse a claim
  over 40 words and (on `new`) a blatant restatement of an existing question. `new`,
  `rival`, `add-evidence` and `promote` refuse, on any write not to the local or deputy
  ledger, an evidence path that is absolute or `~`-relative, except fixed system paths (`/usr/`,
  `/etc/`, …) and tool caches (`~/.cache/`, `~/.m2/`, …). `--force` / `--anyway` override.
  `new`, `rival` and `set-repo` refuse a machine-path `Repo:` on a shared answer; `--force`
  overrides, on `set-repo` too.

## Confidence

```
conf = min(round((1 − 0.70 × 0.55^yes) × 0.80^no, 2), 0.99)
```

- `yes` and `no` count valid `✓` and `✗` from sessions other than the author.
  A signature is valid when its `h=` matches the current body.
- One session, one vote per body: signing again from the live session rewrites its own
  line, and `refute <signer>` casts an opposing vote with its output, never striking one.
- Anchors: author alone 0.30, one independent `✓` 0.61, two 0.79. Bands (unconfirmed
  < 0.45 ≤ confirmed ≤ 0.75 < well-confirmed) describe corroboration; nothing is hidden.
- `✓` and `✗` on one body is `SPLIT`: the check depends on something it does not name. It
  is a finding about the check, not a veto.
- `1.00` comes only from `assert`, a human's ruling on a question no check can settle. It
  writes `Asserted: <git user.name> <date> — <why>` and pins the header while signatures
  keep counting; `--clear` lifts it.
- The `conf`/`checked` header is a cache that `sign`/`refute` rewrite and `lint --fix`
  recomputes.

## Rivals and scope

![Two answers to one question stay side by side with their own votes](../assets/memory-ledger-rivals.svg)

- **Rival.** An answer that contradicts, narrows or corrects another is a new answer on the
  same question, starting at 0.30 with no inherited votes. `--keep-evidence aN` copies the
  disputed answer's checks. Nothing supersedes anything; the reader runs the checks.
- **Branch claims.** `Ref:` state is `live`, `merged`, `missing` or `unknown`, measured
  against the mainline: `origin/HEAD`, else the first of `origin/main`, `origin/master`,
  `main`, `master`; `ref`/`$LEDGER_REF` override. `promote` re-scopes a landed branch claim
  by adding a mainline answer and leaves the original intact.

## Retrieval

`resolve` lowercases, drops stopwords (negations included, since polarity belongs to the
answer) and stems the query, then scores entries by rarity-weighted query coverage. Output
order: `EXACT` (stops there), `UNKNOWN` terms, candidate `FOLDER` blocks cut at the largest
score gap (at least two kept), then a `MINT` slug. Scoring reads `.ledger-cache.json` in each
root: identity only (slug, question, tokens), validated by a filesystem stamp rather than
git, replaced atomically, never committed.

## Save and commit

`save` owns all git work. It runs `lint --fix`, then commits each ledger separately (never
one commit spanning both; a failure in one does not skip the other). It stages every entry
with `git add -f` so no ignore rule can hide one, plus `add -u` for deletions. After
committing it fails if any `.md` on disk is missing from the commit or the cache was
committed. With a remote it pushes; on rejection it runs `pull --rebase` and retries once,
otherwise the commit stays local. No branches, no force-push. It warns when the shared
ledger has no remote or carries unportable evidence paths.

## Cleanup

Only a person starts a cleanup. The skill owns judgment and consent; `cleanup` owns the mechanical steps.
The scope is the entries added or changed since the last finished cleanup, or all entries.
Two independent judges apply the ledger's rule file, and only two `remove` verdicts permit removal.
Removal happens only in the local ledger, one local commit per group, with no push.
Asserted, linked and cited entries stay, as do entries that changed after the start.
A `USE:` redirect counts as a link.
The marker is a git tag in each ledger. `cleanup finish` moves it; there is no state file.

## Nudge hook

Observed `PreToolUse` callbacks drive two independent clocks for each actor.
The first observed attempt of an actor starts both clocks and emits no query reminder.
Query time is the latest of three times: the first attempt, the last lookup, and the last query reminder.
An investigation attempt emits a query reminder when 300 seconds have passed since query time.
Visible `resolve` or `show` attempts renew only query time, silently, even before later failure or denial.
Ledger help and bookkeeping emit no reminder. CLI results never update hook clocks.

The first observed attempt starts recording time. After 1,260 seconds, the next non-ledger attempt emits recording.
Recording reviews the actor's whole available session for verified facts that pass the write test.
Both due messages share one context envelope. Tools and permission handling remain unchanged.
Context reaches the next model request; the selected tool still runs.

Locked, atomic JSON files preserve actor clocks across compaction.
Keys use host, session, and native agent ID, else opaque transcript path, else root fallback.
The hook never reads transcripts. Anonymous ephemeral Codex reviews can share fallback clocks.
Codex hosted tools, raw Custom and ToolSearch payloads, and write_stdin can omit callbacks.
Nested Function or MCP calls remain eligible when they emit their own callbacks.
No reminder fires during a long call; the next observed attempt checks elapsed time.

## Host differences

| | Claude | Codex | Pi |
|---|---|---| --- |
| Entry point | `cli:gear`, then `--host claude memory-ledger ledger` | `cli:gear`, then `--host codex memory-ledger ledger` | `cli:gear`, then `--host pi memory-ledger ledger` |
| CLI setup | `cli` dependency installs with the plugin | Install `cli@bootgear` before using the plugin | Pi setup includes CLI |
| Signer | first segment of the session id, or `--as` | `codex:<id>` from the session sources; `--as`, if given, must equal it | `pi:<id>` from the full session ID. Any `--as` must match. |
| Manifest | `.claude-plugin`, `hooks/hooks.json` | `.codex-plugin`, `hooks/codex-hooks.json` | Root Pi package and CLI extension |
| Hook status output | `additionalContext` | `systemMessage`; the hook first validates the session id and stays silent if it is invalid | Native context |

`gear.toml` also exposes the CLI as the gear command `ledger`. Ledger files, formats and
computations are identical on every host.
