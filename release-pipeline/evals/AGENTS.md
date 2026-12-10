# Agent notes: evals

Read [README.md](README.md) for the metrics and splits.

- **Test:** `cd release-pipeline/evals && pytest -q` (3 tests); gate: `python -m evals --max-under 0.10 > /dev/null; echo $?` (0 = pass)
- **Never read `--split holdout` misses** to tune rules or labels. Holdout is the honest number; looking at it spoils it.
- The gate's report lists misses from **both** splits, so send its output to `/dev/null` and check only the exit code. To see misses, run `python -m evals --split dev`.
- Never change a label to make the classifier pass. A label change needs a rationale and the owner's approval.
- `dataset/dataset.jsonl` is generated. Edit `dataset/cases/*.yaml`, then run `python dataset/build.py` (`--check` to validate only).
- `naive_lane` is computed by `naive_baseline.py`. Don't hand-edit it.
- Update the results table in README.md when the numbers move.
