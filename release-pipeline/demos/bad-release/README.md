# Bad-release demo

← [Project README](../../../README.md) · Related: uses [apps/salesforce-org](../../apps/salesforce-org/README.md), [ledger](../../ledger/README.md), [classifier](../../classifier/README.md) · Coding agents: [AGENTS.md](AGENTS.md)

**One line:** ship a trigger that quietly rewrites discounts, then ask the ledger exactly which quotes it touched and which ones are safe to put back.

```bash
release-pipeline/demos/bad-release/run_offline.sh     # 2 seconds, no org
release-pipeline/demos/bad-release/run_live.sh        # ~5 minutes, your Developer Edition org
```

## The story

| Time | What happens | Q1 | Q2 | Q3 | Q4 (approved) |
|---|---|---|---|---|---|
| 09:00 | **Release 500**: cap 30% unless deal desk approved | 15% | 20% | 5% | 25% |
| 10:05 | **Release 501** (bad): cap **10%** for everyone, approval check and its test deleted | | | | |
| 10:20–10:50 | Reps move quotes to *In Review*. The trigger rides along on each save | **10%** | **10%** | 5% | **10%** |
| 11:00 | **Release 502**: the fix. Redeploying does not put a single value back | | | | |
| 11:30 | Raj sets Q2 to 18% by hand | | 18% | | |

## What the ledger says about 501 (trimmed output)

```
Records this release changed
  Quote  Q1  Discount__c  15 -> 10   ana
  Quote  Q4  Discount__c  25 -> 10   raj      <- an approved discount, clobbered
  Quote  Q2  Discount__c  20 -> 10   raj

Fix plan (nothing is written)
  revert    Q1  10 -> 15
  revert    Q4  10 -> 25
  conflict  Q2  now 18: changed again since by raj (user). A person decides.

Business fingerprints
  Quote net total  40,700 -> 44,440   (+3,740: the bad release makes revenue look better)

Silent changes
  Net_Total__c moved on Q1, Q2, Q4 with no change event (formula) -> 501 is a candidate
```

Q3 was saved too, but its 5% never moved, so it is not on the list. That is the point: **exactly** the records, not "every quote edited since Tuesday."

The classifier puts 501 in `ai_assisted` because the Apex writes a quote-to-cash object.

## How a change event becomes a ledger row

```mermaid
flowchart LR
  R["Rep saves Q1<br/>Status = In Review"] --> T["QuoteTrigger (release 501)<br/>Discount 15 → 10"]
  T --> E["ONE change event<br/>changedFields: Status, Discount__c<br/>commitUser: ana<br/>no old values"]
  E --> S["subscribe.py<br/>decode bitmap"]
  S --> O{"Discount__c in a release's<br/>write-set AND moved with<br/>a field no release writes?"}
  O -- yes --> A["origin = automation"]
  O -- no --> U["origin = user"]
  A --> L[("ledger")]
  U --> L
  N["snapshot.py<br/>before-values"] --> L
  D["deploy.sh → record_deploy<br/>write-set from Apex"] --> L
```

The write-set comes from the Apex itself (`ledger/release_ledger/writeset.py`): `q.Discount__c = MAX_DISCOUNT` means this release can write `Quote.Discount__c`.

## Live run: what you do once

```bash
cd release-pipeline
apps/salesforce-org/scripts/org-login.sh                 # browser login to your Developer Edition org
pip install -e 'ledger[live]' -e ./classifier            # gRPC/Avro, plus the classifier (deploy.sh's lane check needs it)
apps/salesforce-org/scripts/deploy.sh 500 ai_assisted "Quote-to-cash demo app"   # deploy + seed Q1..Q4
demos/bad-release/run_live.sh
```

`run_live.sh` copies the bad classes in, deploys them as the next release, restores the files right after (a trap does it even on failure), edits the four quotes with the sf CLI, deploys the fix, and prints the report with quote names.

## Honest limits

- **The live path has not run yet.** Offline replay runs the same `cdc.to_rows` code, but gRPC auth, real schemas and timing are untested until the first org run. Likely snags: Quote enablement through `Quote.settings`, and Pub/Sub permissions.
- **Ride-along is a heuristic.** If a rep types 45% and the trigger caps it to 30%, the event shows only `Discount__c`, so it reads as the rep's edit and is never blamed on the release. It misses; it does not mis-blame.
- **The sf CLI plays the reps.** Its client id (`sfdx toolbelt`) is on the human list in `cdc.HUMAN_CLIENTS`. A real integration's client id marks it `integration`.
- **Creates are never attributed.** A create has no before-value to restore.
- **Gap events** (Salesforce dropped field values under load) are logged, not guessed. Take a snapshot to recover.
- **Fixture schema is trimmed** to 9 Quote fields; the real one from `GetSchema` has every field, in the same shape.
