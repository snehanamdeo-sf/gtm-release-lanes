# Salesforce org (quote-to-cash demo)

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
  D --> K["0. lane check<br/>(main's classifier)"]
  K -- "lane too loose" --> X["refused,<br/>org untouched"]
  K --> S["1. deploy settings<br/>(Quotes on)"]
  S --> A["2. deploy force-app/<br/>+ RunLocalTests"]
  A --> R["3. ledger records the release<br/>+ which fields its Apex writes"]
  R --> SEED["first run only:<br/>permission set + seed.apex"]
```

## Run it

```bash
cd release-pipeline/apps/salesforce-org
npm install -g @salesforce/cli
(cd ../.. && pip install -e ./classifier)   # deploy.sh's lane check needs Python 3.11+ with the classifier's deps
scripts/org-login.sh
scripts/deploy.sh 500 ai_assisted "Quote-to-cash demo app"   # "" = use the classifier's lane
sf project convert source --source-dir force-app --output-dir /tmp/mdapi   # what CI checks, no org needed
```

## What's in it

| Path | Holds |
|---|---|
| `force-app/main/default/objects/Quote/` | Discount, approval, list amount and net total fields |
| `force-app/main/default/classes/` | `QuoteDiscountPolicy` + its test |
| `force-app/main/default/triggers/` | `QuoteTrigger` |
| `force-app/main/default/settings/` | `Quote.settings` (turns Quotes on; deployed first) |
| `force-app/main/default/platformEventChannelMembers/` | Change events on Quote, read by the ledger |
| `scripts/` | `org-login.sh`, `deploy.sh`, `apex/seed.apex` (demo account, deal, Q1 to Q4) |

## Lane check

Before anything reaches the org, `deploy.sh` classifies what the deploy changes: `force-app/` now versus the
commit of the last release in the ledger (all of `force-app/` when there is none, or it was deployed with
uncommitted edits). It uses the classifier and policy from `origin/main` (`TRUSTED_REF` to change), through
[`classifier/lane-at-ref.sh`](../../classifier/). A lane looser than the classifier's is refused; with no
lane, the classifier's is used. Untracked files in `force-app/` also stop the deploy, since they would ship
unclassified. The first deploy of this app is `ai_assisted` (Quote fields are financial).

## Honest limits

- The lane check guards against mistakes, not against the person running the script, who can edit it.
  The `release-lane` PR check reports the lane from the base branch's rules but does not block a merge yet.
- The diff base is the last release in *this machine's* ledger (`ledger/live_data/` is local). A release
  deployed from another clone is invisible to it, and deploying over it would revert that release unclassified.
- Only `force-app/` is classified. `scripts/apex/seed.apex`, run on the first deploy, is not.

- Nothing has been deployed to a real org yet. CI only checks that the source converts.
- Apex compiles and its tests run only on deploy.
