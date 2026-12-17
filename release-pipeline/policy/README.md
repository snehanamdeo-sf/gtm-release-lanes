# Policy

**What it is:** the rules that decide a change's lane, as YAML. No code lives here.
The [classifier](../classifier/) loads these files and fails loudly if they don't validate.

| File | Holds |
|---|---|
| [`lanes.yaml`](lanes.yaml) | The 3 lanes, least to most strict, with their gates and rollback. Order matters |
| [`objects.yaml`](objects.yaml) | Object risk tiers: `financial` (quote-to-cash), `sensitive` (access, identity) |
| [`change_catalog.yaml`](change_catalog.yaml) | 13 change types, 18 guards, 3 escalators |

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
