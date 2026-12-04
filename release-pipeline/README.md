# Agent-ready release pipeline (Salesforce)

One path to production for agents and engineers. Each change gets a **lane** based on what
it touches and how hard it is to undo. Design doc: *Agent-Ready Release Pipeline* (artifact).

| Bucket | What it is | Status |
|---|---|---|
| [`policy/`](policy/) | Lanes, object risk tiers, change catalog as YAML | ✅ |
| [`classifier/`](classifier/) | Diff → lane. Rules set the floor, LLM can only raise it | ✅ |
| [`evals/`](evals/) | Labeled diffs → under-classification rate | ✅ seed set |
| [`ledger/`](ledger/) | Release → records it changed (separate PR) | 🚧 |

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
pip install -e '.[dev]'            # add ,llm for the Claude reviewer
pytest -q                          # 18 tests
python -m evals                    # seed set (+ evals/dataset/dataset.jsonl when present)
python -m evals --max-under 0.10   # CI gate: fail if too many risky changes slip down
git diff main...HEAD | python -m classifier          # classify your own branch
git diff main...HEAD | python -m classifier --llm    # needs `ant auth login` or ANTHROPIC_API_KEY
```

## Current results (rules only, 14 seed cases)

| Metric | Rules | Naive path baseline |
|---|---|---|
| **Under-classification** (risky change sent to a looser lane) | **7.1%** (1 case) | 64.3% |
| Over-classification (extra review) | 7.1% (1 case) | |

The one miss is on purpose, and it is the case the LLM reviewer is there for: **SEED-011** moves a discount
auto-approval threshold from 20% to 35% inside a custom metadata record. To the rules it looks like any config
record. The naive baseline in the seed set is hand-labeled; the dataset thread computes it from a documented rule.

## Known gaps (judgment, not measured yet)

- The LLM path is unit-tested with a fake client but **not yet run against the live API** or measured on the eval set.
- 14 seed cases are too few to trust a rate. The labeled dataset (separate PR) is the real test.
- `is_test` relies on `@isTest` in the changed lines or a name ending in `Test`.
- Apex is matched by regex on changed lines, so a call into a helper that writes Quotes is invisible.
