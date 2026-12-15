# Pages site

**One line:** the public one-page site for this repo, at https://snehanamdeo-sf.github.io/gtm-release-lanes/.

| | |
|---|---|
| Input | [`index.html`](index.html) (template) + two eval summaries from `python -m evals --json` |
| Output | `_site/index.html` and `favicon.svg` |
| Deploys | [`.github/workflows/pages.yml`](../../.github/workflows/pages.yml) on every push to `main` that touches `release-pipeline/` |
| Depends on | [`../evals/`](../evals/) (runs it, reads its JSON). Nothing imports this folder |

```mermaid
flowchart LR
  E["python -m evals<br/>--split dev / holdout --json"] --> B["build.py"]
  T["index.html<br/>{{placeholders}}"] --> B
  B --> S["_site/"]
  S --> P["GitHub Pages"]
```

Eval numbers on the page are never typed in. `build.py` fills `{{holdout_under}}` and friends from the
JSON that CI just produced, and fails if a placeholder has no value. Everything else on the page is
static HTML. Diagrams render in the browser with Mermaid 12.4.1 (pinned, from jsDelivr).

## Build it locally

```bash
cd release-pipeline
pip install -e ./classifier -e ./evals
python -m evals --split dev --json /tmp/dev.json
python -m evals --split holdout --json /tmp/holdout.json
python pages/build.py --dev /tmp/dev.json --holdout /tmp/holdout.json --out /tmp/_site
open /tmp/_site/index.html          # macOS; or any browser
python -m pytest -q pages/tests     # 5 tests
```

## One-time GitHub setting

Settings → Pages → Build and deployment → Source: **GitHub Actions**.
