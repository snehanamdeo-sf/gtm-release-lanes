# Instructions for coding agents

Read this file, then the AGENTS.md in the unit you are changing. Humans: start at [README.md](README.md).

## Layout

Each folder under `release-pipeline/` is one unit with its own README.md, AGENTS.md and tests. CI: policy, classifier and evals share one workflow (`release-pipeline-classifier.yml`); ledger, apps/salesforce-org and pages have their own. `release-lane.yml` classifies every PR with the base branch's classifier and posts a `release-lane` check; it runs via `pull_request_target`, so edits to it apply only after merge.

| Unit | AGENTS.md |
|---|---|
| policy | [release-pipeline/policy/AGENTS.md](release-pipeline/policy/AGENTS.md) |
| classifier | [release-pipeline/classifier/AGENTS.md](release-pipeline/classifier/AGENTS.md) |
| evals | [release-pipeline/evals/AGENTS.md](release-pipeline/evals/AGENTS.md) |
| ledger | [release-pipeline/ledger/AGENTS.md](release-pipeline/ledger/AGENTS.md) |
| apps/salesforce-org | [release-pipeline/apps/salesforce-org/AGENTS.md](release-pipeline/apps/salesforce-org/AGENTS.md) |
| demos/bad-release | [release-pipeline/demos/bad-release/AGENTS.md](release-pipeline/demos/bad-release/AGENTS.md) |
| pages | [release-pipeline/pages/AGENTS.md](release-pipeline/pages/AGENTS.md) |
| docs/design (records, not code) | [docs/design/AGENTS.md](docs/design/AGENTS.md) |

## Rules for every unit

1. **Evaluate before changing.** For anything beyond a bug fix, write the strongest case for and against first, and get the owner's approval.
2. **Stay in one unit per commit** when you can. Dependencies point one way: `classifier → policy`, `evals → classifier`, `apps → ledger`, `demos → everything`, `pages → evals`. Never import from a demo.
3. **Small commits, CI green at each.** Run the unit's test command (in its AGENTS.md) before you commit.
4. **Lane ids** are `agentic`, `human_in_the_loop`, `ai_assisted`. The source of truth is `release-pipeline/policy/lanes.yaml`.
5. **No secrets in the repo.** Org logins live in the sf CLI; API keys in the environment. `ledger/live_data/` is gitignored and holds real org data.
6. **Docs move with code.** If you change a command, path or number, update the unit's README.md and AGENTS.md in the same commit.
7. **Empty folders don't get created.** `core/` and `plugins/` appear when their code does.

## Docs

- README.md files are for people: what a part does, how to run it, design decisions, limits. Keep agent instructions out of them; they go in AGENTS.md.
- The root README has one section per unit. Each unit README has an **Interface reference** (CLI flags, exit codes, output shapes, schemas) and links back to the root README. Keep both in step with the code.
- Every README links to its AGENTS.md in its first line, and every AGENTS.md links back here.

## Where state lives

| State | Location | Rule |
|---|---|---|
| Lane rules | `release-pipeline/policy/*.yaml` | editing them is a strict-lane change |
| Eval cases | `release-pipeline/evals/seed/`, `evals/dataset/cases/` (builds `dataset.jsonl`) | never change a label to make a test pass |
| Ledger demo data | `release-pipeline/ledger/mock_data/` | a fixed story the tests assert on |
| Ledger live data | `release-pipeline/ledger/live_data/` | gitignored real org data: never commit or copy into fixtures |
| Org login | the `sf` CLI, alias `gtm-release-lanes` | never run login or deploy scripts yourself |
| Claude API key | `ANTHROPIC_API_KEY` in the environment | never in the repo; tests use a fake client |

## Before you commit

From `release-pipeline/`, run the tests of every unit you touched:

```bash
(cd classifier && pytest -q)
(cd evals && pytest -q)
(cd ledger && python -m pytest -q)
python -m pytest -q pages/tests
python -m evals --split dev --max-under 0.05; echo $?    # 0 = pass; required after any policy or classifier change
```

## Never

- Read holdout misses (`--show-holdout-misses`) or tune rules on them.
- Let the LLM reviewer lower a lane, or make `agentic` reachable without a positive policy match.
- Run `scripts/deploy.sh`, `org-login.sh` or `demos/bad-release/run_live.sh`: they change a real org.
- Make a live API call in a test or in CI.

## Python

3.11+ (ledger: 3.10+, stdlib only). Each unit has its own `pyproject.toml`; install from `release-pipeline/`:

```bash
pip install -e './classifier[dev]' -e './evals[dev]' -r ledger/requirements-dev.txt
```
