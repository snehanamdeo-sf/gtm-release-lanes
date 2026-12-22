# GTM Release Lanes

A release pipeline for Salesforce revenue systems where coding agents and engineers ship through the
same path. Each change gets a **lane** based on what it touches and how hard it is to undo. After a
deploy, a **ledger** says exactly which records that release changed, and which of them are safe to
put back.

```mermaid
flowchart LR
  A["Agent or engineer<br/>opens a PR"] --> C["classifier<br/>which lane?<br/>(release-lane check)"]
  C --> G["lane gates (not built)<br/>auto-merge / approve / human-led"]
  G --> D["deploy<br/>apps/salesforce-org"]
  D --> L["ledger<br/>which records changed?"]
  L -. "bad release" .-> F["fix plan<br/>revert / conflict"]
```

**Site:** https://snehanamdeo-sf.github.io/gtm-release-lanes/

## Status at a glance

| Part | Works | Not built or not proven |
|---|---|---|
| Lanes and rules (`policy/`) | 3 lanes, object risk tiers, 13 change types, 20 guards | |
| Classifier (`classifier/`) | Diff to lane, offline, 108 tests | LLM reviewer never run against the live API |
| Evals (`evals/`) | 185 labeled diffs; CI blocks when over 5% of dev cases land too loose | |
| Lane enforcement | Each PR gets a `release-lane` check from the base branch's rules; `deploy.sh` refuses a looser lane | The check reports and does not block a merge yet |
| Ledger (`ledger/`) | Attribution, fix plan and fingerprints on mock data and recorded events, 37 tests | Never run against a live org |
| Salesforce app (`apps/salesforce-org/`) | Source converts in CI | Never deployed to a real org |
| Demo (`demos/bad-release/`) | Offline run in about 2 seconds | Live run untested |
| Site (`pages/`) | Built and deployed by CI | |

Eval results (rules only): dev split 2.3% under-classified (3 of 129), holdout 10.7% (6 of 56).
Holdout over-classification is 23.2% (13). Reproduce with `python -m evals --split dev` and `--split holdout`.

## Set up

You need Python 3.11 or newer (the ledger alone runs on 3.10 with the standard library). Use a
virtual environment: Homebrew's Python refuses a system-wide `pip install`.

```bash
git clone https://github.com/snehanamdeo-sf/gtm-release-lanes.git
cd gtm-release-lanes/release-pipeline
python3 -m venv .venv && source .venv/bin/activate
pip install -e './classifier[dev]' -e './evals[dev]' -r ledger/requirements-dev.txt
```

Install editable (`-e`). The classifier reads `policy/` from `../policy` relative to its own folder.

Check everything works without a Salesforce org or an API key:

```bash
(cd classifier && pytest -q)                      # 108 tests
(cd evals && pytest -q)                           # 5 tests
(cd ledger && python -m pytest -q)                # 37 tests, includes the offline demo
python -m pytest -q pages/tests                   # 6 tests
python -m evals --split dev --max-under 0.05; echo $?    # the CI gate, 0 = pass
bash demos/bad-release/run_offline.sh             # the whole loop on recorded data
```

## Where things are

```text
gtm-release-lanes/
├── README.md            you are here
├── AGENTS.md            rules for coding agents (CLAUDE.md points to it)
├── .github/workflows/   CI: classifier+evals, ledger, force-app, pages
├── docs/design/         decision records (proposed, open and accepted designs)
└── release-pipeline/    one folder per unit, each with README.md, AGENTS.md and tests
    ├── policy/              lane rules as YAML
    ├── classifier/          diff → lane
    ├── evals/               labeled diffs → safety metric, CI gate
    ├── ledger/              release → records it changed
    ├── apps/salesforce-org/ the demo org the pipeline deploys
    ├── demos/bad-release/   the whole loop in one script
    └── pages/               the public site (GitHub Pages)
```

Dependencies point one way: `classifier → policy`, `evals → classifier`, `apps → ledger`,
`demos → apps + ledger + classifier`, `pages → evals`. Nothing imports a demo.
`apps/salesforce-org/scripts/deploy.sh` also runs `classifier/lane-at-ref.sh` as a script (no import).

