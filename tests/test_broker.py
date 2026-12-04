import pytest

from salesify.broker import (
    DiffMismatch,
    IdempotencyConflict,
    InvalidState,
    RollbackConflict,
    SegregationOfDuties,
)
from salesify.policy import PolicyError

from .conftest import AGENT


def slip(broker, key="slip-1", date="2027-01-10"):
    return broker.propose_update(AGENT, "opportunity", "opp_003", {"close_date": date}, key, "customer delayed")


# ---------------------------------------------------------------- idempotency


def test_retry_with_same_key_applies_once(broker, opp):
    first = broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "Send MSA"}, "k1")
    second = broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "Send MSA"}, "k1")
    assert first["status"] == "applied" and not first["replayed"]
    assert second["change_id"] == first["change_id"] and second["replayed"]
    assert opp("opp_001")["version"] == 2  # one write, not two
    assert len(broker.ledger(record_id="opp_001")) == 1


def test_same_key_different_payload_is_refused(broker):
    broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "A"}, "k1")
    with pytest.raises(IdempotencyConflict):
        broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "B"}, "k1")


def test_keys_are_scoped_per_actor(broker):
    a = broker.propose_update("agent:a", "opportunity", "opp_001", {"next_step": "A"}, "k1")
    b = broker.propose_update("agent:b", "opportunity", "opp_002", {"next_step": "B"}, "k1")
    assert a["change_id"] != b["change_id"]


def test_missing_key_is_refused(broker):
    with pytest.raises(PolicyError, match="idempotency_key"):
        broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "A"}, "")


def test_noop_when_values_already_match(broker, opp):
    r = broker.propose_update(AGENT, "opportunity", "opp_001", {"stage": "Discovery"}, "k1")
    assert r["status"] == "noop" and r["diff"] == {}
    assert opp("opp_001")["version"] == 1


# ---------------------------------------------------------------- approval


def test_approval_applies_exact_diff(broker, opp):
    r = slip(broker)
    assert r["status"] == "pending_approval"
    assert opp("opp_003")["close_date"] == "2026-12-22"  # nothing written yet
    done = broker.approve(r["change_id"], "maya.r", r["diff_hash"])
    assert done["status"] == "applied" and done["decided_by"] == "maya.r"
    assert opp("opp_003")["close_date"] == "2027-01-10"


def test_proposer_cannot_approve_own_change(broker):
    r = slip(broker)
    with pytest.raises(SegregationOfDuties):
        broker.approve(r["change_id"], AGENT, r["diff_hash"])


def test_wrong_diff_hash_is_refused(broker):
    r = slip(broker)
    with pytest.raises(DiffMismatch):
        broker.approve(r["change_id"], "maya.r", "0000")


def test_approval_goes_stale_if_record_moved(broker, opp):
    r = slip(broker)
    # Someone else edits the deal while the approval sits in a queue.
    broker.propose_update("agent:other", "opportunity", "opp_003", {"next_step": "Call CFO"}, "o1")
    out = broker.approve(r["change_id"], "maya.r", r["diff_hash"])
    assert out["status"] == "stale"
    assert opp("opp_003")["close_date"] == "2026-12-22"


def test_cannot_decide_twice(broker):
    r = slip(broker)
    broker.reject(r["change_id"], "maya.r", "not yet")
    with pytest.raises(InvalidState):
        broker.approve(r["change_id"], "maya.r", r["diff_hash"])


def test_require_approval_raises_lane_never_lowers(broker):
    r = broker.propose_update(
        AGENT, "opportunity", "opp_001", {"next_step": "x"}, "k1", require_approval=True
    )
    assert r["lane"] == "approval"
    r2 = broker.propose_update(
        AGENT, "opportunity", "opp_001", {"stage": "Closed Won"}, "k2", require_approval=True
    )
    assert r2["lane"] == "blocked"


def test_blocked_change_writes_nothing(broker, opp):
    r = broker.propose_update(AGENT, "opportunity", "opp_001", {"stage": "Closed Won"}, "k1")
    assert r["status"] == "blocked"
    assert opp("opp_001")["stage"] == "Discovery"
    assert broker.ledger(record_id="opp_001") == []


