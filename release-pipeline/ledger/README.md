# Release ledger

**The question it answers:** which records did release 418 change, and what were they before?

Salesforce logs who changed configuration. It does not tie a release to the records that release changed. New logic only runs the next time a record is edited, so a bad release keeps changing data for days or weeks. Redeploying old code doesn't undo any of it.

The ledger joins three feeds so that question becomes a query.

```mermaid
flowchart LR
  D["Deploys<br/>(pipeline)"] --> L[("Ledger")]
  C["Record changes<br/>(Change Data Capture)"] --> L
  S["Nightly snapshots<br/>(before-values, formulas)"] --> L
  L --> W["what-changed"]
  L --> F["fix-plan"]
  L --> G["fingerprint"]
  L --> X["silent"]
```

## Try it (no Salesforce org needed)

```bash
cd release-pipeline/ledger
python -m release_ledger releases
python -m release_ledger report 418
python -m pytest -q
```

Python 3.10+, standard library only. Data comes from `mock_data/`.

## The story in the mock data

Release 418 caps quote discounts at 10% whenever a quote is edited. Over two days it fires on three quotes as reps touch them.

| Command | What it shows for 418 |
|---|---|
| `what-changed` | Q1 15→10, Q2 20→10, Q4 25→10, with who triggered each edit |
| `fix-plan` | Q1 and Q4: safe to revert. Q2: **conflict**, because a rep changed it again to 18 |
| `fingerprint` | Quote total 59,550 → 59,750 the next day → 66,150 two days later. The damage keeps spreading |
| `silent` | `Total__c` moved on Q1, Q2, Q4 with no change event (it's a formula), with 418 named as a candidate |

## How attribution works

```mermaid
flowchart TD
  E["Change event"] --> U{"Made by a person?"}
  U -- yes --> N["Not attributed"]
  U -- "no (automation, integration)" --> R{"Any release before it<br/>that writes this field?"}
  R -- no --> N
  R -- yes --> A["Latest such release"]
```

Before-values come from the last snapshot plus every event replayed since, because CDC only carries new values.

## Honest limits

- **Attribution is inference.** It's only as good as each release's `writes` list. Here that list is hand-written in `deploys.json`. A later phase derives it from flow and Apex metadata.
- **CDC doesn't say which automation fired.** Real CDC events show the user whose edit triggered a flow, not the flow. `origin` is a simplification.
- **Fingerprints aren't causal.** They show totals moving around a deploy. Other changes in the window, like the integration updating O1's amount, move them too.
- **Snapshots are daily,** so formula changes are found to the day, not the minute.
- **The fix plan writes nothing.** A data fix is a change too and goes through the pipeline like any other.

## Data shapes

| File | One row is |
|---|---|
| `deploys.json` | a release: `release_id, sha, deployed_at, lane, components[], writes[]` |
| `record_changes.jsonl` | one field change: `object, record_id, field, new_value, changed_at, origin, changed_by` |
| `snapshots.csv` | one field value at a snapshot time |
| `fingerprints.json` | a business total to watch: object, field to sum, optional group-by |

Lane ids match `release-pipeline/policy/lanes.yaml`: `agentic`, `human_in_the_loop`, `ai_assisted`.

## Next

1. Derive `writes` from flow and Apex metadata instead of hand-writing it.
2. Swap mock files for a Salesforce dev org: CDC subscriber plus a nightly snapshot job.
3. Move from SQLite to a warehouse table (DuckDB locally, Snowflake or BigQuery in production).
