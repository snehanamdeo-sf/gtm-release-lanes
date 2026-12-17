# GTM Release Lanes

A release pipeline for Salesforce revenue systems where coding agents and engineers ship through the
same path. Each change gets a **lane** based on what it touches and how hard it is to undo. After a
deploy, a **ledger** says exactly which records that release changed, and which of them are safe to
put back.

```mermaid
flowchart LR
  A["Agent or engineer<br/>opens a PR"] --> C["classifier<br/>which lane?"]
  C --> G["lane gates (not built)<br/>auto-merge / approve / human-led"]
  G --> D["deploy<br/>apps/salesforce-org"]
  D --> L["ledger<br/>which records changed?"]
  L -. "bad release" .-> F["fix plan<br/>revert / conflict"]
```

**Site:** https://snehanamdeo-sf.github.io/gtm-release-lanes/

## Status at a glance

| Part | Works today | Not built or not proven |
|---|---|---|
| Lanes and rules (`policy/`) | 3 lanes, object risk tiers, 13 change types, 18 guards | |
| Classifier (`classifier/`) | Diff to lane, offline, 51 tests | LLM reviewer never run against the live API |
| Evals (`evals/`) | 185 labeled diffs; CI blocks when over 10% of dev cases land too loose | |
| Lane enforcement | | Nothing checks the lane in CI, and `deploy.sh` accepts any lane it is given |
| Ledger (`ledger/`) | Attribution, fix plan and fingerprints on mock data and recorded events, 31 tests | Never run against a live org |
| Salesforce app (`apps/salesforce-org/`) | Source converts in CI | Never deployed to a real org |
| Demo (`demos/bad-release/`) | Offline run in about 2 seconds | Live run untested |
| Site (`pages/`) | Built and deployed by CI | |

Eval numbers today (rules only): dev split 2.3% under-classified (3 of 129), holdout 10.7% (6 of 56).
Holdout over-classification is 21.4% (12). Source: `python -m evals --split dev|holdout`.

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
(cd classifier && pytest -q)                      # 51 tests
(cd evals && pytest -q)                           # 4 tests
(cd ledger && python -m pytest -q)                # 31 tests, includes the offline demo
python -m pytest -q pages/tests                   # 6 tests
python -m evals --split dev --max-under 0.10; echo $?    # the CI gate, 0 = pass
bash demos/bad-release/run_offline.sh             # the whole loop on recorded data
```

## Where things are

```text
gtm-release-lanes/
├── README.md            you are here
├── AGENTS.md            rules for coding agents (CLAUDE.md points to it)
├── .github/workflows/   CI: classifier+evals, ledger, force-app, pages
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

**Fits:** the first step after a PR is opened. Today you run it by hand; nothing in CI acts on its
answer yet.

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

**Limits (reproduced on main, 2026-12-17):** `delete [SELECT ...]`, `merge a b;` and
`Database.merge(...)` get `human_in_the_loop` instead of `ai_assisted`. A trigger edit that doesn't
touch the `trigger X on Object` line loses its object. A `diff --cc` section after a `diff --git`
section is dropped, and `git diff` with mnemonic or no prefixes breaks pipeline-file detection.

### Evals: how often does the classifier get it wrong in the dangerous direction?

**Does:** runs the classifier on 185 labeled diffs and reports the under-classification rate (a risky
change put in a looser lane than it needs) and the over-classification rate (extra review work).
[README](release-pipeline/evals/README.md) · [interface reference](release-pipeline/evals/README.md#interface-reference)

**Fits:** CI runs it on every PR that touches policy, classifier or evals, and fails when more than
10% of dev cases come out too loose.

**Design decisions:**
- Under-classification is the safety metric and the only one that gates. Over-classification costs
  reviewer time, so it is reported.
- Cases split 70/30 into dev and holdout by a hash of their id. Rules are tuned only on dev misses.
  Holdout misses are never read, so holdout stays the honest number.
- CI gates on dev, not holdout: gating on holdout would push someone to read its misses. Decided by
  Sneha, 2026-12-10.
- A naive path-only baseline is printed next to the result (37% under on dev), so the rules have
  something to beat.

**Limits:** the dev bar (10%) sits well above today's 2.3%, so up to 9 more dev cases could slip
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
Flows are not parsed yet). `writeset.is_test` treats a class with `@isTest` in a comment as a test
and drops its writes. Never run against a live org.

