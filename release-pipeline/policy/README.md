# Policy

← [Project README](../../README.md) · Related: [classifier](../classifier/README.md) reads it · [evals](../evals/README.md) gates changes to it · Coding agents: [AGENTS.md](AGENTS.md)

**What it is:** the rules that decide a change's lane, as YAML. No code lives here.
The [classifier](../classifier/) loads these files and fails loudly if they don't validate.

| File | Holds |
|---|---|
| [`lanes.yaml`](lanes.yaml) | The 3 lanes, least to most strict, with their gates and rollback. Order matters |
| [`objects.yaml`](objects.yaml) | Object risk tiers: `financial` (quote-to-cash), `sensitive` (access, identity) |
| [`change_catalog.yaml`](change_catalog.yaml) | 13 change types, 20 guards, 3 escalators |

```mermaid
flowchart TD
  F["changed file"] --> CT{"change type<br/>first match"}
  CT -- match --> B["base lane"]
  CT -- no match --> HL["human_in_the_loop<br/>(unmatched_lane)"]
  B --> G{"guards<br/>every match"}
  HL --> G
  G --> X["strictest lane wins"]
```

**`agentic` needs a positive match.** It is never a default, and any guard can push a change out of it.

## Changing policy

- A change here is itself a strict-lane change: the classifier tags `release-pipeline/policy/`, `classifier/`, `evals/`, `apps/salesforce-org/scripts/` and `.github/` as `PipelineConfig`.
- After any edit, run the eval gate: `python -m evals --split dev --max-under 0.05` from `release-pipeline/`.
- Tune rules only on misses from `--split dev`. Never read holdout misses.

## Interface reference

The classifier validates these files with pydantic (`classifier/policy.py`). A file that doesn't match fails loudly.

**`lanes.yaml`**

| Key | Type | Meaning |
|---|---|---|
| `lanes[]` | list, least to most strict | position decides which lane is stricter |
| `lanes[].id` | `agentic` \| `human_in_the_loop` \| `ai_assisted` | the id every unit uses |
| `lanes[].name`, `summary` | string | for people |
| `lanes[].gates` | list of strings | the controls this lane promises (not enforced yet) |
| `lanes[].rollback` | string | how a release in this lane is undone |
| `unmatched_lane` | lane id | lane for a file no change type matches |

**`change_catalog.yaml`**

| Key | Type | Meaning |
|---|---|---|
| `change_types[]` | `{id, lane, why, match}` | first match sets the base lane |
| `guards[]` | `{id, lane, why, match}` | every match applies; can only raise |
| `escalators[]` | `{id, why, when, raise_by, min_lane, threshold}` | whole-diff checks; `when` is `test_and_logic_together`, `assertions_removed` or `file_count_over` |
| `match` | all keys optional, all must hold | `types`, `change` (`added`/`modified`/`deleted`), `object_tier`, `only_elements`, `any_elements`, `text_matches` (regex on the path and changed lines), `is_test`, `object_unknown` (a trigger whose object the diff doesn't show) |

**`objects.yaml`**: `tiers: {financial: [objects], sensitive: [objects]}`. Any other object is `standard`.
