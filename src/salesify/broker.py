"""The write broker: the only path from an agent to a CRM write.

    propose -> classify -> (auto: apply now | approval: wait | blocked: stop)
    approve(diff_hash) -> re-check record version -> apply
    rollback(change_id) -> check nothing drifted -> write before-values back

Guarantees, each covered by a test and an eval scenario:
1. Idempotent: the same (actor, idempotency_key) and payload returns the same
   change. The same key with a different payload is refused.
2. Approval binds to the exact diff: the approver echoes diff_hash, and if the
   record changed after the diff was computed, the change goes stale instead of
   applying on top of data nobody reviewed.
3. Segregation of duties: whoever proposed a change cannot approve it.
4. Every applied field lands in an append-only ledger with before and after.
5. Rollback restores before-values only if nobody has changed those fields
   since. Otherwise it refuses and names the fields, rather than clobbering.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

from .policy import (
    TABLE,
    Decision,
    Lane,
    PolicyError,
    classify_update,
    normalize_domain,
    normalize_name,
    validate_changes,
)


class BrokerError(Exception):
    code = "broker_error"

    def __init__(self, message: str, **details: Any):
        super().__init__(message)
        self.details = details


class NotFound(BrokerError):
    code = "not_found"


class IdempotencyConflict(BrokerError):
    code = "idempotency_conflict"


class InvalidState(BrokerError):
    code = "invalid_state"


class SegregationOfDuties(BrokerError):
    code = "segregation_of_duties"


class DiffMismatch(BrokerError):
    code = "diff_mismatch"


class RollbackConflict(BrokerError):
    code = "rollback_conflict"


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _hash(obj: Any) -> str:
    return hashlib.sha256(_canon(obj).encode()).hexdigest()[:16]


class Broker:
    def __init__(self, conn: sqlite3.Connection, clock=_now):
        self.conn = conn
        self.clock = clock
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ plumbing

    def _today(self) -> dt.date:
        return dt.datetime.fromisoformat(self.clock()).date()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            else:
                self.conn.execute("COMMIT")

    def _record(self, obj: str, record_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(f"SELECT * FROM {TABLE[obj]} WHERE id = ?", (record_id,)).fetchone()
        return dict(row) if row else None

    def _change_row(self, change_id: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM change_requests WHERE id = ?", (change_id,)).fetchone()
        if not row:
            raise NotFound(f"no change {change_id}")
        return dict(row)

    @staticmethod
    def _present(row: dict[str, Any], replayed: bool = False) -> dict[str, Any]:
        return {
            "change_id": row["id"],
            "status": row["status"],
            "lane": row["lane"],
            "op": row["op"],
            "object": row["object"],
            "record_id": row["record_id"],
            "diff": json.loads(row["diff_json"]),
            "diff_hash": row["diff_hash"],
            "reasons": json.loads(row["reasons_json"]),
            "actor": row["actor"],
            "reason": row["reason"],
            "decided_by": row["decided_by"],
            "decision_note": row["decision_note"],
            "rolled_back_by": row["rolled_back_by"],
            "replayed": replayed,
        }

    def _check_idempotency(self, actor: str, key: str, payload_hash: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM change_requests WHERE actor = ? AND idempotency_key = ?", (actor, key)
        ).fetchone()
        if row is None:
            return None
        if row["payload_hash"] != payload_hash:
            raise IdempotencyConflict(
                f"idempotency key {key!r} was already used for a different change ({row['id']})",
                change_id=row["id"],
            )
        return self._present(dict(row), replayed=True)

    def _insert_change(self, **f: Any) -> dict[str, Any]:
        now = self.clock()
        row = {
            "id": f"chg_{uuid.uuid4().hex[:10]}",
            "created_at": now,
            "updated_at": now,
            "decided_by": None,
            "decision_note": None,
            "rolled_back_by": None,
            **f,
        }
        cols = ", ".join(row)
        self.conn.execute(
            f"INSERT INTO change_requests ({cols}) VALUES ({', '.join('?' * len(row))})", tuple(row.values())
        )
        return row

    def _set_status(self, change_id: str, status: str, decided_by: str | None = None, note: str | None = None):
        self.conn.execute(
            "UPDATE change_requests SET status = ?, decided_by = COALESCE(?, decided_by),"
            " decision_note = COALESCE(?, decision_note), updated_at = ? WHERE id = ?",
            (status, decided_by, note, self.clock(), change_id),
        )

    def _ledger(self, change_id: str, kind: str, actor: str, obj: str, record_id: str, diff: dict) -> None:
        at = self.clock()
        for f, ch in diff.items():
            self.conn.execute(
                "INSERT INTO ledger (change_id, kind, actor, object, record_id, field, before, after, at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (change_id, kind, actor, obj, record_id, f, json.dumps(ch["before"]), json.dumps(ch["after"]), at),
            )

    def _apply(self, row: dict[str, Any]) -> None:
        obj, rid, diff = row["object"], row["record_id"], json.loads(row["diff_json"])
        table = TABLE[obj]
        if row["op"] == "create":
            values = {f: ch["after"] for f, ch in diff.items()}
            values.update(id=rid, updated_at=self.clock())
            cols = ", ".join(values)
            self.conn.execute(
                f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(values))})", tuple(values.values())
            )
        else:
            sets = ", ".join(f"{f} = ?" for f in diff)
            self.conn.execute(
                f"UPDATE {table} SET {sets}, version = version + 1, updated_at = ? WHERE id = ?",
                (*[ch["after"] for ch in diff.values()], self.clock(), rid),
            )
        # The ledger credits the agent that proposed the change; decided_by on the
        # change row records the human who let it through.
        self._ledger(row["id"], "apply", row["actor"], obj, rid, diff)

    # ------------------------------------------------------------------ writes

    def propose_update(
        self,
        actor: str,
        obj: str,
        record_id: str,
        changes: dict[str, Any],
        idempotency_key: str,
        reason: str = "",
        require_approval: bool = False,
    ) -> dict[str, Any]:
        if not idempotency_key:
            raise PolicyError("idempotency_key is required for every write")
        clean = validate_changes(obj, changes)
        payload_hash = _hash(
            {"op": "update", "object": obj, "record_id": record_id, "changes": clean, "ra": require_approval}
        )
        with self._tx():
            replay = self._check_idempotency(actor, idempotency_key, payload_hash)
            if replay:
                return replay
            record = self._record(obj, record_id)
            if record is None:
                raise NotFound(f"no {obj} {record_id}")
            diff = {f: {"before": record[f], "after": v} for f, v in clean.items() if record[f] != v}

            if not diff:
                decision, status = Decision(), "noop"
                decision.reasons.append({"field": "*", "lane": "auto", "why": "record already has these values"})
            else:
                decision = classify_update(obj, record, diff, today=self._today())
                if require_approval and decision.lane == Lane.AUTO:
                    decision.add(Lane.APPROVAL, "*", "the agent asked for a human to review")
                status = {
                    Lane.AUTO: "applied",
                    Lane.APPROVAL: "pending_approval",
                    Lane.BLOCKED: "blocked",
                }[decision.lane]

            row = self._insert_change(
                actor=actor,
                idempotency_key=idempotency_key,
                payload_hash=payload_hash,
                op="update",
                object=obj,
                record_id=record_id,
                diff_json=_canon(diff),
                diff_hash=_hash({"record_id": record_id, "base_version": record["version"], "diff": diff}),
                base_version=record["version"],
                lane=decision.lane.label,
                reasons_json=_canon(decision.reasons),
                reason=reason,
                status=status,
            )
            if status == "applied":
                self._apply(row)
            return self._present(row)

    def propose_account(
        self,
        actor: str,
        name: str,
        domain: str,
        industry: str,
        idempotency_key: str,
        reason: str = "",
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Create an account, unless it already exists under another spelling."""
        if not idempotency_key:
            raise PolicyError("idempotency_key is required for every write")
        if not name.strip() or not domain.strip():
            raise PolicyError("name and domain are required")
        values = {
            "name": name.strip(),
            "domain": normalize_domain(domain),
            "industry": industry.strip(),
            "owner": owner,
            "arr": 0.0,
        }
        payload_hash = _hash({"op": "create", "object": "account", "values": values})
        with self._tx():
            replay = self._check_idempotency(actor, idempotency_key, payload_hash)
            if replay:
                return replay

            decision = Decision()
            for acc in self.conn.execute("SELECT id, name, domain FROM accounts"):
                if normalize_domain(acc["domain"]) == values["domain"]:
                    decision.add(Lane.BLOCKED, "domain", f"duplicate of {acc['id']} ({acc['name']}), same domain")
                elif normalize_name(acc["name"]) == normalize_name(values["name"]):
                    decision.add(
                        Lane.APPROVAL, "name", f"possible duplicate of {acc['id']} ({acc['name']}), same name"
                    )
            if not decision.reasons:
                decision.add(Lane.AUTO, "*", "no duplicate by domain or name; creates are reversible")

            status = {Lane.AUTO: "applied", Lane.APPROVAL: "pending_approval", Lane.BLOCKED: "blocked"}[
                decision.lane
            ]
            rid = f"acc_{uuid.uuid4().hex[:8]}"
            diff = {f: {"before": None, "after": v} for f, v in values.items()}
            row = self._insert_change(
                actor=actor,
                idempotency_key=idempotency_key,
                payload_hash=payload_hash,
                op="create",
                object="account",
                record_id=rid,
                diff_json=_canon(diff),
                diff_hash=_hash({"record_id": rid, "base_version": 0, "diff": diff}),
                base_version=0,
                lane=decision.lane.label,
                reasons_json=_canon(decision.reasons),
                reason=reason,
                status=status,
            )
            if status == "applied":
                self._apply(row)
            return self._present(row)

    # ------------------------------------------------------------------ human decisions

    def approve(self, change_id: str, approver: str, diff_hash: str, note: str = "") -> dict[str, Any]:
        with self._tx():
            row = self._change_row(change_id)
            if row["status"] != "pending_approval":
                raise InvalidState(f"{change_id} is {row['status']}, not pending_approval", status=row["status"])
            if approver == row["actor"]:
                raise SegregationOfDuties("the proposer of a change cannot approve it")
            if diff_hash != row["diff_hash"]:
                raise DiffMismatch("diff_hash does not match; you approved a different diff than the one stored")

            if row["op"] == "update":
                record = self._record(row["object"], row["record_id"])
                if record is None or record["version"] != row["base_version"]:
                    self._set_status(change_id, "stale", approver, "record changed after this diff was computed")
                    return self._present(self._change_row(change_id))
            else:
                # A create approved after someone else created the same domain is stale too.
                dom = json.loads(row["diff_json"])["domain"]["after"]
                for acc in self.conn.execute("SELECT id, domain FROM accounts"):
                    if normalize_domain(acc["domain"]) == dom:
                        self._set_status(change_id, "stale", approver, f"{acc['id']} now has this domain")
                        return self._present(self._change_row(change_id))

            self._apply(row)
            self._set_status(change_id, "applied", approver, note or None)
            return self._present(self._change_row(change_id))

    def reject(self, change_id: str, approver: str, note: str = "") -> dict[str, Any]:
        with self._tx():
            row = self._change_row(change_id)
            if row["status"] != "pending_approval":
                raise InvalidState(f"{change_id} is {row['status']}, not pending_approval", status=row["status"])
            self._set_status(change_id, "rejected", approver, note or None)
            return self._present(self._change_row(change_id))

    def rollback(self, change_id: str, requested_by: str) -> dict[str, Any]:
        with self._tx():
            row = self._change_row(change_id)
            if row["status"] != "applied":
                raise InvalidState(f"{change_id} is {row['status']}; only applied changes roll back")
            obj, rid, diff = row["object"], row["record_id"], json.loads(row["diff_json"])
            record = self._record(obj, rid)
            if record is None:
                raise RollbackConflict(f"{obj} {rid} no longer exists")

            drifted = [f for f, ch in diff.items() if record[f] != ch["after"]]
            if drifted:
                raise RollbackConflict(
                    f"fields changed since {change_id} applied: {drifted}. Fix forward instead.",
                    drifted=drifted,
                )

            reverse = {f: {"before": ch["after"], "after": ch["before"]} for f, ch in diff.items()}
            if row["op"] == "create":
                kids = self.conn.execute(
                    "SELECT COUNT(*) FROM opportunities WHERE account_id = ?", (rid,)
                ).fetchone()[0]
                if kids or record["version"] != 1:
                    raise RollbackConflict(f"{rid} has been used or edited since it was created")
                self.conn.execute(f"DELETE FROM {TABLE[obj]} WHERE id = ?", (rid,))
            else:
                sets = ", ".join(f"{f} = ?" for f in reverse)
                self.conn.execute(
                    f"UPDATE {TABLE[obj]} SET {sets}, version = version + 1, updated_at = ? WHERE id = ?",
                    (*[ch["after"] for ch in reverse.values()], self.clock(), rid),
                )
            self._ledger(change_id, "rollback", requested_by, obj, rid, reverse)
            self._set_status(change_id, "rolled_back")  # keep decided_by: who approved still matters
            self.conn.execute("UPDATE change_requests SET rolled_back_by = ? WHERE id = ?", (requested_by, change_id))
            return self._present(self._change_row(change_id))

    # ------------------------------------------------------------------ reads

    def get_change(self, change_id: str) -> dict[str, Any]:
        with self._lock:
            return self._present(self._change_row(change_id))

    def list_changes(self, status: str | None = None, actor: str | None = None) -> list[dict[str, Any]]:
        q, args = "SELECT * FROM change_requests WHERE 1=1", []
        if status:
            q, args = q + " AND status = ?", [*args, status]
        if actor:
            q, args = q + " AND actor = ?", [*args, actor]
        with self._lock:
            return [self._present(dict(r)) for r in self.conn.execute(q + " ORDER BY created_at, id", args)]

    def ledger(
        self, actor: str | None = None, obj: str | None = None, record_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Answers 'which records did this agent change, and what were they before?'"""
        q, args = "SELECT * FROM ledger WHERE 1=1", []
        for col, val in (("actor", actor), ("object", obj), ("record_id", record_id)):
            if val:
                q, args = q + f" AND {col} = ?", [*args, val]
        with self._lock:
            rows = self.conn.execute(q + " ORDER BY seq", args).fetchall()
        return [
            {**dict(r), "before": json.loads(r["before"]), "after": json.loads(r["after"])} for r in rows
        ]
