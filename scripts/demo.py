"""A 30-second walk through the whole loop, printed step by step.

    python scripts/demo.py

The agent talks MCP (in process). The human side calls the broker directly,
which is what the FastAPI endpoints do.
"""

import asyncio
import json

from mcp import Client

from salesify.broker import Broker, BrokerError
from salesify.db import connect, init_db
from salesify.mcp_server import build_mcp


def show(title, payload=None):
    print(f"\n== {title}")
    if payload is not None:
        keep = ("status", "lane", "diff", "reasons", "replayed", "decided_by", "rolled_back_by", "error")
        if isinstance(payload, dict):
            payload = {k: v for k, v in payload.items() if k in keep} or payload
        print(json.dumps(payload, indent=2, default=str))


def data(r):
    sc = r.structured_content
    return sc["result"] if isinstance(sc, dict) and set(sc) == {"result"} else sc


async def main():
    conn = connect(":memory:")
    init_db(conn)
    broker = Broker(conn, clock=lambda: "2026-12-04T12:00:00+00:00")  # pinned so output matches the README
    mcp = build_mcp(conn, broker, agent_id="agent:forecast-bot")

    async with Client(mcp) as agent:
        call = lambda name, **kw: agent.call_tool(name, kw)

        show("1. Agent fixes a next step: low risk, applies at once",
             data(await call("propose_update", object="opportunity", record_id="opp_001",
                             changes={"next_step": "Pricing call moved to Thursday"},
                             idempotency_key="nw-ns-1", reason="Rep's email said Thursday")))

        slip = data(await call("propose_update", object="opportunity", record_id="opp_003",
                               changes={"close_date": "2027-01-15"},
                               idempotency_key="acme-slip-1", reason="Legal redlines will not finish in December"))
        show("2. Agent slips a Commit deal into next quarter: held for a human", slip)

        again = data(await call("propose_update", object="opportunity", record_id="opp_003",
                                changes={"close_date": "2027-01-15"},
                                idempotency_key="acme-slip-1", reason="Legal redlines will not finish in December"))
        show("3. Agent retries after a timeout: same change, nothing doubled", again)

        show("4. Agent tries to mark a deal Closed Won: blocked",
             data(await call("propose_update", object="opportunity", record_id="opp_007",
                             changes={"stage": "Closed Won"}, idempotency_key="init-won", reason="PO arrived")))

        try:
            broker.approve(slip["change_id"], "agent:forecast-bot", slip["diff_hash"])
        except BrokerError as e:
            show("5. The agent's own identity cannot approve", {"error": f"{e.code}: {e}"})

        show("6. Sales manager approves the exact diff they saw",
             broker.approve(slip["change_id"], "dev.k", slip["diff_hash"]))

        show("7. Ledger: everything this agent changed, with before values",
             [{k: e[k] for k in ("record_id", "field", "before", "after")} for e in broker.ledger(actor="agent:forecast-bot")])

        show("8. VP disagrees: roll the slip back", broker.rollback(slip["change_id"], "vp.sales"))
        opp = data(await call("get_opportunity", opportunity_id="opp_003"))
        show("9. Deal is back where it was", {"close_date": opp["close_date"], "version": opp["version"]})


if __name__ == "__main__":
    asyncio.run(main())
