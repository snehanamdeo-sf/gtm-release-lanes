"""Run the MCP tools over stdio, for Claude Desktop / Claude Code style clients.

    SALESIFY_DB=./salesify.db python -m salesify.stdio

Approvals still happen over the HTTP API, so point both at the same SALESIFY_DB.
"""

import os

from .broker import Broker
from .db import connect, init_db
from .mcp_server import build_mcp


def main() -> None:
    conn = connect(os.environ.get("SALESIFY_DB", "salesify.db"))
    init_db(conn)
    build_mcp(conn, Broker(conn)).run("stdio")


if __name__ == "__main__":
    main()
