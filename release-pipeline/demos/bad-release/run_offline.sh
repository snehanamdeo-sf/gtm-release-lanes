#!/usr/bin/env bash
# The bad-release demo with no Salesforce org: same code path, recorded events.
#
#   release 500  good policy: cap discounts at 30% unless deal desk approved
#   snapshot     Q1 15%, Q2 20%, Q3 5%, Q4 25% (approved)
#   release 501  BAD: cap every quote at 10%, approval ignored, its test deleted
#   reps edit    status changes on Q1..Q4; the trigger rides along
#   release 502  fix: good policy back
#   rep          Raj sets Q2 to 18% by hand
#   snapshot     after
#   ledger       which records did 501 change, and what can be reverted?
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
RP="$(cd "$HERE/../.." && pwd)"                 # release-pipeline/
APP="$RP/apps/salesforce-org"                   # the SFDX project
FIX="$HERE/fixtures"
WORK="$(mktemp -d)"
DATA="$WORK/ledger"
export PYTHONPATH="$RP/ledger"
t() { python3 -c "import json,sys; print(json.load(open('$FIX/timeline.json'))['times'][sys.argv[1]])" "$1"; }

# A scratch git repo holding a copy of force-app, so the real repo is never touched
# and the classifier sees a real git diff.
cp -r "$APP/force-app" "$WORK/force-app"
git -C "$WORK" init -q && git -C "$WORK" add force-app
git -C "$WORK" -c user.name=demo -c user.email=demo@example.com commit -qm "release 500"
CLASSES="$WORK/force-app/main/default/classes"
names() { python3 "$HERE/names.py" "$FIX/timeline.json"; }

step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

step "Release 500: deploy the good discount policy"
python3 -m release_ledger.record_deploy --data "$DATA" --release 500 --sha good --lane human_in_the_loop \
  --summary "Quote-to-cash app, discount cap 30% unless approved" --source "$WORK/force-app" --deployed-at "$(t release_500)"

step "Snapshot before the bad release"
cat "$FIX/snapshot_before.csv" >> "$DATA/snapshots.csv"

step "Release 501: the bad policy. First, what lane would the classifier give it?"
cp "$HERE"/bad/*.cls "$CLASSES/"
git -C "$WORK" diff > "$WORK/501.diff"
if (cd "$RP" && python3 -c "import classifier, yaml, pydantic" 2>/dev/null); then
  (cd "$RP" && python3 -m classifier "$WORK/501.diff") || true
else
  echo "  (classifier deps missing: pip install -e ./classifier to see its lane)"
fi
python3 -m release_ledger.record_deploy --data "$DATA" --release 501 --sha bad --lane ai_assisted \
  --summary "Tighten discounting: cap every quote at 10%" --source "$WORK/force-app" --deployed-at "$(t release_501)"

step "Reps work their quotes. Change events arrive (replayed from fixtures)"
python3 -m release_ledger.subscribe --data "$DATA" --replay "$FIX/events_501.jsonl" \
  --schema "$FIX/schema.json" | names

step "Release 502: the fix"
git -C "$WORK" checkout -q -- force-app
python3 -m release_ledger.record_deploy --data "$DATA" --release 502 --sha fix --lane human_in_the_loop \
  --summary "Restore discount policy" --source "$WORK/force-app" --deployed-at "$(t release_502)"

step "Raj puts Q2 back to 18% by hand"
python3 -m release_ledger.subscribe --data "$DATA" --replay "$FIX/events_after_fix.jsonl" \
  --schema "$FIX/schema.json" | names

step "Snapshot after"
cat "$FIX/snapshot_after.csv" >> "$DATA/snapshots.csv"

step "Ledger: what did release 501 change?"
python3 -m release_ledger --data "$DATA" report 501 | names
echo "Ledger files are in $DATA"
