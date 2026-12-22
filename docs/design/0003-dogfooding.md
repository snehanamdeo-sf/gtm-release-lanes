# 0003. Run the lanes on this repository's own PRs

| | |
|---|---|
| Status | **Proposed, not decided** |
| Decision owner | Sneha |
| Related | [index](README.md), [0001 Review case log](0001-review-case-log.md), [0004 Lane taxonomy](0004-lane-taxonomy-by-runtime-impact.md), [earned autonomy](../../release-pipeline/ledger/EARNED_AUTONOMY.md) |

**In one sentence:** most PRs to this repository are written by an agent, so the repository could put
its own changes through the lanes it defines, which would test the design on real work every day.

## Context

The classifier and policy describe Salesforce source: Apex, objects, flows, permission sets. This
repository is mostly Python, YAML, Markdown and workflow files. Running today's classifier on its own
diffs shows what happens (main at `6536adc`; the same output on `ffbed80`, after the classifier fixes in PR 17):

```text
$ git diff 3f5fedf 6536adc | python -m classifier
LANE: human_in_the_loop   (rules: human_in_the_loop, llm: -)
  - .gitignore: no catalog entry for Unknown; default lane
  - release-pipeline/pages/AGENTS.md: no catalog entry for ApexPage; default lane
  - release-pipeline/pages/README.md: no catalog entry for ApexPage; default lane
  ...
```

Three findings:

1. **Everything that isn't Salesforce fails closed** to `human_in_the_loop`. A one-line README fix
   gets the same lane as an unknown Apex change. Safe, and uninformative.
2. **Files under `release-pipeline/pages/` are typed as `ApexPage`** (Visualforce), because the
   parser reads a `pages/` folder as Salesforce pages. The lane is still the safe default, but the
   type is wrong.
3. **`release-pipeline/ledger/` is not a control path.** `classifier/sfdx.py` lists `.github/`,
   `policy/`, `classifier/`, `evals/` and the deploy scripts in `CONTROL_PREFIXES`. Earned autonomy
   puts its state logic in the ledger, so the ledger becomes code that decides lanes.

## Options

| Option | What it takes | Gain | Cost |
|---|---|---|---|
| A. Leave as is | nothing | — | every repo PR is `human_in_the_loop`; no signal |
| **B. Second policy pack for repository files** | a catalog for repo file types, selected by path, run by the same engine | the lanes mean something on every PR here; the case log gets real data | a second catalog to maintain and evaluate |
| C. Separate tool (an off-the-shelf PR risk labeler) | adopt and configure | no code | does not test this project's design |

A sketch of option B's catalog (not a decision):

| Files changed | Lane |
|---|---|
| Markdown only, excluding `policy/` and every agent instruction file (`AGENTS.md`, `CLAUDE.md`, skill files, `.github/`) | `agentic` |
| Tests only | `human_in_the_loop` |
| A unit's source | `human_in_the_loop` |
| `policy/`, `classifier/`, `evals/`, `ledger/` decision code, `.github/`, any `AGENTS.md` or `CLAUDE.md` | `ai_assisted` |

As in the Salesforce catalog, the strictest matching row wins. Agent instruction files are in the strictest row because they instruct the agents that write the code.

Logging merged PRs as releases would give earned autonomy history to work with. That conflicts with
earned autonomy's definition: a release is a deploy confirmed against the org's deploy history, and an
unconfirmed deploy is neutral, so merges to `main` here would never earn credit. Open question 4
below.

## Case against

**Strongest version:** the only way to know whether lanes, review logging and earned autonomy work is
to live with them, and this repository produces agent PRs every day.

**Strongest case against:** the project's claim is about Salesforce revenue systems. A repo policy
pack spends effort on a second domain, and its numbers (docs PRs auto-merge safely) would say little
about Salesforce risk. A one-person repository also cannot exercise "a person approves" while the
agent opens PRs under the owner's account (see [0001](0001-review-case-log.md#review-that-happens-outside-github)).

**Fails when:** a docs-only rule lets an agent change instructions that other agents follow. The
`AGENTS.md` row exists for that reason.

## Open questions

1. Is dogfooding worth a second catalog, or should repo PRs stay at the default lane?
2. Should `release-pipeline/pages/` be renamed, or the parser taught that only `force-app/` paths are
   Salesforce source?
3. Should `ledger/` join `CONTROL_PREFIXES` now, or when earned autonomy's code lands there?
4. For a repository with no org, what confirms a release: a merge to `main`, or nothing (repo PRs
   stay out of earned autonomy)?
