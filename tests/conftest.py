import pytest

from salesify.broker import Broker
from salesify.db import connect, init_db

AGENT = "agent:test"
# Pin the clock: policy rules compare close dates with "today", and the seed data
# is dated around December 2026. Without this the suite would rot as time passes.
FIXED_NOW = "2026-12-04T12:00:00+00:00"


@pytest.fixture
def broker():
    conn = connect(":memory:")
    init_db(conn)
    return Broker(conn, clock=lambda: FIXED_NOW)


@pytest.fixture
def opp(broker):
    def read(opp_id):
        return dict(broker.conn.execute("SELECT * FROM opportunities WHERE id = ?", (opp_id,)).fetchone())

    return read
