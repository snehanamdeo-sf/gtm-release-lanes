# Design records

Short decision records for ideas that shape the pipeline, built or not. Each one says what the
problem is, which options were weighed, what was decided (or that nothing was), and what is still
open. A record keeps the reasoning in the repository so it does not have to be rebuilt from memory.

| # | Record | Status |
|---|---|---|
| 0001 | [Review case log and learning signals](0001-review-case-log.md) | Proposed, not built |
| 0002 | [Ledger storage](0002-ledger-storage.md) | Proposed, not built |
| 0003 | [Run the lanes on this repository's own PRs](0003-dogfooding.md) | Proposed, not decided |
| 0004 | [Lane taxonomy by runtime impact](0004-lane-taxonomy-by-runtime-impact.md) | Open question |
| 0005 | [Interface documentation format](0005-interface-docs-format.md) | Proposed; awaiting owner approval in PR 14 |

Larger designs that belong to one unit live in that unit and are listed here too:

| Design | Unit | Status |
|---|---|---|
| [Earned autonomy for the agentic lane](../../release-pipeline/ledger/EARNED_AUTONOMY.md) | ledger | Proposed, not built (draft PR 16; link resolves once it merges) |

## Format

Every record starts with a small table (status, decision owner, related records) and one sentence
saying what it is about. Then, as fits: **Context** (what exists today, with evidence), **Options**
(a table when there are three or more), **Decision** or leaning, **Case against** (the strongest
version of the idea, the strongest argument against it, and when it fails), and **Open questions**.

Status is one of: *Open question*, *Proposed, not built*, *Proposed, not decided*, *Accepted*,
*Built*, *Superseded by NNNN*. A record is updated in place when its status changes; a reversal gets a
new record that links back.

Back to the [project README](../../README.md).
