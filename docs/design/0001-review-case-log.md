# 0001. Review case log and learning signals

| | |
|---|---|
| Status | **Proposed, not built** |
| Decision owner | Sneha |
| Depends on | The `release-lane` PR check (built in PR 15, not yet running in CI) and deploy-time lane check (PR 15), [earned autonomy](../../release-pipeline/ledger/EARNED_AUTONOMY.md) (draft PR 16) for outcomes |
| Feeds | Earned autonomy, its open question 2 (does a reviewer's correction affect a release's credit?) |
| Related | [index](README.md), [0002 Ledger storage](0002-ledger-storage.md), [0003 Dogfooding](0003-dogfooding.md), [0004 Lane taxonomy](0004-lane-taxonomy-by-runtime-impact.md) |

Links to `release-pipeline/ledger/EARNED_AUTONOMY.md` resolve once PR 16 merges.

**In one sentence:** one machine-written record per pull request that says whether an agent or a
person wrote it, which lane it got, and how review went, joined to how its release turned out, so lane
thresholds can be argued from data instead of memory.

## Context

The pipeline decides a lane per change, and the ledger says what a release did to records. Nothing
records what happened in between: whether anyone reviewed the change, how long it waited, whether a
reviewer sent it back, and whether the code that merged is the code that was reviewed.

**What review data exists today.** Five PRs in this repository (8, 9, 10, 13, 14) were read through
the GitHub REST API on 2026-12-17. A re-check on 2026-12-22 found the same for PRs 14, 15 and 17 (all merged, still zero
reviews and zero comments):

| Signal | Result in all five |
|---|---|
| PR opened by | the owner's own account, user type `User` |
| Commit author | `Claude <noreply@anthropic.com>` |
| Branch | `claude/...` |
| Submitted reviews (`/pulls/{n}/reviews`) | none |
| Review or issue comments | none |
| Merged by | the same account that opened it (PR 14 was still open) |
| Draft | PRs 8 to 13 were never drafts; PR 14 was converted to a draft after opening; later PRs open as drafts |

Two facts follow. The GitHub account cannot tell an agent's PR from a person's here, because the agent
opens PRs with the owner's token. And review happens outside GitHub, in the conversation where the
work was requested, so GitHub's review data on this repository is empty. A log built only from GitHub
reviews would show "no review" for every PR: accurate about GitHub, misleading about the work.

## The case record

One record per PR, written when the PR is merged or closed. The record holds what GitHub says about
the PR's review. It does **not** hold the release outcome: outcomes are earned-autonomy verdicts,
derived from the event log and joined in when summarizing, never copied into the case.

