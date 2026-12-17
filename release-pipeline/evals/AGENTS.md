# Agent notes: evals

Repo-wide rules: [root AGENTS.md](../../AGENTS.md).

Read [README.md](README.md) for the metrics and splits.

- **Test:** `cd release-pipeline/evals && pytest -q` (4 tests); gate: `python -m evals --split dev --max-under 0.10; echo $?` (0 = pass)
- CI gates on the dev split only. Holdout is reported as a rate and never blocks, so nobody has a reason to look at its misses.
- **Never read `--split holdout` misses** to tune rules or labels. Holdout is the honest number; looking at it spoils it.
- The report lists dev misses only and shows holdout as a rate. `--show-holdout-misses` is for a human labeler; never pass it.
- Never change a label to make the classifier pass. A label change needs a rationale and the owner's approval.
- `dataset/dataset.jsonl` is generated. Edit `dataset/cases/*.yaml`, then run `python dataset/build.py` (`--check` to validate only).
- `naive_lane` is computed by `naive_baseline.py`. Don't hand-edit it.
- Update the results table in README.md when the numbers move.
- **Interface reference:** [README.md#interface-reference](README.md#interface-reference). Change a flag, exit code, output shape or schema and you update it in the same commit.
