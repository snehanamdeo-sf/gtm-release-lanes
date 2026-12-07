"""Questions the ledger answers.

  what_changed(release)  which records a release changed, with before and after
  fix_plan(release)      which changes can be reverted, and which a person must decide
  silent_changes()       values that moved with no change event (formulas, rollups)
  fingerprint(release)   business totals before and after a deploy

Timestamps are ISO-8601 UTC strings in one format, so string order is time order.
A snapshot taken at time T holds every change made before T.
"""

from collections import defaultdict

END_OF_TIME = "9999-12-31T23:59:59Z"


def value_at(conn, obj, record_id, field, t):
    """Value of a field just before time t: latest snapshot, then replay events."""
    snap = conn.execute(
        "SELECT taken_at, value FROM snapshots WHERE object=? AND record_id=? AND field=?"
        " AND taken_at <= ? ORDER BY taken_at DESC LIMIT 1",
        (obj, record_id, field, t),
    ).fetchone()
    since = snap["taken_at"] if snap else ""
    ev = conn.execute(
        "SELECT new_value FROM record_changes WHERE object=? AND record_id=? AND field=?"
        " AND changed_at >= ? AND changed_at < ? ORDER BY changed_at DESC, event_id DESC LIMIT 1",
        (obj, record_id, field, since, t),
    ).fetchone()
    if ev:
        return ev["new_value"]
    return snap["value"] if snap else None


def attribute(conn, event):
    """The release whose logic most likely made this change, or None.

    Rule: a change made by automation or an integration belongs to the latest
    release deployed before it that can write that field. Edits people make by
    hand belong to no release. This is inference, not proof: it is only as good
    as the write list, which is why the result says "attributed".
    """
    if event["origin"] == "user":
        return None
    row = conn.execute(
        "SELECT d.release_id FROM deploys d JOIN deploy_writes w USING (release_id)"
        " WHERE w.object=? AND w.field=? AND d.deployed_at <= ?"
        " ORDER BY d.deployed_at DESC LIMIT 1",
        (event["object"], event["field"], event["changed_at"]),
    ).fetchone()
    return row["release_id"] if row else None


def release(conn, release_id):
    row = conn.execute("SELECT * FROM deploys WHERE release_id=?", (release_id,)).fetchone()
    if row is None:
        raise KeyError(f"unknown release {release_id}")
    return row


def what_changed(conn, release_id):
    deployed_at = release(conn, release_id)["deployed_at"]
    events = conn.execute(
        "SELECT * FROM record_changes WHERE changed_at >= ? ORDER BY changed_at, event_id",
        (deployed_at,),
    ).fetchall()
    out = []
    for e in events:
        if attribute(conn, e) != release_id:
            continue
        out.append({
            "event_id": e["event_id"],
            "object": e["object"],
            "record_id": e["record_id"],
            "field": e["field"],
            "before": value_at(conn, e["object"], e["record_id"], e["field"], e["changed_at"]),
            "after": e["new_value"],
            "changed_at": e["changed_at"],
            "triggered_by": e["changed_by"],
        })
    return out


def fix_plan(conn, release_id):
    """Per record field: revert if nothing touched it since, else flag a conflict.

    Nothing is written. A data fix is a change too, so it goes through the
    pipeline like any other.
    """
    by_key = defaultdict(list)
    for c in what_changed(conn, release_id):
        by_key[(c["object"], c["record_id"], c["field"])].append(c)

    plan = []
    for (obj, rid, field), changes in by_key.items():
        first, last = changes[0], changes[-1]
        later = conn.execute(
            "SELECT * FROM record_changes WHERE object=? AND record_id=? AND field=?"
            " AND (changed_at > ? OR (changed_at = ? AND event_id > ?))"
            " ORDER BY changed_at, event_id",
            (obj, rid, field, last["changed_at"], last["changed_at"], last["event_id"]),
        ).fetchall()
        step = {
            "object": obj, "record_id": rid, "field": field,
            "release_value": last["after"], "restore_to": first["before"],
            "current": value_at(conn, obj, rid, field, END_OF_TIME),
        }
        if later:
            who = ", ".join(sorted({f'{e["changed_by"]} ({e["origin"]})' for e in later}))
            step.update(action="conflict", reason=f"changed again since by {who}")
        elif first["before"] is None:
            step.update(action="conflict", reason="no before-value in ledger")
        else:
            step.update(action="revert", reason="untouched since the release changed it")
        plan.append(step)
    return plan


