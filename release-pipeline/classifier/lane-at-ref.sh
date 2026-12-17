#!/usr/bin/env bash
# Classify a git diff with the classifier and policy from a TRUSTED ref, not from the working tree.
# A change can then not loosen its own gate by editing the rules it is judged by.
#
#   classifier/lane-at-ref.sh --trusted REF --from A[...B] [--to B] [--claimed LANE] [-- PATHSPEC...]
#
#   --trusted   commit whose release-pipeline/classifier/ and policy/ do the judging (e.g. origin/main)
#   --from/--to what `git diff` compares. Without --to, the working tree is compared to --from.
#               `--from BASE...HEAD` gives a PR's own changes (from the merge base).
#   --claimed   a lane someone asked for. Exit 3 if it is looser than the classifier's lane.
#
# stdout: the classifier's JSON (lane, reasons, files). Exit 0 ok, 3 claimed lane too loose,
# anything else an error, which callers must treat as "not allowed" (fail closed).
# Never runs the LLM reviewer: no API calls, same answer every time.
set -euo pipefail   # bash 3.2 safe (macOS /bin/bash): no empty-array expansions under -u

TRUSTED="" FROM="" TO="" CLAIMED="" PATHS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --trusted) TRUSTED="$2"; shift 2 ;;
    --from)    FROM="$2"; shift 2 ;;
    --to)      TO="$2"; shift 2 ;;
    --claimed) CLAIMED="$2"; shift 2 ;;
    --) shift; PATHS=("$@"); break ;;
    *) echo "lane-at-ref: unknown argument $1" >&2; exit 2 ;;
  esac
done
[[ -n "$TRUSTED" && -n "$FROM" ]] || { echo "usage: lane-at-ref.sh --trusted REF --from A [--to B] [--claimed LANE] [-- PATHSPEC...]" >&2; exit 2; }

REPO="$(git rev-parse --show-toplevel)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# The judge: classifier + policy exactly as committed at the trusted ref.
git -C "$REPO" rev-parse --verify --quiet "$TRUSTED^{commit}" >/dev/null \
  || { echo "lane-at-ref: trusted ref $TRUSTED is not a commit here" >&2; exit 2; }
git -C "$REPO" archive "$TRUSTED" release-pipeline/classifier release-pipeline/policy | tar -x -C "$TMP"

# The evidence: a plain diff. Fixed a/ b/ prefixes, no external diff or textconv, and --text, so
# git config and attributes (diff.mnemonicPrefix, diff.noprefix, diff.external, `*.cls -diff`)
# cannot change or hide the text.
RANGE=("$FROM"); [[ -n "$TO" ]] && RANGE+=("$TO")
git -C "$REPO" -c core.quotePath=true diff --no-color --no-ext-diff --no-textconv --text \
  --src-prefix=a/ --dst-prefix=b/ "${RANGE[@]}" -- ${PATHS[@]+"${PATHS[@]}"} > "$TMP/change.diff"

cd "$TMP/release-pipeline"
python3 - "$TMP/change.diff" "$CLAIMED" <<'PY'
import json, sys
from pathlib import Path

import classifier  # must be the trusted copy in this folder, never an installed one
if not Path(classifier.__file__).resolve().is_relative_to(Path.cwd().resolve()):
    sys.exit(f"lane-at-ref: imported {classifier.__file__}, not the trusted copy")

from classifier.diff import parse_git_diff
from classifier.engine import classify
from classifier.policy import load_policy

policy = load_policy("policy")
result = classify(parse_git_diff(Path(sys.argv[1]).read_text(errors="replace")), policy=policy)
print(json.dumps(result.to_dict(), indent=2))

claimed = sys.argv[2]
if claimed:
    if claimed not in policy.lane_ids:
        sys.exit(f"lane-at-ref: unknown lane {claimed!r}; lanes are {policy.lane_ids}")
    if policy.rank(claimed) < policy.rank(result.lane):
        print(f"lane-at-ref: lane {claimed} is looser than the classifier's {result.lane}", file=sys.stderr)
        sys.exit(3)
PY
