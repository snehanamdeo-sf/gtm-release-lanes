"""Read-only CRM queries. Reads never go through the broker: they change nothing."""

from __future__ import annotations

import sqlite3
from typing import Any

from .policy import CLOSED_STAGES, STAGES, quarter


def search_accounts(conn: sqlite3.Connection, query: str, limit: int = 10) -> list[dict[str, Any]]:
    like = f"%{query.strip().lower()}%"
    rows = conn.execute(
        "SELECT id, name, domain, industry, owner FROM accounts"
        " WHERE lower(name) LIKE ? OR lower(domain) LIKE ? ORDER BY name LIMIT ?",
        (like, like, limit),
    )
    return [dict(r) for r in rows]


def get_account(conn: sqlite3.Connection, account_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not row:
        return None
    opps = conn.execute(
        "SELECT id, name, stage, amount, close_date, forecast_category FROM opportunities"
        " WHERE account_id = ? ORDER BY close_date",
        (account_id,),
    )
    return {**dict(row), "opportunities": [dict(o) for o in opps]}


def get_opportunity(conn: sqlite3.Connection, opportunity_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT o.*, a.name AS account_name FROM opportunities o JOIN accounts a ON a.id = o.account_id"
        " WHERE o.id = ?",
        (opportunity_id,),
    ).fetchone()
    return dict(row) if row else None


def pipeline_summary(conn: sqlite3.Connection, owner: str | None = None) -> dict[str, Any]:
    """Open pipeline by stage and by close quarter."""
    q = "SELECT stage, amount, close_date FROM opportunities"
    args: tuple = ()
    if owner:
        q, args = q + " WHERE owner = ?", (owner,)
    by_stage = {s: {"count": 0, "amount": 0.0} for s in STAGES}
    by_quarter: dict[str, float] = {}
    for r in conn.execute(q, args):
        by_stage[r["stage"]]["count"] += 1
        by_stage[r["stage"]]["amount"] += r["amount"]
        if r["stage"] not in CLOSED_STAGES:
            qtr = quarter(r["close_date"])
            by_quarter[qtr] = by_quarter.get(qtr, 0.0) + r["amount"]
    open_total = sum(v["amount"] for s, v in by_stage.items() if s not in CLOSED_STAGES)
    return {
        "owner": owner,
        "open_pipeline": open_total,
        "by_stage": by_stage,
        "open_by_close_quarter": dict(sorted(by_quarter.items())),
    }