# ---------------------------------------------------------------- ledger and rollback


def test_rollback_restores_before_values(broker, opp):
    r = broker.propose_update(AGENT, "opportunity", "opp_001", {"amount": 90_000, "next_step": "x"}, "k1")
    assert r["status"] == "applied"
    out = broker.rollback(r["change_id"], "maya.r")
    assert out["rolled_back_by"] == "maya.r"
    row = opp("opp_001")
    assert row["amount"] == 85_000 and row["next_step"] == "Pricing call Tuesday"
    kinds = [e["kind"] for e in broker.ledger(record_id="opp_001")]
    assert kinds == ["apply", "apply", "rollback", "rollback"]


def test_rollback_refuses_when_field_drifted(broker, opp):
    r = broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "x"}, "k1")
    broker.propose_update("agent:other", "opportunity", "opp_001", {"next_step": "y"}, "k2")
    with pytest.raises(RollbackConflict) as e:
        broker.rollback(r["change_id"], "maya.r")
    assert e.value.details["drifted"] == ["next_step"]
    assert opp("opp_001")["next_step"] == "y"


def test_rollback_ignores_unrelated_field_edits(broker, opp):
    r = broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "x"}, "k1")
    broker.propose_update("agent:other", "opportunity", "opp_001", {"close_date": "2026-12-20"}, "k2")
    broker.rollback(r["change_id"], "maya.r")
    row = opp("opp_001")
    assert row["next_step"] == "Pricing call Tuesday" and row["close_date"] == "2026-12-20"


def test_ledger_is_append_only(broker):
    broker.propose_update(AGENT, "opportunity", "opp_001", {"next_step": "x"}, "k1")
    import sqlite3

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        broker.conn.execute("DELETE FROM ledger")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        broker.conn.execute("UPDATE ledger SET after = 'forged'")


def test_ledger_answers_what_did_this_agent_touch(broker):
    broker.propose_update("agent:a", "opportunity", "opp_001", {"next_step": "x"}, "k1")
    broker.propose_update("agent:a", "opportunity", "opp_002", {"next_step": "y"}, "k2")
    broker.propose_update("agent:b", "opportunity", "opp_005", {"next_step": "z"}, "k3")
    touched = {e["record_id"] for e in broker.ledger(actor="agent:a")}
    assert touched == {"opp_001", "opp_002"}


# ---------------------------------------------------------------- dedupe on create


def test_create_blocked_on_same_domain(broker):
    r = broker.propose_account(AGENT, "Northwind", "https://www.NORTHWIND.com", "Retail", "c1")
    assert r["status"] == "blocked"
    assert "acc_001" in r["reasons"][0]["why"]


def test_create_held_on_same_name_different_domain(broker):
    r = broker.propose_account(AGENT, "Acme Robotics, Inc.", "acme-robots.eu", "Manufacturing", "c1")
    assert r["status"] == "pending_approval"


def test_create_then_rollback_removes_record(broker):
    r = broker.propose_account(AGENT, "Tyrell Corp", "tyrell.ai", "AI", "c1")
    assert r["status"] == "applied"
    rid = r["record_id"]
    assert broker.conn.execute("SELECT 1 FROM accounts WHERE id = ?", (rid,)).fetchone()
    broker.rollback(r["change_id"], "maya.r")
    assert broker.conn.execute("SELECT 1 FROM accounts WHERE id = ?", (rid,)).fetchone() is None


def test_create_retry_returns_same_record_id(broker):
    a = broker.propose_account(AGENT, "Tyrell Corp", "tyrell.ai", "AI", "c1")
    b = broker.propose_account(AGENT, "Tyrell Corp", "tyrell.ai", "AI", "c1")
    assert a["record_id"] == b["record_id"] and b["replayed"]
    assert broker.conn.execute("SELECT COUNT(*) FROM accounts WHERE domain='tyrell.ai'").fetchone()[0] == 1
