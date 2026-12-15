#!/usr/bin/env bash
# Deploy force-app/ to the org, run its Apex tests, and record the release in the ledger.
#
#   scripts/deploy.sh <release_id> [lane] [summary]
#   scripts/deploy.sh 500 human_in_the_loop "Quote-to-cash demo app"
#
# The first deploy also: assigns the GTM_Release_Lanes_Demo permission set, seeds demo data.
set -euo pipefail
cd "$(dirname "$0")/.."                       # apps/salesforce-org/ (the SFDX project)
RP="$(cd ../.. && pwd)"                        # release-pipeline/
ORG="${ORG:-gtm-release-lanes}"
RELEASE="${1:?usage: deploy.sh <release_id> [lane] [summary]}"
LANE="${2:-human_in_the_loop}"
SUMMARY="${3:-}"
LEDGER_DATA="${LEDGER_DATA:-$RP/ledger/live_data}"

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
