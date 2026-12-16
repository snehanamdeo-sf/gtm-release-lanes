#!/bin/sh
# Vercel build for the pages unit. Vercel runs it from release-pipeline/pages/
# (the project's Root Directory) in two phases, like CI's pages.yml:
#   install: make a venv and install classifier + evals
#   build:   run the evals and fill index.html, writing _site/
# Same steps as .github/workflows/pages.yml, so both hosts publish the same numbers.
set -eu
cd "$(dirname "$0")"
VENV="${VENV:-.venv}"
case "${1:-}" in
  install)
    python3 --version
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q ../classifier ../evals
    ;;
  build)
    PY="$PWD/$VENV/bin/python"
    TMP="$(mktemp -d)"
    (cd .. && "$PY" -m evals --split dev --json "$TMP/dev.json" \
           && "$PY" -m evals --split holdout --json "$TMP/holdout.json")
    "$PY" build.py --dev "$TMP/dev.json" --holdout "$TMP/holdout.json" --out _site
    ;;
  *) echo "usage: sh vercel-build.sh install|build" >&2; exit 2 ;;
esac
