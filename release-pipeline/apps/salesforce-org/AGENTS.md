# Agent notes: apps/salesforce-org

The SFDX project the pipeline deploys. Read [README.md](README.md).

- **Test (no org):** `sf project convert source --source-dir force-app --output-dir /tmp/mdapi`
- **CI:** `.github/workflows/force-app.yml`. Ledger tests also read `force-app/` to compute write-sets.
- **Never run `scripts/deploy.sh` or `org-login.sh` yourself.** They change a real org; the owner runs them.
- Every Apex class needs a test class that passes `RunLocalTests`. Never delete or weaken a test to get a deploy through.
- Any change to Quote fields, `QuoteDiscountPolicy` or the trigger is `ai_assisted` (financial object). Check with `python -m classifier` from `release-pipeline/`.
- Keep `settings/` deployable on its own: `deploy.sh` ships it first.