## The three lanes

| Lane | Who writes and approves | Examples |
|---|---|---|
| `agentic` | Agent writes, pipeline merges | help text, new tests, list views |
| `human_in_the_loop` | Agent writes, a person approves | new non-financial field, Case flow, UI |
| `ai_assisted` | A person leads, AI helps | Quote rules, permissions, deletes, CPQ data |

Lanes run from least to most strict. The source of truth is
[`release-pipeline/policy/lanes.yaml`](release-pipeline/policy/lanes.yaml).

## The parts

Each part below says what it does, where it sits in the flow, the design decisions behind it, and its
limits. The unit's own README has the detail.

### Policy: the rules, as data

**Does:** holds every rule that decides a lane, as YAML: the lanes, which objects are risky
(`financial` for quote-to-cash, `sensitive` for access and identity), and a catalog of change types
and guards. No code. [README](release-pipeline/policy/README.md) · [interface reference](release-pipeline/policy/README.md#interface-reference)

**Fits:** read by the classifier at load time. A policy file that doesn't validate stops the
classifier instead of being skipped.

**Design decisions:**
- Rules live in YAML so a reviewer can read a lane change without reading Python.
- `agentic` needs a positive match. A change nobody wrote a rule for gets `human_in_the_loop`, never
  the loosest lane.
- Guards can only raise a lane. The strictest match wins.
- Editing `policy/`, `classifier/`, `evals/`, deploy scripts or `.github/` is itself a strict-lane
  change, because those files decide what everything else is allowed to do.

**Limits:** rules match on paths and changed lines. They don't know what a helper class writes.

### Classifier: which lane does this change need?

**Does:** reads a `git diff` of Salesforce source and returns a lane, with the rule behind each
file's lane. [README](release-pipeline/classifier/README.md) · [interface reference](release-pipeline/classifier/README.md#interface-reference)

**Fits:** the first step after a PR is opened. The `release-lane` check runs it on every PR with the
**base branch's** classifier and policy (`classifier/lane-at-ref.sh`), so a PR can't loosen the rules
that judge it, and posts the lane on the PR. Nothing blocks a merge on that lane yet.

```bash
git diff main...HEAD | python -m classifier          # lane + reasons
git diff main...HEAD | python -m classifier --json   # machine-readable
git diff main...HEAD | python -m classifier --llm    # needs pip install -e './classifier[llm]' and ANTHROPIC_API_KEY
```

**Design decisions:**
- Rules set the floor. Claude, when turned on, is a second reviewer that can only **raise** the lane.
  The final lane is `max(rules, llm)` in `engine.py`, not in the prompt, so text inside a diff can't
  talk the lane down.
- An LLM error, refusal or unparseable answer means "no opinion". It never lowers or passes anything.
- The riskiest file sets the lane for the whole change.
- Anything the parser can't read gets a stricter lane, never skipped.

**Limits:** a trigger whose `trigger X on Object` line the diff never shows takes the strictest
lane, because its object is unknown. A `git diff --relative` path such as `lanes.yaml` can't be told
apart from a file at the repo root, so pipe a full-repo diff. Apex is matched by regex, so a write
through a helper class is invisible.

### Evals: how often does the classifier get it wrong in the dangerous direction?

**Does:** runs the classifier on 185 labeled diffs and reports the under-classification rate (a risky
change put in a looser lane than it needs) and the over-classification rate (extra review work).
[README](release-pipeline/evals/README.md) · [interface reference](release-pipeline/evals/README.md#interface-reference)

**Fits:** CI runs it on every PR that touches policy, classifier or evals, and fails when more than
5% of dev cases come out too loose.

**Design decisions:**
- Under-classification is the safety metric and the only one that gates. Over-classification costs
  reviewer time, so it is reported.
- Cases split 70/30 into dev and holdout by a hash of their id. Rules are tuned only on dev misses.
  Holdout misses are never read, so holdout stays the honest number.
- CI gates on dev, not holdout: gating on holdout would push someone to read its misses and turn it
  into tuning data.
- A naive path-only baseline is printed next to the result (37% under on dev), so the rules have
  something to beat.

**Limits:** the dev bar (5%) sits above today's 2.3%, so up to 3 more dev cases could slip
before CI goes red. 56 holdout cases give a wide interval (roughly 5% to 22% for 6 misses).

### Ledger: which records did release N change?

**Does:** joins three feeds (deploys, record change events, nightly snapshots) so that "which records
did release 418 change, what were they before, and which are safe to revert" is a query.
[README](release-pipeline/ledger/README.md) · [interface reference](release-pipeline/ledger/README.md#interface-reference)

**Fits:** after deploy. `deploy.sh` records each release and the fields its Apex can write. Salesforce
Change Data Capture events come in through `subscribe.py`. Snapshots supply before-values, because
change events only carry new values.

This is not logging. A log says "release 418 deployed". The ledger says "release 418 changed
discounts on Q1, Q2 and Q4; Q1 and Q4 can be put back; Q2 was edited by a rep since, so a person
decides". Salesforce's own audit trail covers configuration changes, and rollback tools in this space
restore metadata. Neither ties a release to the data records it changed.

```bash
cd release-pipeline/ledger
python -m release_ledger releases
python -m release_ledger report 418       # what-changed, fix-plan, fingerprint, silent
```

**Design decisions:**
- Attribution is by rule, not guesswork: a change made by automation is blamed on the latest earlier
  release whose write-set includes that field. A person's edit is never blamed on a release.
- The fix plan writes nothing. A data fix is a change like any other and goes through the pipeline.
- A record changed again after the bad release is a **conflict** for a person, not an automatic revert.
- Standard library only, so it runs anywhere Python 3.10 does.

**Limits:** attribution is inference and only as good as each release's write-set (parsed from Apex;
Flows are not parsed yet). A production class that contains an inner `@isTest` class counts as a
test, so its writes are dropped. Never run against a live org.

**Where its state lives:** plain files, not a database. `deploys.json`, `record_changes.jsonl`
(appended by the subscriber) and `snapshots.csv` sit in `ledger/mock_data/` (committed, a fixed story
the tests assert on) or `ledger/live_data/` (gitignored, real org data). Each command loads them into
an in-memory SQLite database, queries it and throws it away. That works for one machine and one org.
See [Shared ledger storage](#shared-ledger-storage) for what changes when it has to be shared.

### Salesforce app: the thing being deployed

**Does:** a small quote-to-cash SFDX project: Quote discount fields, `QuoteTrigger` calling
`QuoteDiscountPolicy`, a permission set, and change events on Quote, plus the deploy scripts.
[README](release-pipeline/apps/salesforce-org/README.md) · [interface reference](release-pipeline/apps/salesforce-org/README.md#interface-reference)

**Fits:** `scripts/deploy.sh <release_id> [lane] [summary]` deploys, runs Apex tests, and records the
release in the ledger.

**Design decisions:** the app is deliberately small and revenue-shaped, so every lane rule has
something real to fire on. Settings deploy first because Quotes must be turned on before Quote fields
deploy.

**Limits:** never deployed to a real org; CI only checks that the source converts. `deploy.sh` checks
the lane against `origin/main`'s classifier before touching the org and refuses a looser one, but
whoever runs it can edit it, so it guards against mistakes rather than enforcing.

### Bad-release demo: the whole loop in one script

**Does:** ships a trigger that quietly caps every discount at 10%, lets reps edit quotes, deploys the
fix, then asks the ledger which quotes the bad release changed and which can be reverted.
[README](release-pipeline/demos/bad-release/README.md)

```bash
bash release-pipeline/demos/bad-release/run_offline.sh   # about 2 seconds, no org
bash release-pipeline/demos/bad-release/run_live.sh      # about 5 minutes, your Developer Edition org
```

**Design decision:** the offline run replays recorded change events through the same code the live
subscriber uses, so the offline result tests the real decoding and attribution path.

**Limits:** the live path has never run. `run_live.sh` deploys the bad release as `ai_assisted` by
hand rather than using the classifier's answer.

### Site: the public page

**Does:** one static page built from a template. Eval numbers are filled in from the CI run, never
typed. [README](release-pipeline/pages/README.md)

**Fits:** `.github/workflows/pages.yml` builds it on PRs and deploys it to GitHub Pages on `main`.
Vercel is an optional second host for preview URLs.

## Where state lives and what needs credentials

| What | Where | Needs |
|---|---|---|
| Lane rules | `release-pipeline/policy/*.yaml` (committed) | nothing |
| Eval cases | `release-pipeline/evals/seed/`, `evals/dataset/dataset.jsonl` (committed) | nothing |
| Ledger demo data | `release-pipeline/ledger/mock_data/` (committed) | nothing |
| Ledger live data | `release-pipeline/ledger/live_data/` (gitignored) | an org login |
| Org login | the `sf` CLI's own store, alias `gtm-release-lanes` (`scripts/org-login.sh`) | a Salesforce Developer Edition org |
| Claude reviewer | `ANTHROPIC_API_KEY` in your environment | `pip install -e './classifier[llm]'` |
| CI | GitHub Actions; no secrets, no API calls | nothing |

Nothing secret goes in the repo. Deals, quotes and people in the data are invented.

## Roadmap (not built)

Decision records for these and other ideas (review case log, ledger storage, running the lanes on
this repository, lane taxonomy) are in [docs/design/](docs/design/README.md).

### Lane enforcement

Built: the `release-lane` check classifies each pull request with the **base branch's** classifier
and policy and posts the lane, and `deploy.sh` refuses a lane looser than the classifier's.
Not built: making the lane block a merge. That needs a gate a PR can't spoof (a ruleset that
requires this workflow, or labels set only by it) and per-lane approval rules, and production
deploys only from CI on the merged commit. The two items below depend on this.

### Shared ledger storage

Flat files work for one machine and one org. They are not shared across CI runs or hosts, and the
change-event subscriber needs a long-running host.

| Option | Good for | Cost |
|---|---|---|
| Files + in-memory SQLite (current) | local work, tests, the offline demo | not shared; one writer |
| SQLite file | one long-running host | still one machine |
| Hosted Postgres | shared, queryable, concurrent writers | a service and a credential to run |
| Warehouse table (DuckDB locally, Snowflake or BigQuery) | joining with finance data | heavier; poorly suited to appends from a listener |
| Salesforce custom objects | no new infrastructure | the audit trail lives inside the system it audits |
| Append-only files in git | history and review for free | hard to query; merge conflicts on busy days |

Planned direction: keep files and in-memory SQLite for tests and the demo, and add one database for
live use behind a small store interface. The interface does not exist yet (`store.load()` reads the
files directly), and the choice between Postgres and a warehouse is open.

### Earned autonomy

The ledger records which releases needed a data fix. Feeding that back into the lanes would let a
change class earn or lose the `agentic` lane based on its record:

```mermaid
flowchart LR
  C["classifier<br/>change class"] --> R["release ships"]
  R --> L["ledger<br/>clean or bad?"]
  L --> T["autonomy table<br/>per change class"]
  T -- "bad release" --> D["demote to<br/>human_in_the_loop"]
  T -- "N clean releases" --> U["agentic again"]
  D --> C
  U --> C
```

A change class starts with no automatic merges, earns `agentic` after a run of clean releases, and
loses it when one of its releases needs a data fix. This needs lane enforcement first, and a
definition of a bad release that the ledger can compute.

Design (proposed, not built): [`release-pipeline/ledger/EARNED_AUTONOMY.md`](release-pipeline/ledger/EARNED_AUTONOMY.md).

## Contributing

1. Run the setup and checks above. All of them work offline.
2. Pick a unit and read its README. Each unit's tests run on their own; the commands are in its README.
3. Good first changes: a labeled case in `evals/dataset/` for a change type you know, or a guard in
   `policy/change_catalog.yaml` for one of the classifier limits above, with a test.
4. Before a structural change (a new unit, a storage backend, enforcement), open an issue that states
   the strongest case for it, the strongest case against it, and when it would fail.

Coding agents: start at [`AGENTS.md`](AGENTS.md).

## License

[MIT](LICENSE) © 2026 Sneha Namdeo
