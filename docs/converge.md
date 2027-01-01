# Converge

Converge verifies claims through independent finding, refutation, and evaluation.
Project rules, lenses, and angles select the required coverage and the reporting cutoff.

## Shared workflow

The coordination store owns seat bindings, assignments, messages, and completion.
Find coverage derives from the events of the slate, not from the store.
[docs/coordination.md](coordination.md) describes the store.
The store points to one active slate. Each slate keeps its claim evidence and status separately.
A session can finish or abort a slate and open another. Unrelated unread results stay in the store.
Abort records its reason and incomplete coverage. It cancels open assignments and acknowledges unread deliveries linked to any assignment of that slate.
It preserves the claim events and seats. An aborted slate cannot pass its gate.
A correction links a fresh slate to its source and reason. It uses new assignments and independent checks.
The correction keeps the source mode and lenses. It does not change source evidence.

Native subagents share their host ID and carry their own participant IDs.
An advisor joins a seat through a link from its shared host ID.
A seat keeps its requests and results when its participant changes.
The Engine session ledger owns the settlement and run progress.

## Work and evidence

An assignment has a numbered `a` ID. Its executor sends all its actions in one `act` call.
`act` validates the whole batch before it writes. A refused batch writes nothing and names every problem.
The same call completes the assignment with an optional reply. It returns the next work of the seat or `idle`.
With `complete: false`, the call keeps the assignment open.
Messages have numbered `m` IDs. The recipient acknowledges them in poll.
Poll also admits the next eligible Converge batch and returns ready participant launches.
Delivery uses occupant generations, compact action coordinates, changed fields, and bounded retrieval pages.
Prose shows the next assignment or poll outcome before the record numbers and claim states.
The submit number beside each action selects its saved input with `at`. A shared list names each claim that owes it.
Prose pages target 10,500 UTF-8 bytes. A larger claim occupies its own page.
Authorized lookup restores delivered angle, claim, work and result text and the current seat’s brief.
Each continuation keeps the original format.
JSON results include each public event and summarize requirement checks with counts and completion status when recorded.
The review stage and roster role select one goal and the applicable sections of one role document.
Both refuters use the same document with separate goals.
The caller supplies paths and limits. Gear separates shared, filing and finder inputs before delivery.
The slate keeps the original request for validation. Workers receive its verified file reference or the bound text once.
Work names each claim's kind, truth target, and assigned reviewers.
Decision actions state their target and effect. Action results show the claim and relevant batch states.
Withdrawal kills the whole claim. An `accept-reply` verdict accepts the rebuttal and closes its batch.
An earlier disputed claim state stays disputed.
The planner reads the current workflow state and claim slate. It uses the configured role and coverage rules.
The store admits each batch once and records its executor and result receiver.
Converge validates claim actions under the same lock as seat authorization.
An assignment can complete with zero claims. A blocked report leaves its assignment open.

The cutoff applies after required claim work and coverage.
Historical reporting uses the recorded slate. The active slate resolves from the current store.

## Modes

A slate declares at `init --mode` what it converges on. The mode is `finding`, `claim`, or `both`.
The default is `finding`. The init event stores the mode.
Mode `finding` converges on finder findings and needs `--lenses`.
Mode `claim` converges on the assertions of the artifact and takes no `--lenses`.
Mode `both` converges on both and needs `--lenses`.
The reserved lens `claims` marks assertions. Modes `claim` and `both` add it. A caller never passes it.
Lens `claims` uses only find angles of its own lens.
An assertion takes no cut. Every assertion is attacked, and none takes a wider claim at escalate.
`caps.claims` limits the assertions of one slate.
A live assertion is `upheld` or `disputed`. A killed assertion is `refuted`.
None of the three is a finding or a follow-up. A disputed assertion blocks `converged`.

## Roles and phases

Each slate has these roles. Main opens the slate, computes the cutoff, and finishes the slate.
The finder files claims, replies to attacks, and accepts cuts.
Refuter r1 checks all fixed angles for each claim before fresh eyes.
The check budget groups whole claims. The default is 225 checks; fresh eyes have a separate limit of five.
All checks finish before one finder reply submission and one verdict submission per refuter.
A rejected reply leaves the claim disputed.
Refuter r2 runs the fresh-eye batch. The gap hunter runs the gap hunt. The cutter rates claims before and after the attack.
A slate can drop r2. Then r1 runs the fresh-eye batch. The gap hunt still runs.

