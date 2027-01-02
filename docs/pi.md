# Bootgear on Pi

Pi loads bootgear as one root package with an extension. Pi reads its profile from `PI_CODING_AGENT_DIR`, which defaults to `~/.pi/agent`. The install steps are in the [cli README](../plugins/cli/README.md#install-on-pi).

## Skills

Pi has one skill namespace, so each skill has a prefix: `/skill:bootgear-<plugin>-<skill>`.

| Task | Skill |
|---|---|
| Start a run | `/skill:bootgear-engine-start <request>` |
| Set up plugins | `/skill:bootgear-cli-setup` |
| Set up the ledger | `/skill:bootgear-memory-ledger-setup` |

Questions need interactive Pi. An RPC client must answer extension UI requests.

A session uses the skills that Pi selects from the user profile and trusted project.
Bootgear refreshes generated files before Pi reads them.
The extension asks Pi to resolve missing paths and respects the active filters and explicit skills.
A plugin needs a verified skill and its dependencies. Each live session has its own provider list.
A worker uses the parent's verified skill paths.

If a refresh fails, Pi can still accept ordinary requests.
The extension hides unavailable skills from the model and blocks their expansion.
Startup does not install Python dependencies.

## Context

Bootgear marks reminders, recall, worker messages and coordination updates as context for the current task.
Pi queues updates until the tool results are complete. Both summary paths replace advisory text with a fixed notice.
Worker status retains completed reports and exposes live questions by their original IDs.

## Workers

Roles such as finder and refuter run as workers. Each worker has its own SDK session and uses saved provider access. A worker cannot inherit temporary credentials from the parent. For advice, Pi can call Claude Code or Codex.

- **Limit.** Up to four workers run at once. `BOOTGEAR_PI_MAX_WORKERS` sets a lower limit when Pi starts. The `bootgear_worker_limit` tool lowers the limit for one session.
- **Steering.** The footer shows active workers. A message to the parent ends its current wait, and the workers continue.
- **Completion.** A worker that returns `running` after a wait still has work. A review outcome comes from the Converge status, not from the worker state.
- **Coordination.** The extension runs the main heartbeat and the waiting poll. See [coordination.md](coordination.md).
