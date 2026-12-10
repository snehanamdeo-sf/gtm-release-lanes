"""Build the offline fixture: what the live demo would record, with fixed times and ids.

    python demos/bad-release/fixtures/build.py      (writes the files next to this script)

The schema is a trimmed QuoteChangeEvent: the real one from GetSchema lists
every Quote field, in the same shape. Events are what fastavro hands the
subscriber after decoding, bitmaps included, so replay runs the same code path.
"""

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "ledger"))
from release_ledger.cdc import encode_bitmap, schema_fields  # noqa: E402

OPT = lambda t: ["null", t]  # noqa: E731
SCHEMA = {
    "type": "record", "name": "QuoteChangeEvent", "namespace": "com.sforce.eventbus",
    "fields": [
        {"name": "ChangeEventHeader", "type": {
            "type": "record", "name": "ChangeEventHeader", "fields": [
                {"name": "entityName", "type": "string"},
                {"name": "recordIds", "type": {"type": "array", "items": "string"}},
                {"name": "changeType", "type": "string"},
                {"name": "changeOrigin", "type": "string"},
                {"name": "transactionKey", "type": "string"},
                {"name": "sequenceNumber", "type": "int"},
                {"name": "commitTimestamp", "type": "long"},
                {"name": "commitNumber", "type": "long"},
                {"name": "commitUser", "type": "string"},
                {"name": "nulledFields", "type": {"type": "array", "items": "string"}},
                {"name": "diffFields", "type": {"type": "array", "items": "string"}},
                {"name": "changedFields", "type": {"type": "array", "items": "string"}},
            ]}},
        {"name": "Name", "type": OPT("string"), "default": None},
        {"name": "OpportunityId", "type": OPT("string"), "default": None},
        {"name": "Status", "type": OPT("string"), "default": None},
        {"name": "LastModifiedDate", "type": OPT("long"), "default": None},
        {"name": "LastModifiedById", "type": OPT("string"), "default": None},
        {"name": "Discount__c", "type": OPT("double"), "default": None},
        {"name": "Discount_Approved__c", "type": OPT("boolean"), "default": None},
        {"name": "List_Amount__c", "type": OPT("double"), "default": None},
    ],
}
FIELDS = schema_fields(SCHEMA)

Q = {n: f"0Q0Dn0000000{n}DemAAA"[:18] for n in ("Q1", "Q2", "Q3", "Q4")}
REP = {"ana": "005Dn000000RepAnaA", "raj": "005Dn000000RepRajA"}
LIST = {"Q1": 10000, "Q2": 12000, "Q3": 8000, "Q4": 20000}

# Timeline (UTC). Releases are recorded by run_offline.sh at these times.
T = {
    "snap_before": "2026-12-07T10:00:00Z",
    "release_500": "2026-12-07T09:00:00Z",   # the good policy, cap 30% unless approved
    "release_501": "2026-12-07T10:05:00Z",   # the bad one, cap 10% for everyone
    "release_502": "2026-12-07T11:00:00Z",   # the fix, good policy back
    "snap_after": "2026-12-07T12:00:00Z",
}

BEFORE = {"Q1": (15, False), "Q2": (20, False), "Q3": (5, False), "Q4": (25, True)}
AFTER = {"Q1": 10, "Q2": 18, "Q3": 5, "Q4": 10}


def ms(iso_minute_second):
    from datetime import datetime, timezone
    return int(datetime.strptime(iso_minute_second, "%Y-%m-%dT%H:%M:%SZ")
               .replace(tzinfo=timezone.utc).timestamp() * 1000)


def event(seq, when, quote, rep, changes):
    """One UPDATE a rep made through the UI. changes: {field: new value}."""
    names = list(changes) + ["LastModifiedDate"]
    body = {name: None for name, _ in FIELDS[1:]}
    body.update(changes, LastModifiedDate=ms(when))
    body["ChangeEventHeader"] = {
        "entityName": "Quote", "recordIds": [Q[quote]], "changeType": "UPDATE",
        "changeOrigin": "",   # a UI save sets no client id; an integration's would
        "transactionKey": f"tx-{seq:04d}", "sequenceNumber": 1,
        "commitTimestamp": ms(when), "commitNumber": 1000 + seq, "commitUser": REP[rep],
        "nulledFields": [], "diffFields": [], "changedFields": encode_bitmap(names, FIELDS),
    }
    return body


EVENTS_501 = [
    # Reps move quotes to review. The bad trigger rides along on every save.
    event(1, "2026-12-07T10:20:00Z", "Q1", "ana", {"Status": "In Review", "Discount__c": 10.0}),
    event(2, "2026-12-07T10:25:00Z", "Q3", "ana", {"Status": "In Review"}),  # 5% is under any cap
    event(3, "2026-12-07T10:40:00Z", "Q4", "raj", {"Status": "In Review", "Discount__c": 10.0}),
    event(4, "2026-12-07T10:50:00Z", "Q2", "raj", {"Status": "In Review", "Discount__c": 10.0}),
]
EVENTS_AFTER_FIX = [    # After the fix, Raj puts Q2 back to a discount he chose himself.
    event(5, "2026-12-07T11:30:00Z", "Q2", "raj", {"Discount__c": 18.0}),
]

def snapshot_rows(taken_at, discounts, status):
    for q, (disc, approved) in discounts.items():
        values = {"Name": q, "Status": status[q], "Discount__c": disc,
                  "Discount_Approved__c": "true" if approved else "false",
                  "List_Amount__c": LIST[q], "Net_Total__c": round(LIST[q] * (1 - disc / 100))}
        for f, v in values.items():
            yield {"taken_at": taken_at, "object": "Quote", "record_id": Q[q], "field": f,
                   "value": str(v)}


def write_csv(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, ["taken_at", "object", "record_id", "field", "value"])
        w.writerows(rows)   # no header: run_offline.sh appends these to snapshots.csv


if __name__ == "__main__":
    (HERE / "schema.json").write_text(json.dumps(SCHEMA, indent=2) + "\n")
    for name, events in (("events_501.jsonl", EVENTS_501),
                         ("events_after_fix.jsonl", EVENTS_AFTER_FIX)):
        with open(HERE / name, "w") as f:
            for e in events:
                f.write(json.dumps(e) + "\n")
    write_csv(HERE / "snapshot_before.csv",
              snapshot_rows(T["snap_before"], BEFORE, {q: "Draft" for q in Q}))
    after = {q: (AFTER[q], BEFORE[q][1]) for q in Q}
    write_csv(HERE / "snapshot_after.csv",
              snapshot_rows(T["snap_after"], after, {q: "In Review" for q in Q}))
    (HERE / "timeline.json").write_text(json.dumps(
        {"times": T, "quotes": {v: k for k, v in Q.items()},
         "users": {v: k for k, v in REP.items()}}, indent=2) + "\n")
    print("wrote schema.json, events_*.jsonl, snapshot_before.csv, snapshot_after.csv, timeline.json")
