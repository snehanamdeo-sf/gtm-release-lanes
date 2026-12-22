# Classifier

← [Project README](../../README.md) · Related: [policy](../policy/README.md) is its rules · [evals](../evals/README.md) measures it · Coding agents: [AGENTS.md](AGENTS.md)

**Question it answers:** which lane does this change need?

| | |
|---|---|
| Input | a unified `git diff` (stdin or file) of Salesforce source |
| Output | a lane (`agentic`, `human_in_the_loop`, `ai_assisted`) and the rule behind each file's lane |
| Reads | [`../policy/*.yaml`](../policy/) at load time. Bad policy fails loudly |
| Optional | Claude as a second reviewer, which can only **raise** the lane |

## Run it

```bash
cd release-pipeline
pip install -e './classifier[dev]'          # [llm] adds the Claude reviewer. Editable only: policy/ is read from ../policy
# any other install: set RELEASE_PIPELINE_POLICY_DIR or pass --policy-dir
git diff main...HEAD | python -m classifier          # classify your own branch
git diff main...HEAD | python -m classifier --json   # machine-readable
git diff main...HEAD | python -m classifier --llm    # needs the [llm] extra and ANTHROPIC_API_KEY
(cd classifier && pytest -q)                          # 108 tests
```

### Judge with trusted rules: `lane-at-ref.sh`

A change must not pick its own lane by editing the rules it is judged by. `lane-at-ref.sh` takes the
classifier and policy from a trusted commit (`git archive`, never the working tree) and classifies a diff with them.

```bash
classifier/lane-at-ref.sh --trusted origin/main --from origin/main...HEAD                 # this branch, judged by main's rules
classifier/lane-at-ref.sh --trusted origin/main --from origin/main --claimed agentic      # exit 3 if agentic is too loose
```

Used by the `release lane` PR check (`.github/workflows/release-lane.yml`) and by `apps/salesforce-org/scripts/deploy.sh`.
It pins `a/` `b/` diff prefixes, turns off external diff tools and forces `--text`, so local git config and attributes cannot change or hide what is classified.
It never calls the LLM reviewer.

Example:

```text
LANE: ai_assisted   (rules: ai_assisted, llm: -)
  - force-app/main/default/objects/Quote/fields/Discount__c.field-meta.xml: guard financial_object_logic: ...
```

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
3. **Change types** ([`../policy/change_catalog.yaml`](../policy/change_catalog.yaml)) are a lookup, specific to general. The first match sets
   the base lane. No match → `human_in_the_loop`. So **agentic needs a positive match**; it is never a default.
4. **Guards** are tripwires: `without sharing`, permission sets, deletes, field type changes, financial objects.
   Every guard that matches applies; the strictest wins.
5. **Escalators** look at the whole diff: a test edited next to the logic it tests, or fewer assertions after the change.
6. **The riskiest file sets the lane** for the whole change.
7. **LLM (optional).** Claude reads the diff and proposes a lane. The engine takes `max(rules, llm)`.
   An error, refusal or junk answer changes nothing. That is the guardrail, and it lives in
   [`engine.py`](engine.py), not in the prompt, so prompt injection in a diff can't lower a lane.
## Files

| File | Does |
|---|---|
| `diff.py` | Unified diff → `FileChange` (path, added/removed lines) |
| `sfdx.py` | SFDX path → metadata type + object. Ignores any prefix before `objects/`, `classes/` etc. |
| `policy.py` | Loads and validates `../policy/*.yaml` with pydantic |
| `rules.py` | Change types, guards, escalators |
| `llm.py` | Claude reviewer. Errors and refusals return no opinion |
| `engine.py` | `max(rules, llm)`. The guardrail lives here, not in the prompt |
| `lane-at-ref.sh` | Classifies a diff with the classifier + policy of a trusted commit; `--claimed` refuses a looser lane |

## Interface reference

`python -m classifier [diff] [--json] [--llm] [--policy-dir DIR]`

| Argument | Meaning |
|---|---|
| `diff` | path to a unified `git diff`, or `-` / omitted for stdin |
| `--json` | print the result as JSON (shape below) |
| `--llm` | add the Claude reviewer; needs the `[llm]` extra and `ANTHROPIC_API_KEY` |
| `--policy-dir` | folder with the policy YAML; else `$RELEASE_PIPELINE_POLICY_DIR`, else `../policy` |

| Exit | When |
|---|---|
| 0 | a lane was printed |
| 1 | the policy failed to load or validate (traceback on stderr) |
| 2 | bad arguments, or `--llm` without the `anthropic` package. No lane is printed |

JSON output (`ClassificationResult.to_dict()` in `engine.py`):

```json
{
  "lane": "ai_assisted",
  "rules_lane": "ai_assisted",
  "llm_lane": null,
  "escalated_by_llm": false,
  "llm_status": null,
  "llm_failed": false,
  "reasons": ["<path>: guard financial_object_logic: ..."],
  "files": [
    {"path": "...", "type": "CustomField", "object": "Quote", "tier": "financial",
     "lane": "ai_assisted", "matched": ["..."]}
  ]
}
```

`lane` is the one to act on. `llm_lane` is `null` when the reviewer was off or had no opinion. `llm_status` is `null` without `--llm`, else `ok`, `error`, `refusal`, `unparseable` or `bad_lane`. `llm_failed` is true when a review was asked for and gave no lane, so the result is rules-only; text output then adds a `WARNING: --llm review failed (...)` line.

`classifier/lane-at-ref.sh --trusted REF --from A[...B] [--to B] [--claimed LANE] [-- PATHSPEC...]`

| Argument | Meaning |
|---|---|
| `--trusted` | commit whose `classifier/` and `policy/` judge the diff (`git archive`, never the working tree) |
| `--from`, `--to` | what `git diff` compares; without `--to`, the working tree. `A...B` diffs from the merge base |
| `--claimed` | a requested lane; exit 3 if it is looser than the classifier's |
| `PATHSPEC` | limit the diff, repo-root relative (deploy.sh passes `release-pipeline/apps/salesforce-org/force-app`) |

| Exit | When |
|---|---|
| 0 | JSON (same shape as above) printed on stdout |
| 3 | `--claimed` lane is looser than the classifier's; the JSON is still printed |
| other | bad arguments, a ref that isn't a commit, unknown claimed lane, or the trusted classifier failed. Callers treat it as refused |

The LLM reviewer never runs here.

## Known gaps

- The LLM path is unit-tested with a fake client but **not yet run against the live API** or measured on the eval set.
- Labels lean strict (about half are `ai_assisted`), so over-classification matters as much as under.
- The flow object falls back to the flow name (`Opportunity_*`) when no `<object>` is in the changed lines.
- `is_test` needs `@isTest` on the class declaration in the added lines. A name ending in `Test` or `@isTest` in a comment can only make a change stricter.
- A trigger's object comes from its `trigger X on Object` line, found in the changed lines, the context lines or the hunk header. When the diff shows none of them, the trigger takes the strictest lane (`trigger_object_unknown`).
- Paths: the parser reads git's default, mnemonic (`i/` `w/` `c/` `o/`), `--no-index` and `--no-prefix` forms, and merge `diff --cc` sections. Any other prefix, or a header that doesn't match its `---`/`+++` lines, makes that file `unparsed` (strictest lane). A `git diff --relative` path such as `lanes.yaml` can't be told apart from a repo-root file, so pipe a full-repo diff.
- Apex is matched by regex on changed lines, so a call into a helper that writes Quotes is invisible.
