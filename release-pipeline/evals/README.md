# Evals

← [Project README](../../README.md) · Related: [classifier](../classifier/README.md) is what it scores · [dataset](dataset/README.md) · [pages](../pages/README.md) shows its numbers · Coding agents: [AGENTS.md](AGENTS.md)

**Question it answers:** how often does the classifier put a risky change in a lane that is too loose?

| | |
|---|---|
| Input | labeled cases: [`seed/`](seed/) (14 YAML) and [`dataset/dataset.jsonl`](dataset/) (171) |
| Output | a Markdown report: under- and over-classification rate, misses by tag, naive baseline |
| Gate | CI runs `--split dev --max-under 0.05`: exits 1 when more than 5% of dev cases land in a looser lane than labeled. Holdout is printed as a rate and never blocks |
| Depends on | [`../classifier/`](../classifier/) |

```mermaid
flowchart LR
  S["seed/*.yaml"] --> H["harness.py<br/>load + run"]
  J["dataset/dataset.jsonl"] --> H
  H --> C["classifier"]
  C --> M{"lane vs label"}
  M -- looser --> U["under ❌<br/>(gated)"]
  M -- stricter --> O["over ⚠️<br/>(reviewer cost)"]
  M -- same --> OK["correct ✅"]
```

## Run it

```bash
cd release-pipeline
pip install -e './classifier' -e './evals[dev]'
python -m evals                     # all cases
python -m evals --split holdout     # the honest number (rate only; misses stay hidden)
python -m evals --split dev         # the only split you may tune rules on
python -m evals --split dev --max-under 0.05    # the CI gate
python -m evals --json out.json     # summary as JSON
(cd evals && pytest -q)             # 5 tests
```

Under-classification is the safety metric: a risky change skips its gates. Over-classification only costs reviewer time, so it is reported, not gated.

## Current results (rules only, 185 cases: 14 seed + 171 from the dataset PR)

Cases are split 70/30 by a hash of their id. Rules were tuned by reading misses on **dev only**.
**Holdout** misses were never read, so holdout is the honest number.

| Split | Cases | Under-classification | Over-classification | Naive path baseline, under |
|---|---|---|---|---|
| dev | 129 | 2.3% (3) | 12.4% (16) | 37.2% |
| **holdout** | 56 | **10.7% (6)** | 23.2% (13) | 41.1% |

Before tuning, the same rules scored 25.4% under on the dataset. What closed the gap: the pipeline's own files
(policy, CODEOWNERS, CI, `.forceignore`) as strict; CPQ record data under `data/cpq/<Object>/`; money words in
logic names and changed lines; record deletes; sharing keyword changes; dynamic SOQL; encryption and permission bypasses.

The gap between dev and holdout (2% vs 11%) is overfitting showing. Rules written from examples miss the
next example. That is the case for the LLM reviewer, which still has to be measured on holdout.

**Why CI gates on dev, not holdout.** Gating on holdout would push whoever turns CI green to read holdout
misses, which turns holdout into tuning data. 56 cases is also too few for a tight bar: 6 misses has a 95%
interval of roughly 5% to 22%. So dev carries the gate and holdout is watched as a trend. Decided by Sneha, 2026-12-10.

## Interface reference

`python -m evals [paths ...] [--split all|dev|holdout] [--max-under RATE] [--json FILE] [--llm]`

| Argument | Meaning |
|---|---|
| `paths` | case files or folders; default `seed/` plus `dataset/dataset.jsonl` |
| `--split` | `dev` (tune on it), `holdout` (rate only), `all` (default) |
| `--max-under` | exit 1 when the under-classification rate is above this, e.g. `0.05` |
| `--json` | also write the summary as JSON to this file (read by `pages/build.py`) |
| `--llm` | add the Claude reviewer; costs API calls. The report counts reviews that failed (error, refusal, bad answer); those cases are scored rules-only |
| `--show-holdout-misses` | list holdout misses too; for labeling only, since reading them turns holdout into tuning data |

| Exit | When |
|---|---|
| 0 | report printed, and under `--max-under` if given |
| 1 | under-classification rate above `--max-under` |

The report is Markdown on stdout. Case format: [`dataset/README.md`](dataset/README.md).

## Dataset

How cases are written, labeled and built: [`dataset/README.md`](dataset/README.md).
