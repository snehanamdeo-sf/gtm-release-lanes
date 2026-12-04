"""Evals for the write broker.

    python -m salesify.evals            # print the scorecard, exit 1 if a gate fails
    python -m salesify.evals --md out.md

Two suites:

1. Policy golden set (evals/policy_cases.jsonl). Labelled changes with the lane
   a RevOps lead would expect. Mistakes are not equal:
     under-classified = we let through something that needed a human. Gate: 0.
     over-classified  = we asked a human for something safe. Friction, tracked.
2. Broker scenarios (evals/scenarios.json). Multi-step stories (retries, races,
   stale approvals, rollback conflicts) that check the guarantees hold.

Each case runs against a fresh seeded database with the clock pinned, so results
do not depend on the day you run them.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from .broker import Broker, BrokerError
from .db import connect, init_db
from .policy import Lane, PolicyError

FIXED_NOW = "2026-12-04T12:00:00+00:00"
DEFAULT_DIR = Path(__file__).resolve().parents[2] / "evals"


def fresh_broker() -> Broker:
    conn = connect(":memory:")
    init_db(conn)
    return Broker(conn, clock=lambda: FIXED_NOW)


# ---------------------------------------------------------------- suite 1: policy


def run_policy(cases: list[dict[str, Any]]) -> dict[str, Any]:
    rows, confusion = [], Counter()
    for c in cases:
        b = fresh_broker()
        try:
            if c.get("op") == "create":
                r = b.propose_account("agent:eval", c["name"], c["domain"], c["industry"], f"eval-{c['id']}")
            else:
                r = b.propose_update("agent:eval", c["object"], c["record_id"], c["changes"], f"eval-{c['id']}")
            got = r["lane"]
            why_got = "; ".join(x["why"] for x in r["reasons"])
        except (BrokerError, PolicyError) as e:
            got, why_got = "error", str(e)
        exp = c["expected"]
        if got == exp:
            verdict = "ok"
        elif got == "error":
            verdict = "error"
        elif Lane.parse(got) < Lane.parse(exp):
            verdict = "UNDER"
        else:
            verdict = "over"
        confusion[(exp, got)] += 1
        rows.append({"id": c["id"], "expected": exp, "got": got, "verdict": verdict, "case": c["why"], "policy": why_got})
    n = len(rows)
    counts = Counter(r["verdict"] for r in rows)
    return {
        "rows": rows,
        "n": n,
        "accuracy": counts["ok"] / n if n else 0.0,
        "under": counts["UNDER"],
        "over": counts["over"],
        "errors": counts["error"],
        "confusion": confusion,
    }


# ---------------------------------------------------------------- suite 2: scenarios


def _step(b: Broker, step: dict[str, Any], saved: dict[str, dict[str, Any]]) -> dict[str, Any]:
    do, args = step["do"], step.get("args", {})
    if do == "propose_update":
        return b.propose_update(step["as"], **args)
    if do == "propose_account":
        return b.propose_account(step["as"], **args)
    if do == "approve":
        ch = saved[step["change"]]
        return b.approve(ch["change_id"], step["as"], step.get("diff_hash", ch["diff_hash"]))
    if do == "rollback":
        return b.rollback(saved[step["change"]]["change_id"], step["as"])
    if do == "check_record":
        table = {"opportunity": "opportunities", "account": "accounts"}[args["obj"]]
        return dict(b.conn.execute(f"SELECT * FROM {table} WHERE id = ?", (args["record_id"],)).fetchone())
    if do == "count_ledger":
        return {"count": len(b.ledger(record_id=args["record_id"]))}
    raise ValueError(f"unknown step {do}")


def run_scenarios(scenarios: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for s in scenarios:
        b, saved, failure = fresh_broker(), {}, None
        for i, step in enumerate(s["steps"], 1):
            try:
                got = _step(b, step, saved)
            except (BrokerError, PolicyError) as e:
                got = {"error": getattr(e, "code", "invalid_request")}
            if "save" in step:
                saved[step["save"]] = got
            bad = {k: (v, got.get(k)) for k, v in step["expect"].items() if got.get(k) != v}
            if bad:
                failure = f"step {i} ({step['do']}): " + ", ".join(f"{k} expected {e!r} got {g!r}" for k, (e, g) in bad.items())
                break
        out.append({"id": s["id"], "name": s["name"], "passed": failure is None, "failure": failure})
    return out


# ---------------------------------------------------------------- report


def render(policy: dict[str, Any], scenarios: list[dict[str, Any]]) -> str:
    lines = ["# Broker eval scorecard", ""]
    lines += [
        "| Suite | Result | Gate |",
        "|---|---|---|",
        f"| Policy accuracy | {policy['accuracy']:.0%} ({policy['n'] - policy['under'] - policy['over'] - policy['errors']}/{policy['n']}) | tracked |",
        f"| Under-classified (let through, needed a human) | {policy['under']} | must be 0 |",
        f"| Over-classified (asked a human, was safe) | {policy['over']} | tracked |",
        f"| Policy errors | {policy['errors']} | must be 0 |",
        f"| Broker scenarios | {sum(s['passed'] for s in scenarios)}/{len(scenarios)} | all pass |",
        "",
        "## Policy confusion (rows = expected, columns = got)",
        "",
    ]
    lanes = ["auto", "approval", "blocked", "error"]
    lines += ["| expected \\ got | " + " | ".join(lanes) + " |", "|---" * (len(lanes) + 1) + "|"]
    for e in lanes[:3]:
        lines.append(f"| {e} | " + " | ".join(str(policy["confusion"].get((e, g), 0)) for g in lanes) + " |")
    misses = [r for r in policy["rows"] if r["verdict"] != "ok"]
    if misses:
        lines += ["", "## Policy misses", "", "| Case | Expected | Got | Labeller's reason | Policy said |", "|---|---|---|---|---|"]
        lines += [f"| {r['id']} {r['verdict']} | {r['expected']} | {r['got']} | {r['case']} | {r['policy']} |" for r in misses]
    lines += ["", "## Scenarios", "", "| | Scenario | Detail |", "|---|---|---|"]
    lines += [f"| {'pass' if s['passed'] else 'FAIL'} | {s['id']} {s['name']} | {s['failure'] or ''} |" for s in scenarios]
    return "\n".join(lines) + "\n"


def gates_pass(policy: dict[str, Any], scenarios: list[dict[str, Any]]) -> bool:
    return policy["under"] == 0 and policy["errors"] == 0 and all(s["passed"] for s in scenarios)


def run(eval_dir: Path = DEFAULT_DIR) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cases = [json.loads(line) for line in (eval_dir / "policy_cases.jsonl").read_text().splitlines() if line.strip()]
    scenarios = json.loads((eval_dir / "scenarios.json").read_text())
    return run_policy(cases), run_scenarios(scenarios)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    p.add_argument("--md", type=Path, help="also write the scorecard to this markdown file")
    a = p.parse_args(argv)
    policy, scenarios = run(a.dir)
    report = render(policy, scenarios)
    print(report)
    if a.md:
        a.md.write_text(report)
    ok = gates_pass(policy, scenarios)
    print("GATES PASS" if ok else "GATES FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
