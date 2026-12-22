# 0002. Ledger storage

| | |
|---|---|
| Status | **Proposed, not built.** Leaning: files for local work and CI, hosted Postgres for live use |
| Decision owner | Sneha |
| Related | [index](README.md), [Earned autonomy: where state lives](../../release-pipeline/ledger/EARNED_AUTONOMY.md#where-state-lives-and-who-may-write-it), [0001 Review case log](0001-review-case-log.md) |

**In one sentence:** the ledger keeps its state in plain files today, which works for one machine and
one org; shared or live use needs a database behind a small store interface.

## Context

- **Where state lives now.** `deploys.json`, `record_changes.jsonl` and `snapshots.csv`, in
  `ledger/mock_data/` (committed, a fixed story the tests assert on) or `ledger/live_data/`
  (gitignored, real org data).
- **How it is read.** `release_ledger/store.py` loads the files into an in-memory SQLite database for
  each command and throws it away. There is no store interface; `store.load()` reads the files
  directly.
- **Who writes.** `record_deploy.py` (after each deploy), `subscribe.py` (change events),
  `snapshot.py` (nightly). Each writes files on the machine it runs on.
- **New writers proposed.** Earned autonomy adds an append-only event log (deploys, verdicts,
  pauses) with a different allowed writer per event type. The review case log adds `review_case`
  events from a CI job.

Files break down once more than one machine writes: CI runs don't share a disk, and the change-event
listener runs somewhere other than a laptop.

## Options

| Option | Good for | Cost |
|---|---|---|
| Files + in-memory SQLite (current) | local work, tests, the offline demo | not shared; one writer; no identity |
| SQLite file on one host | one long-running host | still one machine; no per-writer roles |
| **Hosted Postgres (for example Neon or Supabase) behind a store interface** | shared, concurrent writers, one database role per writer, insert-only grants | a service and a credential to run; a driver outside the standard library |
| Warehouse table (DuckDB locally, Snowflake or BigQuery) | joining with finance data | heavier; poorly suited to small appends from a listener |
| Salesforce custom objects | no new infrastructure; sales and ops see it natively | weak audit separation (a release deploys into the same org that holds the log); governor and API limits |
| Append-only files in git | history and review for free | one push identity cannot separate writers; push races; slow to query at volume |

## Decision (leaning, not taken)

1. Add a small store interface (`EventStore` in earned autonomy: `append(event, identity)`,
   `read(since)`), with a file implementation first. Tests and the offline demo keep using files.
2. For live use, a hosted Postgres database behind that interface, with one role per writer (deploy
   path, verdict job, case job, people) and insert-only grants.
3. Salesforce gets at most a read-only mirror for visibility, never the system of record.

Earned autonomy reached the same recommendation independently: per-event-type writers rule out a
single git push identity, and Salesforce storage puts the audit trail inside the system it audits.

**Strongest case against:** Postgres is new infrastructure and a secret for a portfolio demo with a
handful of releases, and it breaks "no service needed to try it". It fails as a choice if nobody runs
it. Mitigation: nothing before live use needs it; the file store covers every offline phase.

## The listener needs a host

`subscribe.py` already supports a bounded run (`--max-seconds`) that resumes from a stored replay id.
Salesforce keeps change events for three days, so a scheduled job every 30 to 60 minutes loses
nothing unless it misses three days. Options:

| Host | Fit | Catch |
|---|---|---|
| Scheduled GitHub Actions job | no new service | scheduled workflows in a public repository are disabled after 60 days without activity; org credentials must stay out of PR workflows |
| Small always-on container (for example Fly.io or Cloud Run) | true streaming | a service to run and monitor |
| Developer laptop | the demo | not shared; stops when the lid closes |

Leaning: a scheduled job, as earned autonomy proposes, with the freshness check failing closed when
the subscriber falls behind.

## Open questions

1. Postgres or a warehouse for live use? Postgres fits appends and per-writer roles; a warehouse
   fits joins with finance data.
2. Where does the replay id live once the listener runs in CI: in the store, or as a workflow
   artifact?
3. Does the ledger stay standard-library only? A Postgres store needs a driver; earned autonomy keeps
   it out of the core by passing parsed data in.