| Field | Meaning | Source |
|---|---|---|
| `pr`, `head_sha`, `merged` | which change, and whether it merged | `GET /pulls/{n}` |
| `author_kind`, `agent_signal` | `agent`, `person` or `unknown`, and the signal that decided it | see [Author kind](#author-kind) |
| `rules_lane`, `change_classes` | the **rules-only** lane (no LLM reviewer, no autonomy floor) and change classes, from the classifier and policy as they were at the PR's `base.sha`, rerun by the case job; classes use earned autonomy's test (no guard raised the file) | `lane-at-ref.sh --trusted <base.sha> --from <base.sha>...<head_sha>` |
| `ready_at` | when review could start: the **last** `ready_for_review` event, or `created_at` if the PR was never a draft; `null` if it closed while still a draft (excluded from timing) | `GET /issues/{n}/timeline` |
| `first_review_at` | first counted review (below) submitted after `ready_at` | `GET /pulls/{n}/reviews` |
| `approvals`, `changes_requested` | counts of counted reviews in those two states | same |
| `review_rounds` | distinct head commits that received such a review | same (`commit_id`) |
| `changed_after_approval` | true if the PR's final diff differs from its diff at the last approved commit, both taken from the merge base (compared byte for byte, or with `git patch-id --verbatim`; the default patch-id ignores whitespace, which changes meaning in YAML and Python) | git |
| `review_link_present` | the PR body links to a review that took place outside GitHub | PR body |
| `closed_at` | end of the case (the latest close) | `GET /pulls/{n}` |

A **counted review** is an `APPROVED` or `CHANGES_REQUESTED` review by an account of type `User` that
is not the PR author and not on the agent allow-list. `COMMENTED`, `DISMISSED` and `PENDING` reviews,
and reviews by bots, GitHub Apps or agent identities, are not counted. For earned-autonomy credit the
approver must also hold the class's approver role (earned autonomy, open question 3); if that cannot
be determined, the approval does not count. Comment text is not stored; GitHub
remains the source for it.

Durations (time to first review, time to merge) are computed from these timestamps when summarizing.
A PR with no counted review has `first_review_at: null` and is **unreviewed**, not a fast review.

**Why the lane is recomputed instead of read from the check.** The `release-lane` check run is posted
by name, and a workflow on a same-repository PR branch could post a check with the same name. Reading
it back would let a PR choose its own recorded lane. The case job runs the base branch's classifier
itself, the same way the check does. It uses the PR's `base.sha`, never current `main`: after the
merge, `main` contains the PR's own edits to `policy/` and `classifier/`, so a PR that loosened the
rules would be recorded under its own looser rules.

### Lane overrides

An override is a release deployed in a lane other than its effective lane (earned autonomy's
`stricter(classifier lane, autonomy floor)`). It belongs to the release, not the PR, so it is derived
at summary time from the deploy event, which would need to carry both `effective_lane` and the lane
actually used. Two kinds:

- **raised:** someone chose a stricter lane. Harmless; frequent raises in a class suggest the catalog
  is too loose there.
- **deployed outside the CI gate:** a lane looser than the effective lane. The CI deploy job refuses
  this, so it can only happen through `deploy.sh` run by hand. It is reported as an incident, not a
  statistic.

Who made an override is recorded as a role (CI, a named deploy identity), not a person. Deploy events
do not carry an actor today; adding one is part of earned autonomy's per-type writers.

### Author kind

No single field says "an agent wrote this". The signals, in the order the job checks them:

| Signal | Reliability | Why |
|---|---|---|
| PR opened by an account of type `Bot` or a GitHub App | strong | set by GitHub, not by the PR |
| Any commit's author email is on an agent allow-list in config (for example `noreply@anthropic.com`) | medium | set by the agent's tooling; a person could set it too |
| Head branch matches an agent prefix (`claude/`) | weak | any branch name can be chosen |

`author_kind` is `agent` on the first strong or medium signal, `unknown` if only a weak signal
matches, and `person` otherwise. A PR where an agent's commits and a person's commits mix is `agent`.
Author kind is only ever used to group summaries; no rule reads it to pick a lane.

### Review that happens outside GitHub

Because review in this project happens in conversation, summaries report PRs with
`review_link_present` and no GitHub review as "reviewed outside GitHub", apart from both reviewed and
unreviewed. Their timing is unknown and the summary says so.

The cleaner fix is procedural: a person approves the PR in GitHub before it merges. GitHub does not
let an author approve their own PR (from memory, not checked against current docs), so on a one-person
repository where the agent opens PRs under the owner's account, this needs a separate GitHub identity
for the agent. See [Open questions](#open-questions).

## How it is captured

```mermaid
flowchart LR
  PR["PR closed"] --> Q["queue: PR number only<br/>(no secrets)"]
  Q --> J["case job, scheduled<br/>(base-branch code)"]
  J -->|"REST: pull, reviews, timeline"| GH[("GitHub")]
  J --> S[("ledger EventStore<br/>review_case events")]
  V["earned-autonomy<br/>verdict job"] --> S
  S --> R["release_ledger review-summary<br/>cases joined to verdicts"]
```

1. **Two steps, one with secrets.** A PR closing only records the PR number (for example as a
   workflow artifact or a label). A scheduled job, which runs base-branch code and alone holds the
   store credential, reads GitHub and appends records. No workflow triggered by a PR holds the store
   credential.
2. **PR text is data.** Branch names, PR bodies and commit emails are attacker-controlled. The job
   passes them through environment variables and never interpolates `${{ }}` expressions into
   `run:` steps. Its token is read-only.
3. **One event type.** The case job appends `review_case` events and nothing else. In earned
   autonomy's per-type writer table it is a new row: no verdict, pause or deploy events.
4. **Keyed by `(pr, head_sha, closed_at)`.** Writing the same record twice is a no-op. A PR closed,
   reopened and merged gets a second record, and the record with the latest `closed_at` wins. The
   outcome is never stored, so nothing else is rewritten later.
5. **Outcome join.** A release can carry several PRs, so the deploy event needs a list, `prs: []`,
   as earned autonomy now proposes. Summaries show a release's verdict
   against each PR in it. Only single-class releases (earned autonomy's definition) count toward the
   bad-verdict rate; mixed releases are reported separately and never used to argue for loosening.

**Storage.** Next to the ledger's other events: a `review_cases.jsonl` file in the file store for
tests and the offline demo, and the same `EventStore` interface as earned autonomy for live use. See
[0002 Ledger storage](0002-ledger-storage.md).

**Summary.** `release_ledger review-summary` prints a markdown table grouped by lane and change class. "Lane" there is the release's effective lane when the PR was deployed, and the rules-only lane otherwise, labelled as such.
CI can attach it to a run summary. It is never committed to `main` by a bot.

## Learning signals

The case log makes these numbers possible per lane and change class. They follow the DORA delivery
metrics (lead time, change failure rate) at the level of a lane.

| Signal | Computed from | Answers |
|---|---|---|
| Unreviewed share, by author kind | no counted review, no review link, grouped by the release's effective lane (from the deploy event) | Is the review a lane promises actually happening? |
| Time to first review, median and p90 | `ready_at`, `first_review_at` | Where does work wait? |
| Changes-requested rate | `changes_requested > 0` | How often does review catch something? |
| Changed-after-approval rate | `changed_after_approval` | How often did merged code differ from approved code? |
| Time to merge, median and p90 | `ready_at`, `closed_at` of merged PRs | End-to-end lead time per lane |
| Bad-verdict rate, with its 95% upper bound | earned-autonomy verdicts on single-class releases | Change failure rate per lane and class |

### Rules for using them

1. **Signals suggest; people decide.** A suggestion is a draft PR against the policy files with the
   aggregate numbers behind it. Those files sit under `policy/`, which the classifier already puts
   in the strictest lane.
2. **Loosening is defined by effect:** any change that can produce a less strict effective lane or
   a faster grant for some change. Any edit to `policy/` (or the proposed `policy/autonomy.yaml`)
   that is not clearly stricter counts as loosening. Examples: lowering a catalog lane, adding an
   `agentic` change type, widening a `match`, removing a guard or raising its threshold, moving an
   object to a lower tier, reordering `lanes.yaml` or changing `unmatched_lane`, and, in
   `autonomy.yaml`, shortening `window_days`, lowering `promote_after_clean`, `demote_multiplier` or
   `max_promote_after`, raising `max_open_windows` or `credits_per_day`, relaxing `max_idle_days`,
   or adding a grant.
3. **Only outcomes can argue for loosening.** Review speed, approval rate and the absence of comments
   never count toward it. Fast, comment-free approvals fit rubber-stamping as well as they fit low
   risk, and rubber-stamping is the failure a review gate exists to catch. Outcomes from a reviewed
   lane also measure the reviewer, not only the change (earned autonomy, rule 2), so a clean record
   under review does not by itself justify removing the review.
4. **Behavior may argue for tightening, or for a look.** A high changes-requested or
   changed-after-approval rate in a class can open a suggestion to tighten, or a question for the
   owner.
5. **No automatic change.** No signal changes a lane, a threshold or an autonomy state by itself.
   The classifier's optional LLM still only raises a lane and does not read these signals.
6. **Minimum sample.** No suggestion for a lane-and-class cell with fewer than 20 closed cases. The
   number is a judgment, chosen so one bad week cannot open a policy PR, and should be revisited once
   real volume is known.

**Plugging into earned autonomy.** Its open question 2 asks whether a release changed after review
counts. Proposed answer: a release earns a clean credit only if **every** PR in it has at least one
GitHub approval and `changed_after_approval` is false. Anything else (no approval, changed after
approval, missing record) withholds the credit. It never cancels or softens a `bad` verdict.
Consequence: while review happens outside GitHub, no class earns credit; that is the intended cost. If it could, an agent could push a trivial commit after approval
and make a later bad release neutral, which would protect its class from demotion. GitHub's
"dismiss stale approvals when new commits are pushed" branch-protection setting keeps approved and
merged code the same in the first place.

## Privacy

The log is about lanes and change classes, not people.

- **No logins stored.** Neither reviewers' nor authors'. Reviews are counted, not attributed.
- **Summaries and suggestion PRs cite aggregates only,** by lane and class, never PR numbers, people
  or teams. A cell with fewer than 5 cases is hidden, together with enough other cells that it
  cannot be worked out from totals. The same rule applies to author-kind groups: the `person` group
  is hidden while fewer than 5 distinct people have authored PRs in the period (counted at summary
  time from GitHub, not stored). On a one-person repository it is always hidden.
- **No ranking.** No per-person or per-team view is planned. DORA's 2023 report warns that turning
  delivery metrics into targets or comparing teams drives the wrong behavior
  ([TechTarget summary, Oct 2023](https://www.techtarget.com/searchsoftwarequality/news/366555052/Googles-DORA-DevOps-report-warns-against-metrics-misuse)).

**Limit of these measures:** in a public repository anyone can rebuild per-person review timing from
GitHub's own API, and case records keyed by PR number point at PRs whose authors are public. Leaving
names out keeps this project from building that view; it does not make the data secret. The case
records themselves stay in the store, not in the public repository.

## Case against

**Strongest version of the idea:** review behavior is free evidence about where human review adds
value. Recorded automatically, it shows whether the human-in-the-loop lane has a human in the loop,
and lets thresholds be tuned from data.

**Strongest case against:** on this repository today the log would record almost nothing. Every PR is
opened by the owner's account, review happens in conversation, and GitHub holds no reviews. Volume is
a handful of PRs a week across three lanes, far from 20 per cell. GitHub already stores everything the
log derives, and a read-only report over its API shows the same numbers with no new event type, job
or writer identity.

**Answer (judgment):** the case holds for building the stored log now. It does not hold for the
design, because two pieces are worth having before data exists: the record shape, which earned
autonomy's open question 2 needs, and the rules that keep behavior from loosening a lane. Phase 1
below is the read-only report; everything after it waits until reviews happen in GitHub.

| Failure mode | What happens | Mitigation | Residual risk |
|---|---|---|---|
| Review outside GitHub | Every PR looks unreviewed | Separate "reviewed outside GitHub" bucket; ask for GitHub approvals | Timing for those PRs stays unknown |
| Author kind wrong | Agent PRs counted as a person's, or the reverse | Signal order; `agent_signal` stored; `unknown` on weak signals | Tooling that puts a person's email on agent commits |
| Forged lane | A PR posts its own `release-lane` check | Case job recomputes the lane with base-branch code | — |
| Override hidden | A looser lane used by hand leaves no trace | Deploy events carry effective and used lane; production deploys only from CI | Not enforceable for sandboxes where people hold credentials |
| Push after approval | Bad release made neutral | `changed_after_approval` only withholds credit; dismiss stale approvals | — |
| Goodhart | People speed up approvals to look good | Behavior never loosens; no per-person view | Pressure from the summary itself |
| Rubber-stamping read as safety | Fast approvals used to argue low risk | Rule 3 | A policy PR that ignores the rule; see next row |
| Unenforced policy review | A loosening PR merges with no second reviewer | None yet: merges are not gated per lane, there is no branch protection, and the repository has one person | Real until per-lane merge gating and branch protection exist; phase 4 waits on them |
| Low volume | Suggestions from noise | 20-case minimum; bounds, not point estimates | Suggestions rarely fire |
| Case job down | Missing records | Daily schedule; missing record means no credit | Gaps in summaries |
| Secrets exposed to PR code | Store credential leaks | Only the scheduled job holds it; env-var passing; read-only token | Depends on workflow review |
| Re-identification | A small cell names one person | Cells under 5 hidden with complementary suppression | Public GitHub data (see Privacy) |

### Assumptions

| Assumption | Status |
|---|---|
| `lane-at-ref.sh` can classify a closed PR's diff from the base branch | Likely; it works locally. The `release-lane` check has not run in CI yet: since 2026-12-02 GitHub blocks `pull_request_target` in public repositories unless an Actions event policy allows it ([GitHub changelog](https://blog.github.com/changelog/2026-11-02-pull_request_target-blocked-by-default-december-2/)) |
| Deploy events will carry a `prs` list, actor role, effective and used lane | Planned in earned autonomy (PR 16), not built |
| The agent can be given its own GitHub identity | Untested for this project |
| Owners will approve in GitHub rather than in conversation | Untested; a change of habit |
| 20 cases per cell is enough to see a pattern | Speculative; no volume data |

## Build plan

| Phase | Delivers | Precondition |
|---|---|---|
| 0 | This record | — |
| 1 | Read-only summary from GitHub's API, no store: unreviewed share by rules-only lane and author kind, recomputed from each PR's `base.sha` | Owner approves where the command lives (see below); the lane check it relies on is built but blocked from running (see Assumptions) |
| 2 | `review_case` events in the file store, scheduled case job | phase 1 shows reviews happening in GitHub; earned autonomy phase 1 (`EventStore`) |
| 3 | Verdict join; `changed_after_approval` read by the verdict job if earned autonomy adopts it | earned autonomy phase 3; `prs: []` on deploy events |
| 4 | Suggestion PRs (rules 1 to 6) | 20 closed cases in one cell; per-lane merge gating and branch protection |

**Where the code lives.** The summary needs the classifier (to recompute lanes) and the ledger (for
verdicts). The repository's dependency rules allow `apps → ledger` and `classifier → policy`, not
`ledger → classifier`. Earned autonomy proposes a `lanecheck/` unit that may depend on both; the case
job and summary belong there, which needs the owner's approval of that unit's dependency edges.

## Open questions

1. Should the agent get its own GitHub identity (an App or a bot account), so author kind is a strong
   signal and the owner can approve in GitHub?
2. Does a link to a review outside GitHub count as reviewed, or only a GitHub approval?
3. Are suggestion PRs opened by a scheduled job or by a command a person runs?
4. When finer lane buckets arrive ([0004](0004-lane-taxonomy-by-runtime-impact.md)), summaries group
   by them. Is lane and change class enough until then?
