"""End to end over real sockets: uvicorn serving FastAPI with MCP mounted at /mcp.

An MCP client proposes as the agent; httpx plays the human approver.
"""

import socket
import threading
import time

import httpx
import pytest
import uvicorn
from mcp import Client

from salesify.api import create_app

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def base_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(create_app(":memory:", agent_id="agent:e2e"), host="127.0.0.1", port=port, log_level="warning")
    )
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(timeout=5)


def data(result):
    assert not result.is_error, result.content
    sc = result.structured_content
    return sc["result"] if isinstance(sc, dict) and set(sc) == {"result"} else sc


async def test_full_loop_propose_approve_ledger_rollback(base_url):
    http = httpx.Client(base_url=base_url)
    async with Client(f"{base_url}/mcp") as agent:
        # 1. Agent asks to push a Q4 commit deal into Q1. Needs a human.
        args = {
            "object": "opportunity",
            "record_id": "opp_012",
            "changes": {"close_date": "2027-01-20", "next_step": "Discount approval slipped"},
            "idempotency_key": "wayne-slip",
            "reason": "Customer finance froze spend until January",
        }
        r = data(await agent.call_tool("propose_update", args))
        assert r["status"] == "pending_approval"

        # 2. Network blip: the agent retries. Still one change.
        again = data(await agent.call_tool("propose_update", args))
        assert again["change_id"] == r["change_id"] and again["replayed"]

    # 3. The human sees it in the queue and approves the exact diff.
    queue = http.get("/approvals").json()
    assert [c["change_id"] for c in queue] == [r["change_id"]]
    assert http.post(
        f"/approvals/{r['change_id']}/approve", json={"approver": "agent:e2e", "diff_hash": r["diff_hash"]}
    ).status_code == 403  # proposer cannot approve
    ok = http.post(f"/approvals/{r['change_id']}/approve", json={"approver": "maya.r", "diff_hash": r["diff_hash"]})
    assert ok.status_code == 200 and ok.json()["status"] == "applied"
    assert http.get("/opportunities/opp_012").json()["close_date"] == "2027-01-20"

    # 4. Audit: what did this agent change?
    ledger = http.get("/ledger", params={"actor": "agent:e2e"}).json()
    assert {(e["field"], e["before"]) for e in ledger} == {
        ("close_date", "2026-12-19"),
        ("next_step", "Final discount approval"),
    }

    # 5. Sales leadership disagrees: roll it back.
    rb = http.post(f"/changes/{r['change_id']}/rollback", json={"requested_by": "vp.sales"})
    assert rb.status_code == 200 and rb.json()["status"] == "rolled_back"
    assert http.get("/opportunities/opp_012").json()["close_date"] == "2026-12-19"

    # 6. A second rollback is refused, with a clear error.
    again = http.post(f"/changes/{r['change_id']}/rollback", json={"requested_by": "vp.sales"})
    assert again.status_code == 409 and again.json()["error"] == "invalid_state"


def test_health_and_openapi(base_url):
    http = httpx.Client(base_url=base_url)
    assert http.get("/health").json() == {"ok": True}
    paths = http.get("/openapi.json").json()["paths"]
    assert "/approvals/{change_id}/approve" in paths
