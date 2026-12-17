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

## Rules for every unit

1. **Evaluate before changing.** For anything beyond a bug fix, write the strongest case for and against first, and get the owner's approval.
2. **Stay in one unit per commit** when you can. Dependencies point one way: `classifier → policy`, `evals → classifier`, `apps → ledger`, `demos → everything`, `pages → evals`. Never import from a demo.
3. **Small commits, CI green at each.** Run the unit's test command (in its AGENTS.md) before you commit.
4. **Lane ids** are `agentic`, `human_in_the_loop`, `ai_assisted`. The source of truth is `release-pipeline/policy/lanes.yaml`.
5. **No secrets in the repo.** Org logins live in the sf CLI; API keys in the environment. `ledger/live_data/` is gitignored and holds real org data.
6. **Docs move with code.** If you change a command, path or number, update the unit's README.md and AGENTS.md in the same commit.
7. **Empty folders don't get created.** `core/`, `plugins/`, `broker/` appear when their code does.

## Python

3.11+ (ledger: 3.10+, stdlib only). Each unit has its own `pyproject.toml`; install from `release-pipeline/`:

```bash
pip install -e './classifier[dev]' -e './evals[dev]' -r ledger/requirements-dev.txt
```
