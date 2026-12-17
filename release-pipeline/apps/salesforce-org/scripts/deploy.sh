#!/usr/bin/env bash
# Deploy force-app/ to the org, run its Apex tests, and record the release in the ledger.
#
#   scripts/deploy.sh <release_id> [lane] [summary]
#   scripts/deploy.sh 500 ai_assisted "Quote-to-cash demo app"   # or "" to take the classifier's lane
#
# Before anything touches the org, the classifier from TRUSTED_REF (default origin/main, never the
# working tree) classifies what this deploy changes: force-app/ now versus the last deployed commit
# in the ledger. A lane looser than the classifier's is refused. With no lane given, the
# classifier's lane is used. This guards against mistakes; it is not a security boundary, since
# whoever runs this script can edit it. Needs python3 3.11+ with the classifier's deps
# (pip install -e ./classifier from release-pipeline/).
#
# The first deploy also: assigns the GTM_Release_Lanes_Demo permission set, seeds demo data.
set -euo pipefail
cd "$(dirname "$0")/.."                       # apps/salesforce-org/ (the SFDX project)
RP="$(cd ../.. && pwd)"                        # release-pipeline/
ORG="${ORG:-gtm-release-lanes}"
RELEASE="${1:?usage: deploy.sh <release_id> [lane] [summary]}"
CLAIMED="${2:-}"
SUMMARY="${3:-}"
LEDGER_DATA="${LEDGER_DATA:-$RP/ledger/live_data}"
TRUSTED_REF="${TRUSTED_REF:-origin/main}"

# 0. Lane check (fail closed: any error stops the deploy).
EMPTY_TREE="$(git hash-object -t tree /dev/null)"
if [[ -n "$(git ls-files --others --exclude-standard -- force-app)" ]]; then
  echo "refusing: untracked files in force-app/ would deploy unclassified. git add or remove them." >&2
  exit 1
fi
[[ "$TRUSTED_REF" == origin/* ]] && { git fetch -q origin "${TRUSTED_REF#origin/}" \
  || echo "warning: could not fetch $TRUSTED_REF; using the local copy" >&2; }
# Compare against the last deployed commit. If it is unknown or was deployed dirty, judge all of
# force-app/ as new: stricter, never looser.
LAST_SHA="$(python3 -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except FileNotFoundError: d=[]
print(d[-1]["sha"] if d else "")' "$LEDGER_DATA/deploys.json")"
BASE="$EMPTY_TREE"
if [[ -n "$LAST_SHA" && "$LAST_SHA" != *+dirty ]] && git rev-parse --verify --quiet "$LAST_SHA^{commit}" >/dev/null; then
  BASE="$LAST_SHA"
fi
LANE_JSON="$("$RP/classifier/lane-at-ref.sh" --trusted "$TRUSTED_REF" --from "$BASE" \
  ${CLAIMED:+--claimed "$CLAIMED"} -- release-pipeline/apps/salesforce-org/force-app)" || {
  echo "refusing: lane check failed (see above). Classifier at $TRUSTED_REF, changes since ${BASE:0:12}." >&2
  exit 1
}
LANE="$(printf '%s' "$LANE_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["lane"])')"
LANE="${CLAIMED:-$LANE}"
echo "Lane: $LANE (classifier at $TRUSTED_REF, changes since ${BASE:0:12})"

# 1. Quotes must be on before Quote fields can deploy, so settings go first.
sf project deploy start --target-org "$ORG" --source-dir force-app/main/default/settings --wait 10

# 2. Everything else. Production orgs (Developer Edition counts) need Apex tests to pass.
sf project deploy start --target-org "$ORG" --source-dir force-app \
   --test-level RunLocalTests --wait 30

# 3. Record the release: what shipped, and which fields its code can write.
SHA="$(git rev-parse --short HEAD)$(git diff --quiet HEAD -- force-app || echo '+dirty')"
PYTHONPATH="$RP/ledger" python3 -m release_ledger.record_deploy --data "$LEDGER_DATA" \
  --release "$RELEASE" --sha "$SHA" --lane "$LANE" --summary "$SUMMARY" --source force-app

if [[ ! -f "$LEDGER_DATA/.seeded" ]]; then
  sf org assign permset --name GTM_Release_Lanes_Demo --target-org "$ORG" || true   # fails harmlessly if already assigned
  sf apex run --file scripts/apex/seed.apex --target-org "$ORG"
  touch "$LEDGER_DATA/.seeded"
fi
echo "Release $RELEASE deployed and recorded in $LEDGER_DATA/deploys.json"
