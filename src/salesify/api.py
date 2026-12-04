"""The human surface (FastAPI) with the agent surface (MCP) mounted at /mcp.

One process, two doors:
    /mcp                       agents: reads and proposals (streamable HTTP)
    /approvals, /changes, ...  people: approve, reject, roll back, audit

Phase 1 trusts the `approver` field in the request body. Phase 2 replaces it
with an authenticated identity (OAuth on /mcp, SSO on the human API).
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import crm
from .broker import (
    Broker,
    BrokerError,
    DiffMismatch,
    IdempotencyConflict,
    InvalidState,
    NotFound,
    RollbackConflict,
    SegregationOfDuties,
)
from .db import connect, init_db
from .mcp_server import build_mcp
from .policy import PolicyError

STATUS = {
    NotFound: 404,
    IdempotencyConflict: 409,
    InvalidState: 409,
    RollbackConflict: 409,
    DiffMismatch: 409,
    SegregationOfDuties: 403,
}


class Decision(BaseModel):
    approver: str = Field(examples=["maya.r"])
    diff_hash: str = Field(description="The diff_hash shown on the change you reviewed")
    note: str = ""


class Rejection(BaseModel):
    approver: str
    note: str = ""


class RollbackRequest(BaseModel):
    requested_by: str


def create_app(db_path: str | None = None, agent_id: str | None = None) -> FastAPI:
    conn = connect(db_path or os.environ.get("SALESIFY_DB", ":memory:"))
    init_db(conn)
    broker = Broker(conn)
    mcp = build_mcp(conn, broker, agent_id)
    mcp_app = mcp.streamable_http_app(streamable_http_path="/mcp", stateless_http=True, json_response=True)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # Mounted sub-apps don't run their own lifespan, so start MCP's session manager here.
        async with mcp.session_manager.run():
            yield

    app = FastAPI(
        title="Salesify revenue MCP",
        description="Agents propose CRM writes over MCP; people approve, audit and roll back here.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.broker, app.state.conn, app.state.mcp = broker, conn, mcp

    @app.exception_handler(BrokerError)
    async def broker_error(_, exc: BrokerError):
        return JSONResponse(
            status_code=STATUS.get(type(exc), 400),
            content={"error": exc.code, "message": str(exc), **exc.details},
        )

    @app.exception_handler(PolicyError)
    async def policy_error(_, exc: PolicyError):
        return JSONResponse(status_code=422, content={"error": "invalid_request", "message": str(exc)})

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/approvals", summary="Changes waiting for a human")
    def approvals():
        return broker.list_changes(status="pending_approval")

    @app.post("/approvals/{change_id}/approve")
    def approve(change_id: str, body: Decision):
        return broker.approve(change_id, body.approver, body.diff_hash, body.note)

    @app.post("/approvals/{change_id}/reject")
    def reject(change_id: str, body: Rejection):
        return broker.reject(change_id, body.approver, body.note)

    @app.get("/changes")
    def changes(status: str | None = None, actor: str | None = None):
        return broker.list_changes(status=status, actor=actor)

    @app.get("/changes/{change_id}")
    def change(change_id: str):
        return broker.get_change(change_id)

    @app.post("/changes/{change_id}/rollback")
    def rollback(change_id: str, body: RollbackRequest):
        return broker.rollback(change_id, body.requested_by)

    @app.get("/ledger", summary="Which records changed, by whom, from what to what")
    def ledger(
        actor: str | None = None,
        object: str | None = Query(None, description="opportunity | account"),
        record_id: str | None = None,
    ):
        return broker.ledger(actor=actor, obj=object, record_id=record_id)

    @app.get("/pipeline")
    def pipeline(owner: str | None = None):
        with broker._lock:
            return crm.pipeline_summary(conn, owner)

    @app.get("/opportunities/{opportunity_id}")
    def opportunity(opportunity_id: str):
        with broker._lock:
            opp = crm.get_opportunity(conn, opportunity_id)
        if not opp:
            raise HTTPException(404, f"no opportunity {opportunity_id}")
        return opp

    # Mounted last at the root so FastAPI routes match first and MCP answers at /mcp exactly.
    app.mount("/", mcp_app)
    return app


def main() -> None:
    import uvicorn

    uvicorn.run(create_app(), host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")))


if __name__ == "__main__":
    main()
