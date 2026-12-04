"""The agent's view: talk to the server through a real MCP client, in process."""

import pytest
from mcp import Client

from salesify.broker import Broker
from salesify.db import connect, init_db
from salesify.mcp_server import build_mcp

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def server():
    conn = connect(":memory:")
    init_db(conn)
    broker = Broker(conn, clock=lambda: "2026-12-04T12:00:00+00:00")
    return build_mcp(conn, broker, agent_id="agent:mcp-test"), broker


def data(result):
    assert not result.is_error, result.content
    sc = result.structured_content
    return sc["result"] if isinstance(sc, dict) and set(sc) == {"result"} else sc


async def test_agent_surface_has_no_approval_tools(server):
    mcp, _ = server
    async with Client(mcp) as c:
        names = {t.name for t in (await c.list_tools()).tools}
    assert {"propose_update", "propose_account", "pipeline_summary", "get_change"} <= names
    assert not names & {"approve", "approve_change", "reject", "rollback"}


async def test_reads(server):
    mcp, _ = server
    async with Client(mcp) as c:
        hits = data(await c.call_tool("search_accounts", {"query": "acme"}))
        assert hits[0]["id"] == "acc_002"
        summary = data(await c.call_tool("pipeline_summary", {}))
        assert summary["open_pipeline"] > 0


async def test_propose_then_human_approves(server):
    mcp, broker = server
    async with Client(mcp) as c:
        r = data(
            await c.call_tool(
                "propose_update",
                {
                    "object": "opportunity",
                    "record_id": "opp_010",
                    "changes": {"close_date": "2027-02-15"},
                    "idempotency_key": "slip-opp010",
                    "reason": "Exec sponsor on leave until January",
                },
            )
        )
        assert r["status"] == "pending_approval" and r["actor"] == "agent:mcp-test"

        broker.approve(r["change_id"], "sam.t", r["diff_hash"])  # the human side
        status = data(await c.call_tool("get_change", {"change_id": r["change_id"]}))
        assert status["status"] == "applied"
        history = data(await c.call_tool("record_history", {"object": "opportunity", "record_id": "opp_010"}))
        assert history[0]["before"] == "2026-12-29"


async def test_policy_errors_come_back_as_tool_errors(server):
    mcp, _ = server
    async with Client(mcp) as c:
        r = await c.call_tool(
            "propose_update",
            {
                "object": "opportunity",
                "record_id": "opp_001",
                "changes": {"probability": 90},
                "idempotency_key": "x",
                "reason": "",
            },
        )
    assert r.is_error
    assert "not writable" in r.content[0].text
