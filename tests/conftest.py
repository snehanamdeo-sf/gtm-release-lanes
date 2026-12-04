import pytest

from salesify.broker import Broker
from salesify.db import connect, init_db

AGENT = "agent:test"


@pytest.fixture
def broker():
    conn = connect(":memory:")
    init_db(conn)
    return Broker(conn)


@pytest.fixture
def opp(broker):
    def read(opp_id):
        return dict(broker.conn.execute("SELECT * FROM opportunities WHERE id = ?", (opp_id,)).fetchone())

    return read
