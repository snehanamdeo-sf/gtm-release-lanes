# Salesforce org (quote-to-cash demo)

← [Project README](../../../README.md) · Related: [ledger](../../ledger/README.md) receives each release · [classifier](../../classifier/README.md) should decide the lane · Coding agents: [AGENTS.md](AGENTS.md)

**What it is:** the app the pipeline deploys. A small SFDX project: Quote discount fields,
a `QuoteTrigger` that calls `QuoteDiscountPolicy`, a permission set, and change events on Quote.

| | |
|---|---|
| Input | a Developer Edition org you log in to once |
| Output | the app deployed, Apex tests run, and the release recorded in [`../../ledger/live_data/`](../../ledger/) |
| Org alias | `gtm-release-lanes` (override with `ORG=...`) |

```mermaid
flowchart LR
  L["scripts/org-login.sh<br/>(once, browser)"] --> D["scripts/deploy.sh 500 lane summary"]
  D --> S["1. deploy settings<br/>(Quotes on)"]
  S --> A["2. deploy force-app/<br/>+ RunLocalTests"]
  A --> R["3. ledger records the release<br/>+ which fields its Apex writes"]
  R --> SEED["first run only:<br/>permission set + seed.apex"]
```

## Run it

```bash
cd release-pipeline/apps/salesforce-org
npm install -g @salesforce/cli
scripts/org-login.sh
scripts/deploy.sh 500 human_in_the_loop "Quote-to-cash demo app"
sf project convert source --source-dir force-app --output-dir /tmp/mdapi   # what CI checks, no org needed
```

## Interface reference

`scripts/deploy.sh <release_id> [lane] [summary]`

| Input | Default | Meaning |
|---|---|---|
| `release_id` | required | the ledger's id for this release |
| `lane` | `human_in_the_loop` | recorded in the ledger as given. **Not checked against the classifier yet** |
| `summary` | empty | one line for `releases` |
| `ORG` env | `gtm-release-lanes` | sf CLI org alias |
| `LEDGER_DATA` env | `release-pipeline/ledger/live_data` | where the release is recorded |

Exits non-zero if either deploy or any Apex test fails (`set -euo pipefail`); the release is then not recorded.

## What's in it

| Path | Holds |
|---|---|
| `force-app/main/default/objects/Quote/` | Discount, approval, list amount and net total fields |
| `force-app/main/default/classes/` | `QuoteDiscountPolicy` + its test |
| `force-app/main/default/triggers/` | `QuoteTrigger` |
| `force-app/main/default/settings/` | `Quote.settings` (turns Quotes on; deployed first) |
| `force-app/main/default/platformEventChannelMembers/` | Change events on Quote, read by the ledger |
| `scripts/` | `org-login.sh`, `deploy.sh`, `apex/seed.apex` (demo account, deal, Q1 to Q4) |

## Honest limits

- Nothing has been deployed to a real org yet. CI only checks that the source converts.
- Apex compiles and its tests run only on deploy.