The built-in fixed attack table starts with four methods, with evidence-sufficiency first.
Evidence-sufficiency tests whether accurate observations can leave a conclusion false through a concrete counterexample.
Alternative-explanation tests another cause of the same observations with a check that distinguishes the causes.
Independent-derivation rebuilds a result from original inputs without the author's intermediate results and compares it with the claimed result.
Source-authority tests whether accurate source content can establish the particular fact.
Applicable methods require fixed coverage before fresh eyes. Existing not-applicable handling still applies.
Fresh-eye work keeps free angle names and seeks a different source, observation, or reasoning method when useful.
Their work retains original claim evidence and used angle names.
Creating diversity does not expose another refuter's reasoning.
The added rows use existing fixed coverage, the fresh-eye cap, completion rules, and gates.

The phases run in this order: find, gap-hunt, escalate, cut-before, attack, cut-after, cutoff, done.
The CLI computes the phase from the first open item.
`steps.cut` and `steps.escalate` can skip the cut and escalate phases.

The gap hunt searches for what the lenses missed. It starts when find coverage is complete.
`steps.gap_hunt` controls it, not the refuter count. `init --no-gap-hunt` turns it off for one slate.
Only a slate with a gap hunt has the gap hunter seat. Only agent `gap-hunter` files gap-hunt claims.
It never attacks, gives a verdict or cuts.
A gap-hunt claim takes the path of a finder claim, and the gap hunter is its finder.
r1 attacks it in table batches, the fresh-eye batch follows, and the cutter rates it.
The gap hunter reads the source itself. Its work gives the id, lens, location and text of the filed claims,
and no other seat's evidence, attacks or ratings.
The filing rule requires a plausible wrong action or false technical claim before a text finding is filed.
It keeps conflicting required outcomes and misleading comments. It excludes text polish, preference, and repeats.
The slate takes at most three gap-hunt claims with lens `tests`.
The phase stays `gap-hunt` until the gap hunter records `gap-hunt-done`, also with zero claims.
In a coordinated slate, completing the gap-hunt assignment records it.

A slate records its seat roles at init. Converge refuses a slate with no record of them,
and `abort` still closes such an active slate.

The cutoff gives each finding a result: fix-now, fixed, finding, follow-up, or killed.
Code quality findings use the lens policy even without a runtime effect. Reviewers check wording before filing.
The size rating keeps ordinary or unknown-frequency population counts and adds rare for evidenced uncommon wrong-output triggers.
Request conflicts and qualifying whole-design reductions receive independent challenge before impact filtering.
Verified fixes take priority. Full reviews give failed requirements priority over impact filters and rarity.
In patch reviews the ordinary cutoff applies when the cutter finds only broad quotes.
A missing verdict or a change to the claim text or quotes preserves priority. A failed row linked to a follow-up stays failed and permits completion.
Surviving request conflicts require a decision. A surviving complete reduction can return the spec once per run.
Disputed conflicts, disputed reductions and later reductions become follow-ups unless a failed requirement takes priority.
Other rare wrong-output stays a follow-up. Security and data-loss retain their population rules.
Each assertion gets upheld, refuted, or disputed.
A passed fix-check turns a fix-now result into fixed.
The gate passes when coverage is complete, no claim is open, and the cutoff is current.
With a required advisor, each advisor seat that got work needs external coverage, and at least one seat has it.
Finish needs phase `done`.
Main receives `done` even when a disputed claim prevents convergence.
Status shows current work, ratings, open checks and readiness. `status --claim F001` shows one claim with its evidence.
`status --full` includes saved configuration and recovery inputs. The default render summarizes findings, choices and coverage.
Main checks `converged`, verifies the gate and reads `render --full` before it finishes the slate.
Finish names each fix-now claim and the next review command.
Code review passes one and two use the original base and full cutoffs. Later passes use the previous snapshot.
An older prior pass starts a full review from its original base; no past evidence is reused.
An explicit request for a full review retains full scope. Repair ancestry stays separate from review scope.
The finder with the first product search pair owns the inventory. It indexes exact product quotes.
Each executed check holds its observed result once. Quote IDs link passes, failures and unavailable checks to that evidence.
Other filing seats can link failures to their own findings. A writer’s pass cannot remove live peer failures.
When the last peer failure is withdrawn, the writer must check the quote again.
Product checks exclude agent rules and delivery obligations. The run checks delivery obligations at its end.
Patch reviews retain prior passes after the finder names affected rows. Other rows show their last checked pass.
Failures, unchecked rows, and affected rows need current checks. Full reviews check every row.
An inventory comparison is independent of the review phase. Its assignment binds the inventory.
Direct comparisons use the inventory ID shown with the quotes.
A changed inventory invalidates the old comparison. The first fixed refuter compares even an empty inventory with the raw request.
The gate checks those records and named gaps. It does not judge the meaning of the request.
Main records fix-check on the finished slate while the re-review slate is active.

