import shutil

import pytest

from release_ledger import queries as q
from release_ledger.__main__ import main
from release_ledger.store import DEFAULT_DATA, fingerprint_defs, load


@pytest.fixture
def conn():
    return load()


def keyed(rows):
    return {(r["record_id"], r["field"]): r for r in rows}


def test_user_edits_are_never_attributed(conn):
    e = conn.execute("SELECT * FROM record_changes WHERE event_id='e07'").fetchone()
    assert e["origin"] == "user"
    assert q.attribute(conn, e) is None


def test_change_goes_to_latest_release_that_writes_the_field(conn):
    e09 = conn.execute("SELECT * FROM record_changes WHERE event_id='e09'").fetchone()
    assert q.attribute(conn, e09) == "420"  # 418 also writes Discount__c, but 420 is later


def test_integration_change_on_unwritten_field_is_unattributed(conn):
    e06 = conn.execute("SELECT * FROM record_changes WHERE event_id='e06'").fetchone()
    assert q.attribute(conn, e06) is None


def test_what_changed_lists_records_with_before_values(conn):
    rows = keyed(q.what_changed(conn, "418"))
    assert set(rows) == {("Q1", "Discount__c"), ("Q2", "Discount__c"), ("Q4", "Discount__c")}
    # Q1's snapshot says 12, but a rep set 15 that morning: replay must win.
    assert rows[("Q1", "Discount__c")]["before"] == "15"
    assert rows[("Q4", "Discount__c")]["before"] == "25"


def test_release_with_no_logic_changes_no_records(conn):
    assert q.what_changed(conn, "417") == []


def test_fix_plan_flags_records_edited_after_the_release(conn):
    plan = keyed(q.fix_plan(conn, "418"))
    assert plan[("Q1", "Discount__c")]["action"] == "revert"
    assert plan[("Q1", "Discount__c")]["restore_to"] == "15"
    assert plan[("Q2", "Discount__c")]["action"] == "conflict"
    assert plan[("Q2", "Discount__c")]["current"] == "18"
    assert "rep.raj" in plan[("Q2", "Discount__c")]["reason"]


def test_silent_changes_catch_formula_moves_and_name_the_release(conn):
    rows = keyed(q.silent_changes(conn))
    assert set(rows) == {("Q1", "Total__c"), ("Q2", "Total__c"), ("Q4", "Total__c")}
    assert "418" in rows[("Q4", "Total__c")]["candidate_releases"]


def test_fingerprint_shows_spread_after_deploy(conn):
    rows = {r["metric"]: r for r in q.fingerprint(conn, "418", fingerprint_defs())}
    qt = rows["Quote total"]
    assert (qt["before"], qt["next_snapshot"], qt["latest"]) == (59550.0, 59750.0, 66150.0)
    assert qt["delta_to_latest"] == 6600.0


def test_unknown_release_raises(conn):
    with pytest.raises(KeyError):
        q.what_changed(conn, "999")


def test_cli_report_runs(capsys):
    assert main(["report", "418"]) == 0
    out = capsys.readouterr().out
    assert "conflict" in out and "Total__c" in out


def test_cli_unknown_release_exits_2(capsys):
    assert main(["what-changed", "999"]) == 2


def test_empty_feeds_load(tmp_path):
    for name in ("deploys.json", "fingerprints.json"):
        shutil.copy(DEFAULT_DATA / name, tmp_path / name)
    (tmp_path / "record_changes.jsonl").write_text("")
    (tmp_path / "snapshots.csv").write_text("taken_at,object,record_id,field,value\n")
    c = load(tmp_path)
    assert q.what_changed(c, "418") == []
    assert q.silent_changes(c) == []


def test_redelivered_events_load_once(tmp_path, capsys):
    import shutil
    from release_ledger import store
    data = tmp_path / "data"
    shutil.copytree(store.DEFAULT_DATA, data)
    lines = (data / "record_changes.jsonl").read_text().splitlines()
    clean = store.load(data).execute("SELECT COUNT(*) FROM record_changes").fetchone()[0]
    (data / "record_changes.jsonl").write_text("\n".join(lines + lines[:3]) + "\n")  # replay after a crash
    conn = store.load(data)
    assert conn.execute("SELECT COUNT(*) FROM record_changes").fetchone()[0] == clean
    assert "skipped 3 re-delivered" in capsys.readouterr().err


def test_conflicting_event_id_fails_loudly(tmp_path):
    import json
    import shutil
    import pytest
    from release_ledger import store
    data = tmp_path / "data"
    shutil.copytree(store.DEFAULT_DATA, data)
    lines = (data / "record_changes.jsonl").read_text().splitlines()
    bad = json.loads(lines[0])
    bad["new_value"] = "something else"
    (data / "record_changes.jsonl").write_text("\n".join(lines + [json.dumps(bad)]) + "\n")
    with pytest.raises(ValueError, match="different content"):
        store.load(data)
