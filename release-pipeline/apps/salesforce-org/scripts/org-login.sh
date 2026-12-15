#!/usr/bin/env bash
# Log in to your Developer Edition org once. A browser window opens.
#   scripts/org-login.sh            -> alias "gtm-release-lanes"
#   ORG=other scripts/org-login.sh  -> another alias (for a staging org later)
set -euo pipefail
ORG="${ORG:-gtm-release-lanes}"
command -v sf >/dev/null || { echo "Install the Salesforce CLI first: npm install -g @salesforce/cli"; exit 1; }

sf org login web --alias "$ORG" --set-default
sf org display --target-org "$ORG"
