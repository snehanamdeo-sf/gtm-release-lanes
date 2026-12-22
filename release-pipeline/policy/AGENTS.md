# Agent notes: policy

Repo-wide rules: [root AGENTS.md](../../AGENTS.md).

YAML only. Read [README.md](README.md) for what each file holds.

- **Test after every edit** (from `release-pipeline/`): `(cd classifier && pytest -q) && python -m evals --split dev --max-under 0.10; echo $?` (0 = pass)
- **Never** make a lane looser to fix an over-classification without the owner's approval. Looser lanes skip human review.
- **Never** make `agentic` reachable by default. It needs a positive `change_types` match.
- Lane order in `lanes.yaml` is the strictness order. Don't reorder or rename lane ids: the ledger and dataset use them.
- Tune only on `--split dev` misses. The report hides holdout misses; never pass `--show-holdout-misses`.
- Your own PR here is a strict-lane change by design. Say so in the PR body.
- **Interface reference:** [README.md#interface-reference](README.md#interface-reference). Change a flag, exit code, output shape or schema and you update it in the same commit.
