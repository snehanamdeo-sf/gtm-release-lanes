"""The agent surface: MCP tools over the mock CRM.

What an agent can do here:
- read accounts, opportunities and pipeline
- *propose* writes, which the broker classifies into auto / approval / blocked
- check on a change it proposed, and read a record's change history

What an agent cannot do here, by construction: approve, reject or roll back.
Those tools do not exist on this surface. They live on the human HTTP API.

The agent's identity comes from server config (SALESIFY_AGENT_ID), never from a
tool argument, so an agent cannot claim to be someone else.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

from . import crm
from .broker import Broker, BrokerError
from .policy import PolicyError

INSTRUCTIONS = """\
Revenue CRM tools. Reads are free. Every write is a *proposal*:
- pass a fresh idempotency_key per intended change and reuse it on retries;
- the result's `status` tells you what happened: applied, pending_approval,
  blocked, or noop. Do not retry a blocked change with a new key;
- a pending change is decided by a human; poll get_change for the outcome.
Always say why in `reason`: approvers read it.
"""

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def build_mcp(conn: sqlite3.Connection, broker: Broker, agent_id: str | None = None) -> MCPServer:
    actor = agent_id or os.environ.get("SALESIFY_AGENT_ID", "agent:demo")
    mcp = MCPServer("salesify-revenue", instructions=INSTRUCTIONS, version="0.1.0")

    def guarded(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (BrokerError, PolicyError) as e:
            code = getattr(e, "code", "invalid_request")
            raise ToolError(f"[{code}] {e}") from e

    # ---------------------------------------------------------------- reads

    @mcp.tool(annotations=READ)
    def search_accounts(query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Find accounts by name or domain substring."""
        with broker._lock:
            return crm.search_accounts(conn, query, limit)

    @mcp.tool(annotations=READ)
    def get_account(account_id: str) -> dict[str, Any]:
        """One account with its opportunities."""
        with broker._lock:
            acc = crm.get_account(conn, account_id)
        if acc is None:
            raise ToolError(f"[not_found] no account {account_id}")
        return acc

    @mcp.tool(annotations=READ)
    def get_opportunity(opportunity_id: str) -> dict[str, Any]:
        """One opportunity, including its current version number."""
        with broker._lock:
            opp = crm.get_opportunity(conn, opportunity_id)
        if opp is None:
            raise ToolError(f"[not_found] no opportunity {opportunity_id}")
        return opp

    @mcp.tool(annotations=READ)
    def pipeline_summary(owner: str | None = None) -> dict[str, Any]:
        """Open pipeline by stage and by close quarter, optionally for one owner."""
        with broker._lock:
            return crm.pipeline_summary(conn, owner)

    @mcp.tool(annotations=READ)
    def get_change(change_id: str) -> dict[str, Any]:
        """Status of a change you proposed: applied, pending_approval, rejected, stale, ..."""
        return guarded(broker.get_change, change_id)

    @mcp.tool(annotations=READ)
    def record_history(object: str, record_id: str) -> list[dict[str, Any]]:
        """Every field change the broker has made to one record, with before and after values."""
        return broker.ledger(obj=object, record_id=record_id)

    # ---------------------------------------------------------------- writes (proposals)

    @mcp.tool(annotations=WRITE)
    def propose_update(
        object: str,
        record_id: str,
        changes: dict[str, Any],
        idempotency_key: str,
        reason: str,
        require_approval: bool = False,
    ) -> dict[str, Any]:
        """Propose field changes to an opportunity or account.

        object: "opportunity" or "account". changes: {field: new_value}.
        Low-risk changes apply at once; others wait for a human; some are blocked.
        Set require_approval=true if you are unsure; it can raise the lane, never lower it.
        """
        return guarded(
            broker.propose_update, actor, object, record_id, changes, idempotency_key, reason, require_approval
        )

    @mcp.tool(annotations=WRITE)
    def propose_account(name: str, domain: str, industry: str, idempotency_key: str, reason: str) -> dict[str, Any]:
        """Create an account. Blocked if the domain already exists; held for approval on a name match."""
        return guarded(broker.propose_account, actor, name, domain, industry, idempotency_key, reason)

    return mcp
