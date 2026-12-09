# Agent notes: policy

YAML only. Read [README.md](README.md) for what each file holds.

- **Test after every edit** (from `release-pipeline/`): `(cd classifier && pytest -q) && python -m evals --max-under 0.10 > /dev/null; echo $?` (0 = pass)
- **Never** make a lane looser to fix an over-classification without the owner's approval. Looser lanes skip human review.
- **Never** make `agentic` reachable by default. It needs a positive `change_types` match.
- Lane order in `lanes.yaml` is the strictness order. Don't reorder or rename lane ids: the ledger and dataset use them.
- Tune only on `--split dev` misses. Do not read holdout misses: the full gate report includes them, so keep its output in `/dev/null`.
- Your own PR here is a strict-lane change by design. Say so in the PR body.
