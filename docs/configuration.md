# Configuration

Project settings are in `.bootgear/config/`. People own these files and commit them with the project. If a file is absent, the default applies.

User settings are in the host profile: `~/.claude`, `~/.codex` or `~/.pi/agent`. `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `PI_CODING_AGENT_DIR` change these paths.

## Rules for the agents

| File | Used by | Purpose |
|---|---|---|
| `principles.md` | `engine`, `spec`, and the roles of other plugins | Constraints on all work. User, project and task principles merge, and the task wins a conflict. The user layer is `principles.md` in the host profile. If that folder has no such file, or the file cannot be read, the file in the default profile folder applies. An empty file in the host profile folder still counts, so no user principles apply. |
| `review-standard.md` | `review`, `spec`, `engine` | Review rules with severities and a cutoff. |
| `test-standard.md` | `test`, `review`, `spec`, `engine` | Test rules in the same format. |

A standard lists `severities:` and `cutoff:`, then one heading for each rule: `## R### [severity]`.

## Workflow

| File | Used by | Purpose |
|---|---|---|
| `state-machine-<task_type>.yaml` | `engine` | Replaces the whole built-in workflow of that task type. See [state-machine.md](state-machine.md). |
| `debate-parties.yaml` | `engine` | Native writers and debate parties. |
| `converge-seats.yaml` | `engine` | Which roles run on this host or through an advisor. `seats.gap-hunter` follows an advisor `seats.r2` when absent. |
| `artefact-review.yaml` | `engine` | Criteria for an artefact review. |
| `cutoff-one-user.yaml` | `engine` | Cutoff for the triage of a problem that affects one user. |
| `converge.yaml` | `converge` | Cutoff, angles, limits and workers. See [converge.md](converge.md#config-layers). |
| `self-review.json` | `review` | Settings for the author self-review. |
| `deputy.yaml` | `deputy` | How often the reminder to ask `deputy` appears. |

Most YAML settings have layers: defaults, user, project, then an optional task file. A later layer wins. Mappings merge, and lists and single values replace the earlier value. `converge.yaml` can also append to a rule list.

### Engine role models

`debate-parties.yaml` takes optional settings for native work. This example uses Claude Code.

```yaml
native_profiles:
  spec-author: {model: opus, effort: high}
  impl: {model: sonnet, effort: high}
parties:
  independent-reviewer: {mechanism: native_subagent, model: opus, effort: high}
```

The user, project and task layers merge by field. Engine saves the result for the run.
Recall gives each configured role its native launch arguments. Omitted settings use host defaults.
Claude Code uses Agent aliases. Pi model IDs use `provider/model`. The Pi effort `"off"` needs YAML quotes.
Main keeps its session model and writes the spec unless a spec author is configured.
One configured author resumes for all spec changes. The implementation profile also applies to repairs.
Native parties use their settings in every debate. Advisor launchers select advisor models.
The party `profile` label is informational. Converge worker settings remain separate.

### Finder profiles by stage

In `converge.yaml`, `finder_routing` requires a `default` profile. Optional `spec` and `code` profiles select the finder for each review stage.
Each profile uses the host’s model ID and effort. This example uses one Claude Code finder.

```yaml
parallelism: {finder: 1}
finder_routing:
  default: {model: sonnet, effort: medium}
  spec: {model: opus, effort: high}
  code: {model: sonnet, effort: high}
```

A stage profile covers every lens, including `claims`. A stage without a profile uses `default`.
Direct calls without a stage also use `default`.
Layers merge profile fields by key. The merged profiles must include both `model` and `effort`.
Stage profiles and nonempty lens `groups` cannot coexist. A later layer can clear inherited groups with `groups: []`.
With stage profiles, `config resolve` and the finder seat list show both effective profiles.

## Project skills

A project skill can replace `spec`, `test` or `review`.

- **In an engine run:** `clarify` asks which skills to use, and records them in the settlement.
- **Standalone:** the plugin uses a project skill that fits the task.

The project skill must return the same result as the skill that it replaces.

## Ledger paths

`memory-ledger` reads the first `config.yaml` that exists, in this order: `.memory-ledger/` and `.bootgear/` in the project, then the same folders in the home directory. See [memory-ledger.md](memory-ledger.md#roots-and-config).

`LEDGER_DEPUTY_ROOT` moves the deputy ledger. Both `memory-ledger` and `deputy` read it. `deputy` does not read `memory.deputy_root` from the config file.
