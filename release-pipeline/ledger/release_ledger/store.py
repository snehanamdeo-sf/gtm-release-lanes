"""Load deploys, record-change events and daily snapshots into SQLite.

In production these come from three feeds:
  deploys         -> the pipeline itself (release id, commit, lane, components)
  record_changes  -> Salesforce Change Data Capture, flattened to one row per field
  snapshots       -> a nightly export of revenue objects (CDC only carries new
                     values, and formula fields never emit events)
Here they come from files in mock_data/ so nothing needs a Salesforce org.
"""

import csv
import json
import sqlite3
import sys
from pathlib import Path

DEFAULT_DATA = Path(__file__).resolve().parent.parent / "mock_data"

SCHEMA = """
CREATE TABLE deploys (
  release_id  TEXT PRIMARY KEY,
  sha         TEXT NOT NULL,
  deployed_at TEXT NOT NULL,
  lane        TEXT NOT NULL,
  summary     TEXT
);
CREATE TABLE deploy_components (release_id TEXT, path TEXT);
-- Fields a release's logic can write. Mocked here; a later phase derives it
-- by parsing flow and Apex metadata.
CREATE TABLE deploy_writes (release_id TEXT, object TEXT, field TEXT);
CREATE TABLE record_changes (
  event_id   TEXT PRIMARY KEY,
  object     TEXT, record_id TEXT, field TEXT,
  new_value  TEXT,
  changed_at TEXT,
  origin     TEXT,  -- user | automation | integration
  changed_by TEXT
);
CREATE TABLE snapshots (taken_at TEXT, object TEXT, record_id TEXT, field TEXT, value TEXT);
CREATE INDEX rc_key ON record_changes(object, record_id, field, changed_at);
CREATE INDEX snap_key ON snapshots(object, record_id, field, taken_at);
"""


def dedupe_events(events):
    """Drop re-delivered change events.

    The subscriber saves its replay id after writing rows, so a crash in between replays
    events on restart. event_id is deterministic, so a replay is an exact duplicate line.
    The same event_id with different content is not a replay: it means the file is wrong,
    so it fails loudly instead of picking one.
    """
    seen: dict[str, dict] = {}
    dropped = 0
    for e in events:
        prev = seen.get(e["event_id"])
        if prev is None:
            seen[e["event_id"]] = e
        elif prev == e:
            dropped += 1
        else:
            raise ValueError(f"event_id {e['event_id']} appears twice with different content")
    if dropped:
        print(f"ledger: skipped {dropped} re-delivered change event(s)", file=sys.stderr)
    return list(seen.values())


def load(data_dir=DEFAULT_DATA, db_path=":memory:"):
    data_dir = Path(data_dir)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    for d in json.loads((data_dir / "deploys.json").read_text()):
        conn.execute(
            "INSERT INTO deploys VALUES (?,?,?,?,?)",
            (d["release_id"], d["sha"], d["deployed_at"], d["lane"], d.get("summary")),
        )
        conn.executemany(
            "INSERT INTO deploy_components VALUES (?,?)",
            [(d["release_id"], p) for p in d["components"]],
        )
        conn.executemany(
            "INSERT INTO deploy_writes VALUES (?,?,?)",
            [(d["release_id"], *w.split(".", 1)) for w in d["writes"]],
        )

    with open(data_dir / "record_changes.jsonl") as f:
        events = dedupe_events(json.loads(line) for line in f if line.strip())
    conn.executemany(
        "INSERT INTO record_changes VALUES (:event_id,:object,:record_id,:field,"
        ":new_value,:changed_at,:origin,:changed_by)",
        events,
    )

    with open(data_dir / "snapshots.csv", newline="") as f:
        conn.executemany(
            "INSERT INTO snapshots VALUES (:taken_at,:object,:record_id,:field,:value)",
            list(csv.DictReader(f)),
        )
    conn.commit()
    return conn


def fingerprint_defs(data_dir=DEFAULT_DATA):
    return json.loads((Path(data_dir) / "fingerprints.json").read_text())
