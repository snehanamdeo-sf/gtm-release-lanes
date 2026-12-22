#!/usr/bin/env bash
# The bad-release demo against your Developer Edition org. About 5 minutes.
#
# Before the first run:
#   apps/salesforce-org/scripts/org-login.sh           log in once (browser)
#   apps/salesforce-org/scripts/deploy.sh 500 ai_assisted "Quote-to-cash demo app"
#   pip install -e 'ledger[live]'                      gRPC + Avro for change events
#
# What it does:
#   snapshot -> subscriber on -> deploy BAD policy -> reps edit 4 quotes
#   -> deploy fix -> rep re-edits Q2 -> snapshot -> ledger report for the bad release
#
# It edits demo quotes in your org and leaves the good policy deployed at the end.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
RP="$(cd "$HERE/../.." && pwd)"                 # release-pipeline/
cd "$RP/apps/salesforce-org"                    # the SFDX project
ORG="${ORG:-gtm-release-lanes}"
export ORG
DATA="${LEDGER_DATA:-$RP/ledger/live_data}"
export LEDGER_DATA="$DATA" PYTHONPATH="$RP/ledger"
CLASSES=force-app/main/default/classes
step() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

[[ -s "$DATA/deploys.json" ]] && grep -q release_id "$DATA/deploys.json" \
  || { echo "No release recorded yet. Run apps/salesforce-org/scripts/deploy.sh 500 first."; exit 1; }
git diff --quiet -- "$CLASSES" || { echo "$CLASSES has local edits; commit or stash them first."; exit 1; }
LAST=$(python3 -c "import json; print(max(int(d['release_id']) for d in json.load(open('$DATA/deploys.json'))))")
BAD=$((LAST + 1)); FIX=$((LAST + 2))

SUB_PID=""
cleanup() {
  git checkout -q -- "$CLASSES"                       # the bad files never stay in the repo
  [[ -n "$SUB_PID" ]] && kill "$SUB_PID" 2>/dev/null || true
}
trap cleanup EXIT

step "Snapshot before (the ledger's before-values)"
python3 -m release_ledger.snapshot --org "$ORG" --data "$DATA"

step "Start the change-event subscriber"
python3 -m release_ledger.subscribe --org "$ORG" --data "$DATA" --max-seconds 1200 \
  > "$DATA/subscriber.log" 2>&1 &
SUB_PID=$!
sleep 15
cat "$DATA/subscriber.log"

step "Release $BAD: the bad policy (cap every quote at 10%, approval ignored)"
cp "$HERE"/bad/*.cls "$CLASSES/"
git diff -- "$CLASSES" > "/tmp/release-$BAD.diff"
(cd "$RP" && python3 -m classifier "/tmp/release-$BAD.diff" 2>/dev/null) || echo "  (pip install -e ./classifier to see the classifier's lane)"
scripts/deploy.sh "$BAD" ai_assisted "Tighten discounting: cap every quote at 10%"
git checkout -q -- "$CLASSES"

step "Reps move quotes to review; the bad trigger rides along"
for q in Q1 Q3 Q4 Q2; do
  sf data update record --sobject Quote --where "Name='$q'" --values "Status='In Review'" --target-org "$ORG" >/dev/null
  echo "  $q -> In Review"
done

step "Release $FIX: the fix (good policy back)"
# No lane given: deploy.sh takes the classifier's. A revert of a financial class is ai_assisted today;
# the classifier does not yet recognise "back to a released state" as a faster lane.
scripts/deploy.sh "$FIX" "" "Restore discount policy"

step "A rep puts Q2 back to 18% by hand"
sf data update record --sobject Quote --where "Name='Q2'" --values "Discount__c=18" --target-org "$ORG" >/dev/null

step "Wait for change events to land"
for _ in $(seq 1 24); do
  n=$(grep -c "Discount__c" "$DATA/subscriber.log" || true)
  [[ "$n" -ge 4 ]] && break
  sleep 5
done
cat "$DATA/subscriber.log"

step "Snapshot after"
python3 -m release_ledger.snapshot --org "$ORG" --data "$DATA"

step "Ledger: what did release $BAD change?"
python3 -m release_ledger --data "$DATA" report "$BAD" | python3 "$HERE/names.py" "$DATA/snapshots.csv"
