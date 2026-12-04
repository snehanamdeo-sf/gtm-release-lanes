"""Write policy: which lane a proposed CRM change goes to, and why.

Three lanes, borrowed from the release-pipeline design:

    auto      the broker applies it now and writes the ledger
    approval  a human must approve the exact diff before it applies
    blocked   agents may not make this change at all

The rules are deterministic on purpose. A model may *raise* a change's lane
(the agent can pass require_approval=True) but nothing can lower it. The lane
of a change is the strictest lane of any field in it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any


class Lane(IntEnum):
    AUTO = 0
    APPROVAL = 1
    BLOCKED = 2

    @property
    def label(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, value: str) -> "Lane":
        return cls[value.upper()]


STAGES = ["Qualification", "Discovery", "Proposal", "Negotiation", "Closed Won", "Closed Lost"]
OPEN_STAGES = STAGES[:4]
CLOSED_STAGES = {"Closed Won", "Closed Lost"}
FORECAST_CATEGORIES = {"Pipeline", "Best Case", "Commit", "Closed", "Omitted"}

# Amount changes at or under both limits go through on their own.
AMOUNT_AUTO_PCT = 0.10
AMOUNT_AUTO_ABS = 25_000


class PolicyError(ValueError):
    """The request itself is malformed: unknown object, unknown field, bad value."""


# Writable fields per object, with a validator that returns the normalised value.
def _text(v: Any) -> str:
    if not isinstance(v, str):
        raise PolicyError("must be a string")
    return v.strip()


def _amount(v: Any) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise PolicyError("must be a number")
    if v < 0:
        raise PolicyError("must be >= 0")
    return float(v)


def _date(v: Any) -> str:
    try:
        return dt.date.fromisoformat(str(v)).isoformat()
    except ValueError as e:
        raise PolicyError("must be an ISO date, YYYY-MM-DD") from e


def _stage(v: Any) -> str:
    if v not in STAGES:
        raise PolicyError(f"must be one of {STAGES}")
    return v


def _forecast(v: Any) -> str:
    if v not in FORECAST_CATEGORIES:
        raise PolicyError(f"must be one of {sorted(FORECAST_CATEGORIES)}")
    return v


WRITABLE: dict[str, dict[str, Any]] = {
    "opportunity": {
        "next_step": _text,
        "close_date": _date,
        "amount": _amount,
        "stage": _stage,
        "forecast_category": _forecast,
        "owner": _text,
    },
    "account": {
        "industry": _text,
        "name": _text,
        "domain": _text,
        "owner": _text,
        "arr": _amount,
    },
}

TABLE = {"opportunity": "opportunities", "account": "accounts"}


def validate_changes(obj: str, changes: dict[str, Any]) -> dict[str, Any]:
    if obj not in WRITABLE:
        raise PolicyError(f"unknown object {obj!r}; expected one of {sorted(WRITABLE)}")
    if not changes:
        raise PolicyError("changes is empty")
    out = {}
    for name, value in changes.items():
        if name not in WRITABLE[obj]:
            raise PolicyError(f"field {obj}.{name} is not writable; writable: {sorted(WRITABLE[obj])}")
        try:
            out[name] = WRITABLE[obj][name](value)
        except PolicyError as e:
            raise PolicyError(f"{obj}.{name} {e}") from None
    return out


@dataclass
class Decision:
    lane: Lane = Lane.AUTO
    reasons: list[dict[str, str]] = field(default_factory=list)

    def add(self, lane: Lane, field_name: str, why: str) -> None:
        self.reasons.append({"field": field_name, "lane": lane.label, "why": why})
        self.lane = max(self.lane, lane)


def quarter(date_iso: str) -> str:
    d = dt.date.fromisoformat(date_iso)
    return f"{d.year}-Q{(d.month - 1) // 3 + 1}"


def classify_update(
    obj: str, record: dict[str, Any], diff: dict[str, dict[str, Any]], today: dt.date | None = None
) -> Decision:
    """diff is {field: {"before": old, "after": new}} with only real changes in it."""
    d = Decision()
    if obj == "opportunity":
        _classify_opportunity(record, diff, d, today or dt.date.today())
    elif obj == "account":
        _classify_account(diff, d)
    return d


def _classify_opportunity(
    record: dict[str, Any], diff: dict[str, dict[str, Any]], d: Decision, today: dt.date
) -> None:
    if record["stage"] in CLOSED_STAGES:
        for f in diff:
            d.add(Lane.BLOCKED, f, f"deal is {record['stage']}; closed deals are finance-locked")
        return

    for f, ch in diff.items():
        before, after = ch["before"], ch["after"]
        if f == "next_step":
            d.add(Lane.AUTO, f, "free-text hygiene field")
        elif f == "close_date":
            if dt.date.fromisoformat(after) < today:
                d.add(Lane.APPROVAL, f, f"close date {after} is in the past on an open deal")
            elif quarter(before) != quarter(after):
                d.add(Lane.APPROVAL, f, f"moves the deal from {quarter(before)} to {quarter(after)}: forecast impact")
            else:
                d.add(Lane.AUTO, f, f"stays inside {quarter(before)}")
        elif f == "amount":
            delta = abs(after - before)
            pct = delta / before if before else float("inf")
            if delta <= AMOUNT_AUTO_ABS and pct <= AMOUNT_AUTO_PCT:
                d.add(Lane.AUTO, f, f"small change ({pct:.0%}, ${delta:,.0f})")
            else:
                d.add(Lane.APPROVAL, f, f"amount moves {pct:.0%} (${delta:,.0f}); over the 10% / $25k auto limit")
        elif f == "stage":
            if after in CLOSED_STAGES:
                d.add(Lane.BLOCKED, f, f"setting {after} is a human-only action")
            else:
                step = OPEN_STAGES.index(after) - OPEN_STAGES.index(before)
                if step == 1:
                    d.add(Lane.AUTO, f, "advances one stage")
                elif step > 1:
                    d.add(Lane.APPROVAL, f, f"skips {step - 1} stage(s)")
                else:
                    d.add(Lane.APPROVAL, f, "moves the deal backwards")
        elif f == "forecast_category":
            d.add(Lane.APPROVAL, f, "forecast category feeds the board number")
        elif f == "owner":
            d.add(Lane.APPROVAL, f, "ownership changes move commission")


def _classify_account(diff: dict[str, dict[str, Any]], d: Decision) -> None:
    for f in diff:
        if f == "industry":
            d.add(Lane.AUTO, f, "enrichment field")
        elif f in ("name", "domain"):
            d.add(Lane.APPROVAL, f, "identity field; dedupe and integrations key off it")
        elif f == "owner":
            d.add(Lane.APPROVAL, f, "territory change")
        elif f == "arr":
            d.add(Lane.BLOCKED, f, "ARR is owned by finance systems, not the CRM")


def normalize_domain(domain: str) -> str:
    d = domain.strip().lower()
    for prefix in ("https://", "http://"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    if d.startswith("www."):
        d = d[4:]
    return d.split("/")[0]


_SUFFIXES = (" incorporated", " inc", " llc", " ltd", " corp", " corporation", " co", " gmbh")


def normalize_name(name: str) -> str:
    n = "".join(ch for ch in name.lower() if ch.isalnum() or ch == " ")
    n = " ".join(n.split())
    changed = True
    while changed:
        changed = False
        for s in _SUFFIXES:
            if n.endswith(s):
                n = n[: -len(s)].strip()
                changed = True
    return n
