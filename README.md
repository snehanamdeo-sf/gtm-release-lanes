# GTM Release Lanes

An **agent-ready release pipeline** for Salesforce revenue systems. Agents and engineers ship through
one path; each change gets a lane by risk, and after deploy a ledger says exactly which records a
release changed.

```mermaid
flowchart LR
  A["Agent or engineer<br/>opens a PR"] --> C["classifier<br/>which lane?<br/>(release-lane check)"]
  C --> G["lane gates (planned)<br/>auto-merge / approve / human-led"]
  G --> D["deploy<br/>apps/salesforce-org"]
  D --> L["ledger<br/>which records changed?"]
  L -. "bad release" .-> F["fix plan<br/>revert / conflict"]
```

## Where things are

```text
gtm-release-lanes/
├── README.md            you are here
├── AGENTS.md            rules for coding agents (CLAUDE.md points to it)
├── .github/workflows/   one CI job per unit
└── release-pipeline/    the project: one folder per unit
    ├── policy/              lane rules as YAML
    ├── classifier/          diff → lane
    ├── evals/               labeled diffs → safety metric, CI gate
    ├── ledger/              release → records it changed
    ├── apps/salesforce-org/ the demo org the pipeline deploys
    ├── demos/bad-release/   the whole loop in one script
    └── pages/               the public site (GitHub Pages)
```

**Lane enforcement:** every PR gets a `release-lane` check computed with the base branch's classifier and policy, so a PR cannot loosen its own gate (reported, not yet required for merge), and `deploy.sh` refuses a lane looser than the classifier's. Edits to `classifier/`, `evals/`, `policy/`, the deploy scripts and `.github/` are always `ai_assisted`. Branch protection that requires human approval per lane is not set up yet.

**Site:** https://snehanamdeo-sf.github.io/gtm-release-lanes/

Start with [release-pipeline/README.md](release-pipeline/README.md). Every unit has a README.md for people and an AGENTS.md for coding agents.

## Try it (no Salesforce org)

```bash
cd release-pipeline
pip install -e ./classifier -e ./evals
python -m evals --split holdout
bash demos/bad-release/run_offline.sh
```

## License

[MIT](LICENSE) © 2026 Sneha Namdeo