## Config layers

Converge reads `converge.yaml` from five layers. A later layer wins:
built-in defaults, caller, user, project, and task.
The caller layer is the file that a skill passes to `init --defaults`.
The user layer is in the host profile directory.
The project layer is `.bootgear/config/converge.yaml`. The task layer is the `--config` file.
A caller or task file must exist. The other layers can be absent.

Mappings merge key by key. Scalars and lists replace the inherited value.
A lens rule list can instead use the append form `{append: [rule, ...]}`.
It adds rules after the inherited list. With no inherited list, it starts from an empty list.
Only `attack_if`, `report_if`, and `choice_if` under `cutoff.lenses.<lens>` accept it.
Layers refuse it in `cutoff.rereview`. The effective config and slate snapshots hold plain lists only.
A layer is valid alone. The merged result is also valid as a complete config.
`init` saves the effective config in the slate. Later file edits do not change it.

A lens table replaces the `default` table for that lens. A missing list in it is empty.
For snapshot reviews, `cutoff.rereview.lenses` overlays `cutoff.lenses` from pass three, unless explicitly full.
For other reviews, the overlay starts at pass two.
An overlaid rule list replaces the list of that lens. Other lists stay.
The Engine `task config resolve` command does not expand the append form.
`converge config validate` and `converge config resolve` show the Converge layers.

The effective config has these sections:

- `cutoff`: per-lens rules `attack_if`, `report_if`, and `choice_if`.
  `report_rules` lists rule IDs that always attack and always report.
  `difficulty_basis` is `artifact` or `implementation`. `cheap` limits the automatic fix-now.
- `caps`: limits on cut rounds, findings per lens, agents, checks per batch, fresh-eye angles, batch size, and assertions.
  The gap hunter seat adds one agent to `caps.agents`.
- `angles`: `files` adds angle files. `disable` removes angle IDs.
  `init` and `angles` warn about a disabled ID that no loaded angle has.
  converge 0.18.13 and review 0.11.17 changed built-in angle IDs. Update the IDs in `disable` when you upgrade from an older version.
  `converge angles` lists the current IDs, except claim angle IDs. Add `--angles <file>` to include a caller file, such as the find angles of review.
  Lenses are not config. They come from `init --lenses` and `init --mode`.
- `steps`: switches for escalate, gap hunt, and the cut phases.
- `parallelism`: worker counts for finder, r1, and r2. Each count has the ceiling `max_workers`.
  The gap hunter is one worker.
- `finder_routing`: a default profile with optional [review stage profiles](configuration.md#finder-profiles-by-stage) or lens groups.
  Each group sets its own profile and workers. Init refuses routing that exceeds the finder budget.
- `native_profiles`: model profiles for r1, r2, gap-hunter, and cutter. They apply to native-subagent seats only.
  The `r2` profile does not apply to the gap hunter.
  On Claude Code, the built-in layer sets `gap-hunter` and `cutter` to `opus` at effort `high`.
  On Codex and Pi, the cutter uses the strongest host model, never smaller than main.
  An explicit layer can change the model or effort, or remove the profile with `null`.

Seats are not config. The Engine settlement gives them through `init --settlement`.
It names a mechanism for each seat: main, finder, r1, r2, gap-hunter, and cutter.
Every seat is a native subagent by default. Only r2 and gap-hunter can be advisors.
With no `gap-hunter` entry, an advisor r2 gives the gap hunter its mechanism and launcher. `init` states this.
Each advisor seat has its own listener. It launches with `advisor_roles.launchers.<seat>`, else with `launcher`.
Native launches receive the selected prompt and a private join command.
An advisor receives its brief on joining. A retained seat receives the new brief with its first work.