**Where its state lives today:** plain files, not a database. `deploys.json`, `record_changes.jsonl`
(appended by the subscriber) and `snapshots.csv` sit in `ledger/mock_data/` (committed, a fixed story
the tests assert on) or `ledger/live_data/` (gitignored, real org data). Each command loads them into
an in-memory SQLite database, queries it and throws it away. That works for one machine and one org.
See [Design notes](#design-notes-proposed-not-built) for what changes when it has to be shared.

### Salesforce app: the thing being deployed

**Does:** a small quote-to-cash SFDX project: Quote discount fields, `QuoteTrigger` calling
`QuoteDiscountPolicy`, a permission set, and change events on Quote, plus the deploy scripts.
[README](release-pipeline/apps/salesforce-org/README.md) · [interface reference](release-pipeline/apps/salesforce-org/README.md#interface-reference)

**Fits:** `scripts/deploy.sh <release_id> [lane] [summary]` deploys, runs Apex tests, and records the
release in the ledger.

**Design decisions:** the app is deliberately small and revenue-shaped, so every lane rule has
something real to fire on. Settings deploy first because Quotes must be turned on before Quote fields
deploy.

**Limits:** never deployed to a real org; CI only checks that the source converts. `deploy.sh` takes
the lane as a free argument (default `human_in_the_loop`) and does not check it against the classifier.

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

## Design notes (proposed, not built)

These are directions under discussion. None is built, and Sneha decides before any of them lands.

### 1. Enforce the lane

Today the lane is printed and then ignored. The proposal: a CI job classifies each PR with the
**base branch's** classifier and policy (so a PR can't loosen the rules that judge it) and posts the
lane as a check. `deploy.sh` refuses a lane looser than the classifier's. Everything below depends on
this.

### 2. Where the ledger should live once it is shared

Flat files work for one person and one org. They don't survive across CI runs or machines, and the
change-event subscriber needs a host that stays up.

| Option | Good for | Cost |
|---|---|---|
| Files + in-memory SQLite (today) | local work, tests, the offline demo | not shared; one writer |
| SQLite file | one long-running host | still one machine |
| Hosted Postgres | shared, queryable, concurrent writers | a service and a secret to run |
| Warehouse table (DuckDB locally, Snowflake or BigQuery) | joining with finance data; the ledger README's current plan | heavier; not built for appends from a listener |
| Salesforce custom objects | no new infrastructure | the audit trail lives inside the system it audits |
| Append-only files in git | history and review for free | awkward to query, merge conflicts on busy days |

Judgment: keep files and SQLite for tests and the demo, and add one database for live use behind a
small store interface. That interface does not exist yet: `store.load()` reads the files directly.
Postgres versus a warehouse is open.

### 3. Earned autonomy

The ledger already knows which releases were bad. The proposal is to feed that back into the lanes:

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
loses it as soon as one of its releases needs a data fix. The idea follows Red Hat's "earned
autonomy" write-up (December 2026). It needs lane enforcement first, and a definition of "bad
release" that the ledger can compute.

## Picking this up

1. Run the setup and checks above. All of them work offline.
2. Read [`AGENTS.md`](AGENTS.md). Its rules apply to people too: evaluate a change before making it,
   one unit per commit, CI green at each commit, docs updated with the code.
3. Pick a unit, then read its README and AGENTS.md. Each AGENTS.md has the exact test command.
4. Good first changes: a new labeled case in `evals/dataset/` for a change type you know; a guard in
   `policy/change_catalog.yaml` for one of the classifier limits above, with a test.
5. Anything structural (a new unit, a new storage backend, enforcement) starts as a written proposal:
   the strongest case for it, the strongest case against, and when it fails.

## License

[MIT](LICENSE) © 2026 Sneha Namdeo
