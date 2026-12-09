# Agent-ready release pipeline (Salesforce)

One path to production for agents and engineers. Each change gets a **lane** based on what
it touches and how hard it is to undo. Design doc: *Agent-Ready Release Pipeline* (artifact).

| Bucket | What it is | Status |
|---|---|---|
| [`policy/`](policy/) | Lanes, object risk tiers, change catalog as YAML | ✅ |
| [`classifier/`](classifier/) | Diff → lane. Rules set the floor, LLM can only raise it | ✅ |
| [`evals/`](evals/) | Labeled diffs → under-classification rate | ✅ seed set |
| [`ledger/`](ledger/) | Release → records it changed. Change-event subscriber, snapshots | ✅ mock + offline replay, live untested |
| [`apps/salesforce-org/`](apps/salesforce-org/) | Quote-to-cash demo org: discount fields, `QuoteTrigger` → `QuoteDiscountPolicy` | ✅ builds locally, not yet deployed |
| [`apps/salesforce-org/scripts/`](apps/salesforce-org/scripts/) | `org-login.sh`, `deploy.sh` (deploys, then records the release in the ledger) | ✅ |
| [`demos/bad-release/`](demos/bad-release/) | Ship a bad discount trigger, list exactly the quotes it changed | ✅ offline, live needs an org |

## The three lanes

| Lane | Who writes / approves | Examples |
|---|---|---|
| `agentic` | Agent writes, pipeline merges | help text, new tests, list views |
| `human_in_the_loop` | Agent writes, person approves | new non-financial field, Case flow, UI |
| `ai_assisted` | Person leads, AI helps | Quote rules, permissions, deletes, CPQ data |

## How it works

```mermaid
flowchart LR
  D["git diff"] --> P["Parse files<br/>diff.py"]
  P --> S["Path → metadata type + object<br/>sfdx.py"]
  S --> CT["Change types<br/>first match = base lane"]
  CT --> G["Guards<br/>every match, can only raise"]
  G --> E["Escalators<br/>whole diff: weakened tests, size"]
  E --> R["Rules lane"]
  R --> L{"LLM reviewer?"}
  L -- no --> F["Final lane"]
  L -- yes --> M["max(rules, LLM)"]
  M --> F
```

1. **Parse.** A unified diff becomes files with added and removed lines.
2. **Identify.** The SFDX path tells us the metadata type and object:
   `objects/Quote/fields/Discount__c.field-meta.xml` → `CustomField` on `Quote` → tier `financial`.
3. **Change types** (`policy/change_catalog.yaml`) are a lookup, specific to general. The first match sets
   the base lane. No match → `human_in_the_loop`. So **agentic needs a positive match**; it is never a default.
4. **Guards** are tripwires: `without sharing`, permission sets, deletes, field type changes, financial objects.
   Every guard that matches applies; the strictest wins.
5. **Escalators** look at the whole diff: a test edited next to the logic it tests, or fewer assertions after the change.
6. **The riskiest file sets the lane** for the whole change.
7. **LLM (optional).** Claude reads the diff and proposes a lane. The engine takes `max(rules, llm)`.
   An error, refusal or junk answer changes nothing. That is the guardrail, and it lives in
   [`engine.py`](classifier/engine.py), not in the prompt, so prompt injection in a diff can't lower a lane.

## Run it

```bash
cd release-pipeline
pip install -e './classifier[dev]' -e './evals[dev]'   # classifier[llm] adds the Claude reviewer
(cd classifier && pytest -q); (cd evals && pytest -q)   # 19 + 3 tests
python -m evals                    # seed set (+ evals/dataset/dataset.jsonl when present)
python -m evals --split holdout    # the number to quote; --split dev for tuning
python -m evals --max-under 0.10   # CI gate: fail if too many risky changes slip down
git diff main...HEAD | python -m classifier          # classify your own branch
git diff main...HEAD | python -m classifier --llm    # needs `ant auth login` or ANTHROPIC_API_KEY
```

## Current results (rules only, 185 cases: 14 seed + 171 from the dataset PR)

Cases are split 70/30 by a hash of their id. Rules were tuned by reading misses on **dev only**.
**Holdout** misses were never read, so holdout is the honest number.

| Split | Cases | Under-classification | Over-classification | Naive path baseline, under |
|---|---|---|---|---|
| dev | 129 | 2.3% (3) | 12.4% (16) | ~34% |
| **holdout** | 56 | **10.7% (6)** | 19.6% (11) | ~40% |

Before tuning, the same rules scored 25.4% under on the dataset. What closed the gap: the pipeline's own files
(policy, CODEOWNERS, CI, `.forceignore`) as strict; CPQ record data under `data/cpq/<Object>/`; money words in
logic names and changed lines; record deletes; sharing keyword changes; dynamic SOQL; encryption and permission bypasses.

The gap between dev and holdout (2% vs 11%) is overfitting showing. Rules written from examples miss the
next example. That is the case for the LLM reviewer, which still has to be measured on holdout.

## Known gaps (judgment, not measured yet)

- The LLM path is unit-tested with a fake client but **not yet run against the live API** or measured on the eval set.
- Labels lean strict (about half are `ai_assisted`), so over-classification matters as much as under.
- The flow object falls back to the flow name (`Opportunity_*`) when no `<object>` is in the changed lines.
- `is_test` relies on `@isTest` in the changed lines or a name ending in `Test`.
- Apex is matched by regex on changed lines, so a call into a helper that writes Quotes is invisible.
