"""Nightly snapshot (or on demand): current field values -> snapshots.csv.

    python -m release_ledger.snapshot --org gtm-release-lanes --data live_data

Change events only carry new values, and formula fields never fire them. A
snapshot gives the ledger its before-values and lets it catch silent changes.
"""

import argparse
import csv
import json
import subprocess

from .cdc import norm
from .record_deploy import init_data_dir, now_iso

DEFAULT_FIELDS = {
    "Quote": ["Name", "Status", "Discount__c", "Discount_Approved__c",
              "List_Amount__c", "Net_Total__c"],
}


def rows_from_records(records, obj, fields, taken_at):
    for rec in records:
        for f in fields:
            v = norm(rec.get(f))
            if v is not None:
                yield {"taken_at": taken_at, "object": obj, "record_id": rec["Id"],
                       "field": f, "value": v}


def query(org, obj, fields):
    soql = f"SELECT Id, {', '.join(fields)} FROM {obj}"
    out = subprocess.run(["sf", "data", "query", "--query", soql, "--target-org", org, "--json"],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)["result"]["records"]


def take(org, data_dir, spec=DEFAULT_FIELDS, taken_at=None):
    data_dir = init_data_dir(data_dir)
    taken_at = taken_at or now_iso()
    n = 0
    with open(data_dir / "snapshots.csv", "a", newline="") as f:
        w = csv.DictWriter(f, ["taken_at", "object", "record_id", "field", "value"])
        for obj, fields in spec.items():
            for row in rows_from_records(query(org, obj, fields), obj, fields, taken_at):
                w.writerow(row)
                n += 1
    print(f"snapshot {taken_at}: {n} values")
    return taken_at


def main(argv=None):
    p = argparse.ArgumentParser(prog="release_ledger.snapshot")
    p.add_argument("--org", default="gtm-release-lanes")
    p.add_argument("--data", required=True)
    a = p.parse_args(argv)
    take(a.org, a.data)


if __name__ == "__main__":
    main()
