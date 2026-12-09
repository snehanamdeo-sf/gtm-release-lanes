"""Swap Salesforce ids for readable names in ledger output: stdin -> stdout.

    ... | python3 names.py fixtures/timeline.json     (offline)
    ... | python3 names.py live_data/snapshots.csv    (live)

Inside a table the name is padded to the id's width so columns stay aligned.
"""
import json
import re
import sys

src = sys.argv[1]
if src.endswith(".csv"):   # a live snapshots.csv: use each record's Name
    import csv
    names = {r["record_id"]: r["value"] for r in csv.DictReader(open(src)) if r["field"] == "Name"}
else:                      # the offline fixture's timeline.json
    legend = json.load(open(src))
    names = {**legend.get("quotes", {}), **legend.get("users", {})}
pattern = re.compile("|".join(map(re.escape, names))) if names else None


def swap(m):
    after = m.string[m.end():m.end() + 2]
    return names[m.group()].ljust(len(m.group())) if after == "  " else names[m.group()]


for line in sys.stdin:
    sys.stdout.write(pattern.sub(swap, line) if pattern else line)
