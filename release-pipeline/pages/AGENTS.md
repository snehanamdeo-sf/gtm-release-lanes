# Agent notes: pages

A static site, not a library. Read [README.md](README.md).

- **Test:** `cd release-pipeline && python -m pytest -q pages/tests` (5 tests, stdlib + pytest).
- **CI / deploy:** `.github/workflows/pages.yml`. Pull requests build and test only; pushes to `main` deploy.
- **Never type a number from the evals into `index.html`.** Add a `{{placeholder}}`, fill it in `build.py` from the evals JSON, and assert it in the tests.
- Claims on the page must match the unit READMEs (status, lanes, demo output). If a unit's status changes, update the Status table here in the same commit.
- Prior-art rows come from the Dec 2026 scan. Don't add a competitor claim without a source link.
- The folder is named `pages`, not `site`: a top-level `site` package would shadow Python's `site` module.
- Keep it one HTML file with inline CSS. No Node build, no Jekyll: the Actions deploy serves `_site/` as is.
