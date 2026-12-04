"""SQLite storage: a mock CRM plus the broker's own tables.

The CRM tables (accounts, opportunities) stand in for Salesforce. Each record
carries a `version` that goes up on every write, the same job Salesforce's
SystemModstamp does for optimistic concurrency.

The broker tables are the interesting part:
- change_requests: one row per proposed write, keyed by (actor, idempotency_key)
- ledger: append-only, one row per field changed, with before and after values
"""

from __future__ import annotations

import json
import sqlite3
from importlib import resources

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    domain     TEXT NOT NULL,
    industry   TEXT,
    owner      TEXT,
    arr        REAL DEFAULT 0,
    version    INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS opportunities (
    id                TEXT PRIMARY KEY,
    account_id        TEXT NOT NULL REFERENCES accounts(id),
    name              TEXT NOT NULL,
    stage             TEXT NOT NULL,
    amount            REAL NOT NULL,
    close_date        TEXT NOT NULL,
    owner             TEXT,
    next_step         TEXT,
    forecast_category TEXT,
    version           INTEGER NOT NULL DEFAULT 1,
    updated_at        TEXT
);

CREATE TABLE IF NOT EXISTS change_requests (
    id              TEXT PRIMARY KEY,
    actor           TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_hash    TEXT NOT NULL,
    op              TEXT NOT NULL,          -- update | create
    object          TEXT NOT NULL,
    record_id       TEXT NOT NULL,
    diff_json       TEXT NOT NULL,          -- {field: {"before": x, "after": y}}
    diff_hash       TEXT NOT NULL,          -- what an approver must echo back
    base_version    INTEGER,                -- record version the diff was computed on
    lane            TEXT NOT NULL,          -- auto | approval | blocked
    reasons_json    TEXT NOT NULL,
    reason          TEXT,                   -- the agent's stated why
    status          TEXT NOT NULL,          -- applied | pending_approval | blocked | rejected | stale | rolled_back | noop
    decided_by      TEXT,
    decision_note   TEXT,
    rolled_back_by  TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (actor, idempotency_key)
);

CREATE TABLE IF NOT EXISTS ledger (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    change_id  TEXT NOT NULL REFERENCES change_requests(id),
    kind       TEXT NOT NULL,               -- apply | rollback
    actor      TEXT NOT NULL,               -- who caused this row (agent or human)
    object     TEXT NOT NULL,
    record_id  TEXT NOT NULL,
    field      TEXT NOT NULL,
    before     TEXT,                        -- JSON encoded
    after      TEXT,                        -- JSON encoded
    at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ledger_record ON ledger(object, record_id);
CREATE INDEX IF NOT EXISTS ledger_actor ON ledger(actor);

-- The ledger is append-only. Nobody updates or deletes evidence.
CREATE TRIGGER IF NOT EXISTS ledger_no_update BEFORE UPDATE ON ledger
BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON ledger
BEGIN SELECT RAISE(ABORT, 'ledger is append-only'); END;
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    # isolation_level=None: we open transactions ourselves with BEGIN IMMEDIATE.
    # check_same_thread=False: FastAPI runs sync handlers in a thread pool; the
    # broker serialises access with its own lock.
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection, seed: bool = True) -> None:
    conn.executescript(SCHEMA)
    if seed and conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0:
        load_seed(conn)


def load_seed(conn: sqlite3.Connection) -> None:
    data = json.loads(resources.files("salesify").joinpath("seed_data.json").read_text())
    conn.execute("BEGIN")
    for a in data["accounts"]:
        conn.execute(
            "INSERT INTO accounts (id, name, domain, industry, owner, arr) VALUES (?,?,?,?,?,?)",
            (a["id"], a["name"], a["domain"], a["industry"], a["owner"], a["arr"]),
        )
    for o in data["opportunities"]:
        conn.execute(
            "INSERT INTO opportunities (id, account_id, name, stage, amount, close_date, owner,"
            " next_step, forecast_category) VALUES (?,?,?,?,?,?,?,?,?)",
            (o["id"], o["account_id"], o["name"], o["stage"], o["amount"], o["close_date"],
             o["owner"], o["next_step"], o["forecast_category"]),
        )
    conn.execute("COMMIT")
