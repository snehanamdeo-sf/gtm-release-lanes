# Agent-ready release pipeline (Salesforce)

← [Project README](../README.md) · Related: units: [policy](policy/README.md) · [classifier](classifier/README.md) · [evals](evals/README.md) · [ledger](ledger/README.md) · [apps](apps/salesforce-org/README.md) · [demo](demos/bad-release/README.md) · [pages](pages/README.md)

One path to production for agents and engineers. Each change gets a **lane** based on what
it touches and how hard it is to undo. Design doc: *Agent-Ready Release Pipeline* (artifact).

## Units

Each folder is one unit: its own README (for people), AGENTS.md (for coding agents) and tests. policy, classifier and evals share one CI job, since a policy change has to pass the eval gate.

| Unit | One line | Status |
|---|---|---|
| [`policy/`](policy/) | Lanes, object risk tiers, change catalog. YAML only | ✅ |
| [`classifier/`](classifier/) | Diff → lane. Rules set the floor, the LLM can only raise it | ✅ rules; LLM path not run live |
| [`evals/`](evals/) | 185 labeled diffs → under-classification rate, CI gate | ✅ |
| [`ledger/`](ledger/) | Release → the records it changed, and what they were before | ✅ mock + offline replay, live untested |
| [`apps/salesforce-org/`](apps/salesforce-org/) | The thing being deployed: quote-to-cash demo org + deploy scripts | ✅ builds, not yet deployed |
| [`demos/bad-release/`](demos/bad-release/) | Ship a bad discount trigger, list exactly the quotes it changed | ✅ offline, live needs an org |
| [`pages/`](pages/) | The public one-page site; eval numbers filled in by CI | ✅ builds; deploys after merge |

## How the units connect

```mermaid
flowchart LR
  subgraph decide["Before deploy"]
    PR["git diff"] --> C["classifier/"]
    P["policy/<br/>lanes + rules"] -.read by.-> C
    EV["evals/<br/>labeled diffs"] -.scores.-> C
    C --> LANE{"lane"}
  end
  subgraph ship["Deploy"]
    LANE --> D["apps/salesforce-org/<br/>scripts/deploy.sh"]
    D --> ORG[("Salesforce org")]
  end
  subgraph after["After deploy"]
    D -- "release + write-set" --> L[("ledger/")]
    ORG -- "change events" --> L
    L --> R["which records did<br/>release N change?"]
  end
  DEMO["demos/bad-release/"] -.runs the whole loop.-> PR
```

Dependencies only point one way: `classifier → policy`, `evals → classifier`, `apps → ledger`,
`demos → apps + ledger + classifier`, `pages → evals`. Nothing imports a demo.

## The three lanes

| Lane | Who writes / approves | Examples |
|---|---|---|
| `agentic` | Agent writes, pipeline merges | help text, new tests, list views |
| `human_in_the_loop` | Agent writes, person approves | new non-financial field, Case flow, UI |
| `ai_assisted` | Person leads, AI helps | Quote rules, permissions, deletes, CPQ data |

Canonical list: [`policy/lanes.yaml`](policy/lanes.yaml).

## Try it in 2 minutes (no org)

```bash
cd release-pipeline
python3 -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -e ./classifier -e ./evals
python -m evals --split holdout              # how often a risky change slips to a looser lane
bash demos/bad-release/run_offline.sh        # bad release → the exact quotes it changed
```

## Planned (not built yet)

`core/` and `plugins/` from the deploy plugins plan (one `DeployTarget` interface, Salesforce and
container targets). Folders appear when the code does. Design notes for lane enforcement, ledger
storage and earned autonomy: [project README](../README.md#design-notes-proposed-not-built).
