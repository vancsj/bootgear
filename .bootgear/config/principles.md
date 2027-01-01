0. A principle always holds or gives an agreed direction. State one idea in simple words.
1. If two principles conflict, the earlier one wins.

- Fix the cause and reach the full goal. Among the designs that do, choose the simplest.

## Plugins and skills

- Each plugin installs and works on its own. Claude plugins declare dependencies. Codex skills give a fallback for a missing sibling.
- Reference only Bootgear skills, plugins and tools, host built-ins, and well-known ones from outside this repository. Never reference a local personal skill or plugin.
- A skill uses only the public interface of another skill: name, modes, handbacks and `settings`. It never uses files, internals, installation paths or script flags.
- Built-in state machines, angles and skills fit any project. Project-specific content lives in that project's `.bootgear/config/`.
- Change shared behavior on all hosts in one change. Keep host details in host sections.
- Keep no backward compatibility. Replace a mechanism, its paths, its tests and its data format in one change.
- One coordination store serves a shared host ID.
- Start persistent advisors on demand. The requester chooses the launcher, model and effort.
- A change in a plugin's directory bumps that plugin's version, in the same commit or the next one.

## CLI and enforcement

- Every plugin script is a Gear command, registered in `gear.toml`. Skills, hooks and printed next commands call Gear. Gear finds plugins without a fixed list. A hook that finds no Gear prints setup guidance.
- Only explicit setup installs or changes dependencies. Normal commands and hooks use the prepared runtime.
- Explicit host and session arguments win over the environment. A script resolves relative paths against the caller's folder.
- An operation that a sandbox denies is an environment fault. Add no fallback for it.
- CLI output gives its reader what the next action needs: result, errors, then a next step that this role can run. Start each role brief with its goal.
- Output stays in the context, and every later request pays for it again. Print no history, no closed work, and nothing that this reader wrote or already received. Name the command that reads one record in full.
- Each role reads only its own instruction document. The CLI controls the steps from validated state.
- If a script can check a rule about data or behavior, the script enforces it. Text alone is not enough. The review standard enforces rules about doc content.
- Design, test and review for strong models in normal use. Support valid inputs and common mistakes. Explain errors and allow retries.
- Leave out mistakes that only small models make, invented cases, and a main agent that works around a gate on purpose. A gate only stops a forgotten step.
- File every other real fault, even a rare one. The cutoff decides the repair. Report wording only when it makes a reader take a wrong action.

## Docs and repository content

- Skill docs say what to do, without rationale. A required action can carry a reason of one clause. A detail that only some paths need goes in a reference doc.
- State current behavior. Add a short reason only where a reader needs it. History and design rationale belong in tickets and pull requests.
- `docs/` holds the current design. It has no history, alternatives, open questions, task lists or procedures.
- Never put private information in the repository.
- Write skill docs and spec docs in ASD-STE100.

## Roles and judgement

- An available advisor from another vendor takes the refuter or adversarial role by default. The user can decline.
- A read-only role may read and write memory-ledger entries. Its other write limits stay.
- Give each judge only its brief, request, artefact, evidence and rules. Keep author conclusions, hypotheses, preferred answers and other roles' private reasoning out of the brief.
- Each brief names the principles and standards that apply. Each judge checks the sources itself.
- A claim slate is immutable. Each review visit uses a new slate and copies the claims that it keeps.
- Decide at clarify which artefact the run produces, if any. It is the main object of review.
- A run is authoring when its path produces or changes an artefact. Otherwise it is reviewing.
- Converge decides facts over several passes, until the facts hold. A fact is right or wrong.
- A question without a right answer is a judgement, such as the choice of a solution. `resolve`, `debate` or the deputy decides it, never Converge.
- Refine the artefact after each factual pass and after each judgement.
- Every loop has a limit. Work that the loop cannot close becomes a follow-up.

## General

- A new mechanism must remove more work or risk than it adds.
- Use each concrete challenge to choose the next check that can settle it.
