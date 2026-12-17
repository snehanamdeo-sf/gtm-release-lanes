# Pages site

← [Project README](../../README.md) · Related: reads numbers from [evals](../evals/README.md) · Coding agents: [AGENTS.md](AGENTS.md)

**One line:** the public one-page site for this repo, at https://snehanamdeo-sf.github.io/gtm-release-lanes/.

| | |
|---|---|
| Input | [`index.html`](index.html) (template) + two eval summaries from `python -m evals --json` |
| Output | `_site/index.html` and `favicon.svg` |
| Deploys | [`.github/workflows/pages.yml`](../../.github/workflows/pages.yml) on every push to `main` that touches `release-pipeline/` (live site). Optional second host: Vercel, see below |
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
python -m pytest -q pages/tests     # 6 tests
```

## One-time GitHub setting

Settings → Pages → Build and deployment → Source: **GitHub Actions**.

## Vercel (optional second host, for preview URLs)

GitHub Pages stays the live site. Vercel builds the same page from the same commands and adds a
preview URL for every branch and pull request, plus one-click rollback.

| File | Job |
|---|---|
| [`vercel.json`](vercel.json) | Tells Vercel: no framework, run `vercel-build.sh install` then `build`, serve `_site/` |
| [`vercel-build.sh`](vercel-build.sh) | Same steps as `pages.yml`: venv, install classifier + evals, run both splits, `build.py` |

One-time setup (Vercel dashboard, Hobby plan is free):

1. Sign in at vercel.com with GitHub, **Add New → Project**, import `gtm-release-lanes`.
2. **Root Directory:** `release-pipeline/pages`. Leave "Include files outside the root directory" on:
   the build reads `../classifier` and `../evals`.
3. Deploy. Pushes to `main` become production; every other branch and PR gets a preview URL.

Check the Vercel build locally without an account (the CLI only needs a stub project file):

```bash
cd release-pipeline/pages
mkdir -p .vercel && echo '{"projectId":"local","orgId":"local","settings":{"framework":null}}' > .vercel/project.json
npx vercel@latest build      # writes .vercel/output/static/{index.html,favicon.svg}
rm -rf .vercel .venv _site
```