def silent_changes(conn):
    """Values that differ between two snapshots with no event to explain them.

    CDC never fires for formula or rollup fields, so a release that changes a
    formula moves numbers with no trace. Each finding lists the releases
    deployed in that window as candidates.
    """
    times = [r[0] for r in conn.execute("SELECT DISTINCT taken_at FROM snapshots ORDER BY 1")]
    out = []
    for t1, t2 in zip(times, times[1:]):
        rows = conn.execute(
            "SELECT object, record_id, field, value FROM snapshots WHERE taken_at=?", (t2,)
        ).fetchall()
        for r in rows:
            expected = _replay(conn, r, t1, t2)
            if expected is not None and expected != r["value"]:
                candidates = _candidates(conn, r, t1, t2)
                out.append({
                    "object": r["object"], "record_id": r["record_id"], "field": r["field"],
                    "was": expected, "now": r["value"], "between": (t1, t2),
                    "candidate_releases": candidates,
                })
    return out


def _candidates(conn, r, t1, t2):
    """Releases deployed in the window, plus releases whose attributed changes
    touched the same record in the window (a formula follows its inputs)."""
    found = {d[0]: d[1] for d in conn.execute(
        "SELECT release_id, deployed_at FROM deploys WHERE deployed_at > ? AND deployed_at <= ?",
        (t1, t2))}
    for e in conn.execute(
        "SELECT * FROM record_changes WHERE object=? AND record_id=?"
        " AND changed_at >= ? AND changed_at < ?", (r["object"], r["record_id"], t1, t2)):
        rid = attribute(conn, e)
        if rid:
            found[rid] = release(conn, rid)["deployed_at"]
    return sorted(found, key=found.get)


def _snap(conn, r, t):
    row = conn.execute(
        "SELECT value FROM snapshots WHERE taken_at=? AND object=? AND record_id=? AND field=?",
        (t, r["object"], r["record_id"], r["field"]),
    ).fetchone()
    return row["value"] if row else None


def _replay(conn, r, t1, t2):
    """Expected value at t2: the t1 snapshot plus every event in [t1, t2)."""
    ev = conn.execute(
        "SELECT new_value FROM record_changes WHERE object=? AND record_id=? AND field=?"
        " AND changed_at >= ? AND changed_at < ? ORDER BY changed_at DESC, event_id DESC LIMIT 1",
        (r["object"], r["record_id"], r["field"], t1, t2),
    ).fetchone()
    return ev["new_value"] if ev else _snap(conn, r, t1)


def fingerprint(conn, release_id, defs):
    """Business totals on the last snapshot before a deploy, the first one after,
    and the latest one. Bad logic keeps spreading as records get edited, so the
    latest column is often the one that matters."""
    deployed_at = release(conn, release_id)["deployed_at"]
    one = lambda sql: conn.execute(sql, (deployed_at,)).fetchone()[0]
    before_t = one("SELECT MAX(taken_at) FROM snapshots WHERE taken_at <= ?")
    after_t = one("SELECT MIN(taken_at) FROM snapshots WHERE taken_at > ?")
    latest_t = one("SELECT MAX(taken_at) FROM snapshots WHERE taken_at > ?")
    out = []
    for d in defs:
        b, a, l = (_totals(conn, d, t) if t else {} for t in (before_t, after_t, latest_t))
        for group in sorted(set(b) | set(a) | set(l), key=str):
            row = {
                "metric": d["name"] if group is None else f'{d["name"]} [{group}]',
                "before": b.get(group), "next_snapshot": a.get(group), "latest": l.get(group),
                "window": (before_t, after_t, latest_t),
            }
            row["delta_to_latest"] = (None if row["before"] is None or row["latest"] is None
                                      else row["latest"] - row["before"])
            out.append(row)
    return out


def _totals(conn, d, t):
    vals = conn.execute(
        "SELECT record_id, value FROM snapshots WHERE taken_at=? AND object=? AND field=?",
        (t, d["object"], d["sum_field"]),
    ).fetchall()
    totals = defaultdict(float)
    for v in vals:
        group = None
        if d.get("group_by"):
            group = _snap(conn, {"object": d["object"], "record_id": v["record_id"],
                                 "field": d["group_by"]}, t)
        totals[group] += float(v["value"])
    return dict(totals)
