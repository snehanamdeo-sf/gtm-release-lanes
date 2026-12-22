# Design: earned autonomy for the agentic lane

Part of [GTM Release Lanes](../../README.md) · unit: [ledger](README.md)

Status: **proposed, not built.** Depends on lane enforcement (batch B, merged in PR 15; its CI check does not run yet, see [Dependency on lane enforcement](#dependency-on-lane-enforcement)). Decision owner: Sneha. Related records: [0001 review case log](../../docs/design/0001-review-case-log.md), [0002 ledger storage](../../docs/design/0002-ledger-storage.md).

**In one sentence:** a change class keeps the `agentic` lane only while its recent releases are clean; one bad release sends it back to human review, and it earns the lane back after a run of clean ones.

The idea comes from Red Hat's "earned autonomy" framework ([Red Hat, Dec 8 2026](https://www.redhat.com/en/blog/when-coding-agents-outpace-code-review-framework-earned-autonomy)): automatic merging is granted per class of change from a track record, starts at zero, and pauses for the affected class when a defect escapes. Red Hat gives no numbers for how much track record is enough. The thresholds below are this design's own.

## Contents

1. [Why](#why)
2. [Where it sits](#where-it-sits)
3. [Change classes and releases](#change-classes-and-releases)
4. [Clean, bad and suspect releases](#clean-bad-and-suspect-releases)
5. [States, promotion and demotion](#states-promotion-and-demotion)
6. [The autonomy table](#the-autonomy-table)
7. [Where state lives, and who may write it](#where-state-lives-and-who-may-write-it)
8. [Where the listeners run](#where-the-listeners-run)
9. [Dependency on lane enforcement](#dependency-on-lane-enforcement)
10. [Case against, and failure modes](#case-against-and-failure-modes)
11. [Build plan](#build-plan)
12. [Open questions](#open-questions)

## Why

Today the lane is a pure function of the diff. `policy/change_catalog.yaml` says help text on a standard object is `agentic`, and it stays `agentic` no matter what the last ten help-text releases did. The ledger can already show which records a release changed and compute a fix plan for it, but nothing feeds that back into the lane, and nothing records that a fix plan was ever applied.

Earned autonomy closes that loop. It also gives a safe way to **widen** the catalog later: a class such as `automation_nonfinancial` could be marked "may be agentic once earned" instead of being switched on by a policy edit.

## Where it sits

The autonomy check is one more stage that can only **raise** a lane, the same rule the optional LLM reviewer follows in `classifier/engine.py`. It never lowers one, so `agentic` still needs a positive catalog match.

```mermaid
flowchart LR
  PR["PR diff"] --> C["classifier<br/>lane + change classes"]
  C --> A{"autonomy floor<br/>for those classes"}
  A --> E["effective lane<br/>= stricter(classifier, floor)"]
  E --> K["lane check (batch B)<br/>CI status + deploy.sh"]
  K --> D["deploy"]
  D --> L[("ledger event log<br/>deploys, verdicts, pauses")]
  L --> V["verdict evaluator<br/>clean / bad / suspect"]
  V --> L
  L --> S["autonomy state<br/>derived, never stored"]
  S --> A
```

| Step | Input | Output | Owner unit |
|---|---|---|---|
| Classify | diff | lane, change-class id per file | classifier |
| Floor | class ids, event log, `policy/autonomy.yaml` | `human_in_the_loop` or none, per class | ledger (`autonomy.py`, new) |
| Combine | classifier lane, floor | effective lane | `lanecheck/` (new unit, batch B) |
| Record | deploy | deploy event with `classes`, `prs`, `actor_role`, `effective_lane`, `used_lane` | ledger (`record_deploy.py`) |
| Judge | deploy events, revert detection, fingerprints, clock | verdict events | ledger (`verdicts.py`, new) |

## Change classes and releases

**A change class** is the id of the `change_types` entry in `policy/change_catalog.yaml` that set a file's base lane. The classifier already emits it: `--json` returns `files[].matched`, which lists the base change-type id first and then the guard ids (`classifier/rules.py`). When no change type matched, the list holds only guard ids; such a file is never `agentic`, so it never carries a class here.

**A release carries a class only if nothing raised its lane.** A new report matches `new_report`, but if `money_vocabulary_in_logic` raises it to `ai_assisted`, it is a different kind of change from the ones `new_report` earned its record on. Guards are not the only thing that raises a lane: change-level escalators (`large_change`, `test_edits_with_logic`, `removed_assertions`) and the LLM reviewer do too, without touching a file's `matched` list. And `matched` also lists guards that fired without raising anything. So the test is on lanes, not on lists: a release carries class C only if the classifier's final lane for the whole release (rules plus LLM, before the autonomy floor) equals C's catalog lane. Otherwise the release is neutral.

Only classes whose catalog lane is `agentic` are tracked. Today that is six: `field_help_text`, `custom_label_copy`, `new_test_class`, `list_view_standard`, `validation_error_copy`, `new_report`. Every other class already has a person in the loop.

**A class's identity includes its definition.** History is keyed on the pair (change-type id, hash of its `match` block). If someone widens what `field_help_text` matches, the widened class starts at `earning` with no history. The old record described different changes. Because the state function only sees today's catalog, every deploy event and every grant stores the pair, not the id alone: `classes: [{id, match_hash}]`.

**Granularity.** Three options were weighed:

| Class key | Classes today | Strength | Weakness |
|---|---|---|---|
| change-type id | 6 | Enough volume per class to ever earn; matches how the catalog is reviewed | One bad help-text change pauses help text on every object |
| change-type id × object | 6 × objects touched | A bad Account list view doesn't pause Case list views | Volume per class is tiny; most classes never reach the threshold |
| change-type id × team (CODEOWNERS) | 6 × teams | Matches who answers for the defect | Needs CODEOWNERS wired into the classifier; ownership drifts |

**Recommendation (judgment):** change-type id. Revisit when a class sees more than about 20 releases a month.

**A release is a deploy, not a PR.** Verdicts are about what reached the org. Today `deploy.sh` deploys the whole `force-app/` working tree, allows tracked uncommitted edits (it records `+dirty`), and `record_deploy.py` derives components from file hashes changed since the last recorded deploy. So one deploy can carry several PRs. For autonomy to mean anything, the deploy path has to:

1. classify the **deployed** diff (last recorded sha to the deployed tree), not only each PR;
2. treat a deploy with uncommitted changes as neutral, since it can't be tied to one PR (`deploy.sh` refuses untracked files in `force-app/` but classifies tracked edits strictly rather than refusing them, which is fine for lanes but gives autonomy nothing to credit);
3. allow an `agentic` deploy only when it carries exactly one PR of exactly one class.

**Only single-class releases count.** A release counts for a class only when **every** file in the deployed diff carries that same class. It then credits or demotes that class. A mixed release, including a human-led one that happens to carry a help-text file next to Apex, is **neutral**: it neither credits nor demotes any class. A reviewer looking at the Apex was not vouching for the help text, and a defect in the Apex says nothing about the help text. Manual `bad` labels on a mixed release can name the class at fault explicitly.

## Clean, bad and suspect releases

A verdict is an event about one release. Events are ordered by their **position in the log**, and every time-based rule (window length, one credit per day, freshness) uses the time **the store** stamped on append, never a time the writer supplies. `record_deploy.py` accepts a `--deployed-at` argument today; that value is kept as information and never used for these rules.

**A deploy earns nothing until it is confirmed.** The verdict job checks each deploy event against the org's own deploy history (the Salesforce deploy id, which the deploy path must record). An unconfirmed deploy is neutral, so a fabricated deploy event cannot earn a credit. The deploy id is unique in the store, so one real deploy can't be recorded twice.

| Signal | Source | Verdict |
|---|---|---|
| A later release restores the file hashes this release changed | revert detection in `verdicts.py`, from `record_deploy.py` hashes | **bad** (reason `defect` by default) |
| A fix plan for the release is applied | a new `fix_applied` event, recorded when the data-fix release deploys | **bad** |
| A person labels the release `bad` with a reason | `release_ledger verdict <id> bad --reason ...` | **bad** |
| A fingerprint total moves outside its band within the window | `fingerprint` query | **suspect** |
| A person labels a suspect release `clean` | CLI | clears **suspect** only; the release then earns a credit when its window closes, like any other |
| The window closes with no bad or suspect signal, and the data covers the window | evaluator | **clean** |

Verdict events carry `release_id` and an optional `class: {id, match_hash}`. A manual `bad` on a mixed release uses `class` to name the class at fault; without it, a bad verdict on a mixed release is recorded but demotes nothing.

**Precedence.** `bad` is sticky. A later `clean` label does not erase it. Only a `retract` event, written by an authorized person with a reason, removes a `bad` verdict, and the retraction stays in the log. `clean` only clears `suspect`.

**Reverts.** Revert detection does not rely on the reverting release declaring itself: a release that restores prior hashes is a revert whether it says so or not. The default reason is `defect`. Only a person may change it to `business_change` (someone changed their mind), which makes the revert neutral. A revert release never earns a credit for its own class.

**Windows.** A window closes only when two things hold: its length has passed, and the subscriber has drained the event bus past the window's end. A clock alone is not evidence. Concretely, `subscriber_position` is an event the subscriber appends after **every** successful run, even one that found no changes, meaning "drained to the bus tip as of T", with T the store time read **before** the run's final fetch, so changes published during the append are not counted as drained. A replay id alone can't serve, because `subscribe.py` stores it as an opaque value and a quiet org produces no ids to tie to a time. Defaults: 7 days for classes that write record data, 1 to 2 days for write-free classes. All six agentic classes today are write-free (help text, labels, list views, validation copy, new reports, new test classes; `writeset.py` skips test classes), so their only bad signals are reverts and human labels. "Clean" for them means "nobody reverted or complained within two days." That is honest but thin.

A data signal that compares attributed changes against a release's `writes` list was considered and dropped: attribution only names a release that already writes the field, so it could never fire.

## States, promotion and demotion

```mermaid
stateDiagram-v2
  [*] --> earning: class (id + match hash) appears as agentic
  earning --> granted: N credits, no pause or open suspect
  earning --> paused: N credits, but a pause or open suspect
  granted --> paused: open suspect, or manual pause
  paused --> granted: every suspect cleared AND no manual pause
  paused --> earning: a suspect becomes bad
  granted --> earning: bad verdict (counter reset, N doubles)
  earning --> earning: bad verdict (counter reset, N doubles)
```

| State | Floor | Lane effect |
|---|---|---|
| `earning` | `human_in_the_loop` | A person approves each release; each clean one counts toward N |
| `granted` | none, until the open-window cap is hit | Classifier lane stands; `agentic` merges automatically |
| `paused` | `human_in_the_loop` | Counter is kept; waits for people |

The state is a function, not a set of transitions anyone can trigger:

```text
bads    = bad verdicts for this class, minus any that a later `retract` event removed
since   = the later, by log position, of (latest of bads, latest non-revoked grant event for this id + match hash)
counter = (N if that is a grant, else 0) + confirmed clean single-class credits after `since`
N       = min(promote_after_clean × demote_multiplier ^ len(bads counted by id, across all match hashes),
              max_promote_after)
if max_idle_days is set and no confirmed release of this class landed in the last max_idle_days:
    since = the moment the idle period was reached; counter = 0     # rule 9

if counter < N                                   -> earning
elif active manual pause OR any open suspect     -> paused
else                                             -> granted  (floor rises to human_in_the_loop
                                                              while open windows ≥ max_open_windows)
```

**Rules**

1. **Start at zero.** A class enters as `earning`, including the six existing agentic classes when this ships, unless the owner grants one (rule 6).
2. **Human-approved releases count.** While `earning`, single-class releases go through `human_in_the_loop`, and clean ones count toward N. Without this a class could never build a record. The record therefore measures the agent and its reviewer together, not the agent alone.
3. **Promote** after N clean single-class releases since the last bad one. N defaults to 5.
4. **Demote** on any bad verdict: counter reset, N doubles (5, 10, 20, capped at 40). A bad verdict found after the window closed still demotes.
5. **Pause** is two independent inputs: an active manual pause, or any open suspect. Clearing one does not clear the other. A manual pause takes effect at the next lane check and needs no review. Unpausing needs an authorized person (see [who may write](#where-state-lives-and-who-may-write-it)).
6. **A manual grant is a dated starting state,** not a permanent switch. When an edit adding a grant merges, the CI job appends a `grant` event with the class's current `match_hash`; the store stamps its time and log position. Any date typed into the YAML is ignored. The grant counts as N credits at that position; any bad verdict after that date demotes as usual. Bad verdicts before the grant still count toward N's doubling, so a granted class that fails again needs more evidence than one that never failed. Grants are edits to `policy/autonomy.yaml`, so they go through the strictest lane. Loosening is slow on purpose; tightening is instant.
7. **Rate limit.** At most one clean credit per class per calendar day, so splitting work into many tiny releases doesn't farm a record.
8. **Open-window cap.** A `granted` class may have at most `max_open_windows` (default 2) automatically merged releases still waiting for a verdict. Past that, the floor is `human_in_the_loop` until a window closes. Without the cap, a granted class could ship any number of releases before the first bad verdict lands.
9. **Idle decay (optional).** A class with no confirmed release for `max_idle_days` has its counter reset to 0, whatever its state, and keeps its current N. Off by default.

**What N=5 does and doesn't show.** With zero failures in n trials, the exact one-sided 95% upper bound on the failure rate is 1 − 0.05^(1/n). Five clean releases rule out a failure rate above about 45%; ten, above about 26%; thirty, above about 9.5%. (The "rule of three", 3/n, overstates the bound at small n.) This mechanism does not prove a class is safe. It catches classes that fail often, pauses them without anyone having to remember to, and ties catalog growth to a record instead of an opinion.

## The autonomy table

Thresholds live in `policy/autonomy.yaml`, next to the catalog they qualify. Sales and ops can propose edits in GitHub's web editor; because the file sits under `policy/`, the classifier already treats any edit as `PipelineConfig` (strictest lane, two reviewers).

```yaml
# policy/autonomy.yaml (proposed)
version: 1
defaults:
  promote_after_clean: 5       # N for a class that has never failed
  demote_multiplier: 2         # N doubles after each bad verdict
  max_promote_after: 40
  window_days: 7               # for classes that write record data
  credits_per_day: 1           # rule 7
  max_open_windows: 2          # rule 8
  max_idle_days: null          # rule 9, off
classes:
  field_help_text:       {window_days: 2, owner: sales-ops}
  custom_label_copy:     {window_days: 2, owner: sales-ops}
  list_view_standard:    {window_days: 2, owner: sales-ops}
  validation_error_copy: {window_days: 2, owner: sales-ops}
  new_report:            {window_days: 2, owner: revops-analytics}
  new_test_class:        {window_days: 1, owner: platform}
grants: []                     # rule 6: [{class, by, reason}]; no date (the grant event's store time is used)
```

The table holds **configuration only**. Counters and states are computed.

Validation: every key under `classes` must be a change-type id whose catalog lane is `agentic`. `lanecheck/` validates this when it loads both files through the classifier's policy loader, and fails loudly, the same way a bad lane id fails today.

## Where state lives, and who may write it

**State is derived, not stored.**

```text
autonomy_state(event_log, autonomy.yaml, catalog match hashes) -> {class: state, counter, N, open_windows}
```

Durable storage holds only an **append-only event log**: deploys, `fix_applied`, verdicts, retractions, pauses, unpauses, grants, revokes, subscriber positions. No mutable counter exists to be edited, and any past state can be rebuilt by replaying the log up to a position. That replay is the audit trail.

```json
{"type": "verdict", "release_id": "421", "verdict": "bad", "source": "revert", "reason": "defect", "by": "verdict-job"}
{"type": "pause", "class": "field_help_text", "by": "jane@ops", "reason": "investigating 421"}
```

**Append-only is not enough: each event type has its own writer.** The deploy recorder runs on the deploy path, which an agent can reach (today it is `deploy.sh`, which the agent invokes). If any writer could append any event, an agent could append `clean`, `unpause`, or a freshness marker. So:

| Event | Who may write it | How the store checks |
|---|---|---|
| `deploy`, `fix_applied` | the deploy path | the deploy identity can append only these types |
| verdict `bad`, `suspect`, window-close `clean`, `subscriber_position` | the scheduled verdict job | its own identity, not reachable from a PR or `deploy.sh` |
| `pause` | anyone in the class's owner team, or the verdict job | authenticated person |
| `unpause`, `clean` on a suspect, `retract`, revert reason `business_change` | a named approver role per class | authenticated person, and never the PR author |
| `bad` (manual) | anyone in the owner team | authenticated person |
| `review_case` | the scheduled review-case job ([review case log, record 0001](../../docs/design/0001-review-case-log.md)) | its own identity; it may append only this type |
| `grant`, `revoke` | a post-merge CI job on the base branch, when an edit to `grants` in `policy/autonomy.yaml` merges | its own identity; never the deploy identity. Removing a grant from the YAML appends `revoke`, which returns the class to its computed state without the grant |

The store rejects any event type that a writer is not listed for above.

Today the ledger reads JSON, JSONL and CSV from a folder into in-memory SQLite (`store.py`), with no store interface and no identity. This design adds `EventStore` with `append(event, identity)` and `read(since=None)`, and ships a file implementation first (identity is trusted there; it is for mock data and CI only). The production store is a choice:

| | Append-only git (protected branch) | Hosted Postgres behind `EventStore` | Salesforce custom objects |
|---|---|---|---|
| Per-event-type writers | Hard: a push is all or nothing; needs separate branches or a server-side check | **Native**: one role per writer, insert-only grants, a check on `type` | Possible with sharing rules, but see below |
| Audit separation from the gated agent | Good only if no agent-reachable job can push | Best | **Weak**: the pipeline deploys metadata into the same org, so a release can change the objects, triggers or permissions that guard the log |
| Tamper evidence | Commit history, optional signed commits | Needs an audit table or WAL archive | Field history: 20 fields per object, limited retention |
| Concurrent writers | Push races; retry loop needed | Fine | Fine |
| New infrastructure | None | A database, secrets, a driver outside the stdlib | None, but API limits apply |
| Sales/ops can see it | Via a rendered report | Via a dashboard | Natively, in reports |

**Recommendation (judgment):** the file store for mock data and CI, then **Postgres behind `EventStore`** for the first live use. [Record 0002](../../docs/design/0002-ledger-storage.md) weighs the same options for the whole ledger and leans the same way. An earlier draft recommended append-only git first; per-event-type writers changed that, because git can only say "this bot may push" and the deploy bot is the identity that must not write verdicts. Salesforce gets a read-only mirror for sales and ops visibility, never the source of truth.

Strongest case against: Postgres is new infrastructure and a secret for a portfolio demo with a handful of releases, and it breaks "no service needed to try it". It fails as a choice if nobody runs it. Mitigation: phases 1 to 3 run entirely on the file store; Postgres arrives only with the live scheduled job in phase 4.

**The ledger stays standard-library only.** `autonomy.py` takes the table as an already-parsed dict. `lanecheck/`, which depends on the classifier and so already has PyYAML, parses `policy/autonomy.yaml` and passes it in.

## Where the listeners run

| Listener | What it does | Where it runs | Why there |
|---|---|---|---|
| Deploy recorder | Appends the deploy event with `classes`, `prs`, `actor_role`, `effective_lane`, `used_lane`, deploy id | In the CI deploy job (inside `deploy.sh` for the demo org, as today) | It must run exactly when a deploy succeeds |
| CDC subscriber (`subscribe.py`) | Pulls record changes; appends `subscriber_position` | Scheduled job, bounded run from the last replay id | See below |
| Verdict evaluator (`verdicts.py`, new) | Detects reverts, checks fingerprints, closes windows | Same job, after the subscriber, only if the subscriber succeeded | Needs fresh record changes |
| Autonomy floor | Reads the log, computes state | In the PR lane check and again in the CI deploy job | Computed at decision time, never cached |

**Scheduled job, not an always-on service.** Salesforce keeps change events on the event bus for three days ([Salesforce docs](https://developer.salesforce.com/docs/atlas.en-us.change_data_capture.meta/change_data_capture/cdc_subscribe_delivery.htm)). A job every 30 to 60 minutes that resumes from its stored replay id loses nothing unless it misses three days in a row. A GitHub Actions schedule is enough for a demo org. An always-on container becomes worth it when changes must be judged within minutes.

Two known traps with the Actions schedule:

- In a public repository, scheduled workflows are disabled after 60 days without repository activity ([GitHub docs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/disable-and-enable-workflows)). A quiet repo would stop judging releases.
- The job needs org credentials and its own store identity as secrets. The PR workflows must not be able to read them.

**Fail closed on stale state.** The freshness signal is the subscriber's `subscriber_position`, not a heartbeat from the evaluator, because the evaluator could run after a failed subscribe. If the lane check finds no position newer than 6 hours, or can't read the log, every tracked class is treated as `paused`. Stale evidence never grants autonomy, and windows can't close clean on missing data.

## Dependency on lane enforcement

Batch B merged in PR 15. Since then `deploy.sh` refuses a lane looser than the classifier's, but by its own header that guards against mistakes, not against whoever runs it. The PR-time check does not run at all yet: every run of `release-lane.yml` ends in `startup_failure`, because GitHub blocks `pull_request_target` in public repositories by default since 2026-12-02 ([GitHub changelog](https://blog.github.com/changelog/2026-11-02-pull_request_target-blocked-by-default-december-2/)). How to fix that is undecided. Allowing `pull_request_target` for this one workflow through an Actions event policy keeps the design as is. Redesigning the check (for example, `pull_request` to collect the diff and a separate trusted job to classify and post) works too, as long as the trusted job still runs the **base branch's** classifier and policy, which item 1 below depends on.

Status against what earned autonomy needs, as of 2026-12-22:

| Need | `main` after PR 15 |
|---|---|
| Base-branch classifier in the PR check | Built, **never run**: `release-lane.yml` on `pull_request_target`, classifier and policy from `git archive` of the base sha. GitHub's default blocks the trigger (above). Once it runs, it reports and doesn't block (backlog B1) |
| A place for the floor | Not built. Shared entry point `classifier/lane-at-ref.sh` is called by both CI and `deploy.sh`; the floor can go there or in `lanecheck/` |
| Deploys only from CI | Not built. `deploy.sh` and the apps README state that it guards against mistakes, not against whoever runs it |
| Deployed-diff classification | Done in `deploy.sh` (working tree vs last ledger sha; unknown or `+dirty` base → empty tree, stricter) |
| `classes`, `prs`, `actor_role`, `used_lane`, deploy id in the ledger record | Not built; the record holds the lane only |
| `ledger/` in `CONTROL_PREFIXES` | Not built; PR 15 and the classifier fixes in PR 17 left it out |

In detail, earned autonomy needs:

1. A CI lane check that runs the **base branch's** classifier and policy, so a PR can't edit `autonomy.yaml` and benefit in the same change.
2. A combine step, `effective = stricter(classifier_lane, floor)`, in a new `lanecheck/` unit. The repo's dependency rules allow only `classifier → policy`, `evals → classifier`, `apps → ledger` (plus `demos` and `pages`); `lanecheck → classifier` and `lanecheck → ledger` are new edges that need the owner's approval and an AGENTS.md update.
3. **Production deploys run only in CI,** from the merged base-branch sha, with org credentials no agent can read. A check inside `deploy.sh` is not enforcement: the agent runs that script from a working tree it can edit, with sf CLI credentials it holds, and could skip the check or call `sf project deploy start` directly, in which case nothing is recorded at all. The CI deploy job classifies the deployed diff, refuses a lane looser than the effective lane, and passes `classes`, `prs` (a list: a human-led release can carry several), `actor_role` (agent or person), `effective_lane`, `used_lane` (the lane it actually deployed under) and the Salesforce deploy id to `record_deploy.py`. `deploy.sh` stays as a convenience for people and for the demo org.

   The floor can rise between merge and deploy (a bad verdict lands, the open-window cap is hit, or two agentic PRs end up in one deploy). Then the deploy job does not fail or skip silently: it waits on a GitHub environment approval by a person in the class's owner team, and the approval is recorded as the deploy's effective lane `human_in_the_loop`. Deploy jobs run one at a time (a CI concurrency group), and the open-window count is read inside that serialized job, so two deploys can't both see one free window.
4. The one-PR, one-class rule for `agentic` deploys.
5. `release-pipeline/lanecheck/` and `release-pipeline/ledger/` (at least `autonomy.py`, `verdicts.py` and the store) added to `CONTROL_PREFIXES` in `classifier/sfdx.py`. `policy/` is already there; neither of these is.

Built before the PR check runs and blocks, earned autonomy would compute a floor nobody reads.

## Case against, and failure modes

**Strongest version of the idea:** the pipeline learns from its own releases, so a class that keeps failing loses the fast lane automatically, and the catalog can grow only as fast as evidence supports.

**Strongest case against:** the only reason to build past a kill switch is catalog expansion to classes that write record data, and that is exactly the evidence the ledger can't yet produce:

- The ledger's own README says a bad release keeps changing data "for days or weeks", longer than a 7-day window.
- Flows are not parsed into `writes`, and `automation_nonfinancial` includes Flows, so Flow damage gives no data signal.
- Rule 2 measures the agent and its human reviewer together. A record earned under review says little about the agent unreviewed.
- Today's six agentic classes write no data, so for them the mechanism is a revert detector with extra steps.

A per-class manual kill switch would give most of today's safety for a fraction of the code.

**Answer (judgment):** this case holds for now. The build plan ships the kill switch first and makes everything after it wait on two preconditions: Flow writesets in the ledger, and a window length measured from real data rather than guessed. If the catalog is never widened, stop after phase 1.

| Failure mode | What happens | Mitigation | Residual risk |
|---|---|---|---|
| **Low volume** | A class ships twice a quarter; it takes years to reach N, and N=5 proves little | Human-approved releases count (rule 2); show the 95% bound next to each state | Real. Low-volume classes stay human-reviewed |
| **Ambiguous "bad"** | Business reverts, noisy fingerprints, defects nobody links to a release | Hash-based revert detection with `defect` as default; suspect pauses but never demotes | Unlabelled defects make every class look clean |
| **Suspect fatigue** | Fingerprints move for other reasons; classes pause often; people stop labelling | Per-total bands; only classes whose writes overlap the moving total get suspects | Bands tuned wide to stop noise let real damage pass |
| **Class too coarse** | One bad help text on Quote pauses help text everywhere | Accept; split by object once volume allows | Some unnecessary review |
| **Class too fine** | Classes never earn | Don't split below ~20 releases a month | — |
| **Bundled deploys** | One defect demotes unrelated classes | Deployed-diff classification; one PR, one class for agentic; mixed releases neutral | Mixed releases teach nothing |
| **Self-written evidence** | An agent appends `clean`, `unpause` or a freshness marker | Per-event-type writers; freshness from the subscriber | Depends on store identities being set up correctly |
| **Fake or backdated deploys** | An agent appends deploy events that never happened, or backdates them past the window | Store-stamped time for every time rule; deploys confirmed against the org's deploy history before they earn | Depends on the org's deploy history being readable by the verdict job |
| **Deploy outside the pipeline** | An agent runs `sf project deploy start` itself; nothing is recorded or checked | Production deploys only from CI; agents hold no production credentials | Not enforceable for sandboxes or the demo org, where the agent holds credentials |
| **Gaming by splitting** | Many tiny releases farm credits | One credit per class per day; reverts earn nothing | An agent can still wait it out |
| **Burst while granted** | Many releases ship before the first verdict | Open-window cap (rule 8) | Up to `max_open_windows` bad releases per class |
| **Class redefined** | A widened `match` keeps an old record | History keyed on match hash | A semantic change without a match change (e.g. an object moved between tiers) isn't caught |
| **Stale state** | Scheduler disabled, log unreadable | Subscriber position older than 6 h → paused | A long outage pauses all agentic work (safe, slow) |
| **Self-modification** | An agent PR edits `autonomy.yaml` or the evaluator | Base-branch classifier; `policy/` and ledger code in the strictest lane | Depends on the PR check running (not yet) |

**Assumptions**

| Assumption | Status |
|---|---|
| Change-type ids and match blocks are stable enough to key history on | Likely; any edit resets a class, which is the intended cost |
| Someone will label releases and approve unpauses | **Untested.** Nothing works without it |
| CDC three-day retention covers scheduler gaps | Established (Salesforce docs, linked above) |
| Agentic release volume is high enough for any class to earn | **Untested.** No real volume data; the demo org has a handful of releases |
| A PR job can run the base branch's classifier | Built in PR 15, **unverified in CI**: the check has never started because of GitHub's `pull_request_target` default |
| Hash-based revert detection catches real reverts | Likely for whole-file reverts; partial reverts are missed |

## Build plan

Each phase ends with something that runs and is tested.

| Phase | Delivers | Precondition | Size (estimate) |
|---|---|---|---|
| 0 | This document | — | — |
| 1 | Manual pause per class: file `EventStore`, `pause`/`unpause` events, floor read in the lane check | the PR check runs in CI | ~120 lines + tests |
| 2 | `autonomy.py` state function, `policy/autonomy.yaml`, mock events that tell a story (a class earns, fails, re-earns), `release_ledger autonomy` command | phase 1; owner decides to widen the catalog | ~200 lines + tests |
| 3 | `verdicts.py`: hash-based reverts, `fix_applied`, fingerprint suspects, windows gated on subscriber position, `verdict` CLI | phase 2; Flow writesets in the ledger | ~200 lines + tests |
| 4 | Scheduled job, Postgres `EventStore` with per-type writers | phase 3; a live org | ~150 lines + workflow |

## Open questions

1. Should the six existing agentic classes start at `earning` (rule 1) or be granted on day one? Starting at `earning` pauses all agentic merges until each class has five clean releases.
2. Does a reviewer's requested change on an `earning` release count against it? Red Hat suggests checking what reviewers corrected. Proposed (from [record 0001](../../docs/design/0001-review-case-log.md)): a release earns a clean credit only if every PR in it has a counted GitHub approval (a User account that is neither the author nor an agent) and nothing changed after that approval, compared with `git patch-id --verbatim`. Anything else withholds the credit but never cancels or softens a bad verdict, so a push after approval can't turn a bad release neutral. Two consequences: auto-merged `agentic` releases in a `granted` class earn no credits (they have no approval by design; demotion still works), and PRs 8 to 18 have no GitHub reviews (checked 2026-12-22), so no class earns anything until approvals happen in GitHub.
3. Who is the approver role per class for unpause and retraction? Proposed: one named person per owner team, never the PR author.
