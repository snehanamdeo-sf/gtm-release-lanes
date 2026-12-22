# Release ledger

← [Project README](../../README.md) · Related: [deploy.sh](../apps/salesforce-org/README.md#interface-reference) records releases here · [demo](../demos/bad-release/README.md) runs the whole loop · Coding agents: [AGENTS.md](AGENTS.md)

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

- **Attribution is inference.** It's only as good as each release's `writes` list. In `mock_data/` it is hand-written; for live deploys it is parsed from Apex. Flows aren't parsed yet.
- **CDC doesn't say which automation fired.** Real CDC events show the user whose edit triggered a flow, not the flow. Live, `origin` comes from the ride-along rule in `cdc.py`; in the mock it is given.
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

## Against a real org

| Module | Does |
|---|---|
| `record_deploy.py` | After `apps/salesforce-org/scripts/deploy.sh`, appends the release to `live_data/deploys.json`. `writes` comes from the Apex (`writeset.py`) |
| `subscribe.py` | Pub/Sub API → `record_changes.jsonl`. `--replay` runs the same code on recorded events |
| `cdc.py` | Bitmap decoding, value normalizing, and the origin rule. Pure functions |
| `snapshot.py` | SOQL → `snapshots.csv`, for before-values and silent changes |

The whole loop, offline and live: [`demos/bad-release/`](../demos/bad-release/).
`pip install -e '.[live]'` adds gRPC and Avro; nothing else needs them.

## Interface reference

`python -m release_ledger [--data DIR] <command> [release_id]` (default `--data` is `mock_data/`)

| Command | Prints |
|---|---|
| `releases` | every deploy: id, time, lane, summary |
| `what-changed ID` | each record field the release changed: before, after, who triggered it |
| `fix-plan ID` | per record field: `revert` (with the value to restore) or `conflict` (changed again since) |
| `silent` | values that moved with no change event (formula fields), with candidate releases |
| `fingerprint ID` | business totals before and after the deploy |
| `report ID` | all of the above for one release |

`python -m release_ledger.record_deploy --data DIR --release ID --sha SHA --lane LANE [--summary TEXT] [--source force-app] [--deployed-at ISO]`
appends one release to `DIR/deploys.json`, with `writes` parsed from the Apex under `--source`. `--lane` must be a lane id.

Tables built in memory by `store.load()` (schema in `store.py`):

| Table | Columns |
|---|---|
| `deploys` | `release_id` (key), `sha`, `deployed_at`, `lane`, `summary` |
| `deploy_components` | `release_id`, `path` |
| `deploy_writes` | `release_id`, `object`, `field` |
| `record_changes` | `event_id` (key), `object`, `record_id`, `field`, `new_value`, `changed_at`, `origin` (`user`/`automation`/`integration`), `changed_by` |
| `snapshots` | `taken_at`, `object`, `record_id`, `field`, `value` |

The files are the source of truth; the database lasts one command. A repeated `event_id` with identical content is skipped; with different content it fails.

## Next

1. Derive `writes` from Flow metadata too (Apex is done, by pattern match).
2. Run the live demo once and fix what the real QuoteChangeEvent schema breaks.
3. Schedule `snapshot.py` nightly.
4. Move from SQLite to a warehouse table (DuckDB locally, Snowflake or BigQuery in production).
5. Earned autonomy: let ledger verdicts pause the agentic lane per change class. Design only: [EARNED_AUTONOMY.md](EARNED_AUTONOMY.md).
