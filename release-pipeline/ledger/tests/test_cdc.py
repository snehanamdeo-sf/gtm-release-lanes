import io
import json
from pathlib import Path

import pytest

from release_ledger import cdc
from release_ledger.subscribe import replay

RP = Path(__file__).resolve().parents[2]
FIX = RP / "demos/bad-release/fixtures"
SCHEMA = json.loads((FIX / "schema.json").read_text())
FIELDS = cdc.schema_fields(SCHEMA)


def events(name):
    return [json.loads(line) for line in (FIX / name).read_text().splitlines() if line]


# ---- bitmaps --------------------------------------------------------------------

def test_bitmap_bit_i_is_schema_field_i():
    # bits 3 and 6 -> Status, Discount__c (schema order: header, Name, OpportunityId, Status, ...)
    assert cdc.decode_bitmap(["0x48"], FIELDS) == ["Status", "Discount__c"]


def test_nested_compound_bitmap():
    fields = [("ChangeEventHeader", None), ("Name", None),
              ("BillingAddress", ["Street", "City", "PostalCode"])]
    assert cdc.decode_bitmap(["0x2", "2-0x5"], fields) == [
        "Name", "BillingAddress.Street", "BillingAddress.PostalCode"]


def test_encode_is_inverse_of_decode():
    names = ["Status", "Discount__c", "LastModifiedDate"]
    assert cdc.decode_bitmap(cdc.encode_bitmap(names, FIELDS), FIELDS) == \
        sorted(names, key=[n for n, _ in FIELDS].index)


# ---- origin -----------------------------------------------------------------------

W = {"Quote.Discount__c"}


def test_written_field_riding_along_with_a_user_edit_is_automation():
    changed = {"Quote.Status", "Quote.Discount__c"}
    assert cdc.origin("Quote.Discount__c", changed, W, "") == "automation"
    assert cdc.origin("Quote.Status", changed, W, "") == "user"


def test_lone_edit_of_a_written_field_is_the_user():
    assert cdc.origin("Quote.Discount__c", {"Quote.Discount__c"}, W, "") == "user"


def test_client_id_marks_integration_unless_it_is_a_human_tool():
    o = "com/salesforce/api/rest/66.0;client=netsuite-sync"
    assert cdc.origin("Quote.Status", {"Quote.Status"}, W, o) == "integration"
    o = "com/salesforce/api/rest/66.0;client=sfdx toolbelt:7.200"
    assert cdc.origin("Quote.Status", {"Quote.Status"}, W, o) == "user"


# ---- rows -------------------------------------------------------------------------

def test_update_becomes_one_row_per_changed_field_minus_system_fields():
    rows = cdc.to_rows(events("events_501.jsonl")[0], SCHEMA, W)
    assert [(r["field"], r["new_value"], r["origin"]) for r in rows] == [
        ("Status", "In Review", "user"), ("Discount__c", "10", "automation")]
    assert rows[0]["changed_at"] == "2026-12-07T10:20:00Z"


def test_create_is_never_blamed_on_a_release():
    e = events("events_501.jsonl")[0]
    e["ChangeEventHeader"]["changeType"] = "CREATE"
    rows = cdc.to_rows(e, SCHEMA, W)
    assert rows and all(r["origin"] == "user" for r in rows)


def test_gap_event_is_raised_not_guessed():
    e = events("events_501.jsonl")[0]
    e["ChangeEventHeader"]["changeType"] = "GAP_UPDATE"
    with pytest.raises(cdc.GapEvent):
        cdc.to_rows(e, SCHEMA, W)


def test_values_match_snapshot_text():
    assert [cdc.norm(v) for v in (10.0, 12.5, True, None, "x")] == ["10", "12.5", "true", None, "x"]


def test_fixture_schema_is_valid_avro_and_round_trips():
    fastavro = pytest.importorskip("fastavro")
    parsed = fastavro.parse_schema(SCHEMA)
    for e in events("events_501.jsonl") + events("events_after_fix.jsonl"):
        buf = io.BytesIO()
        fastavro.schemaless_writer(buf, parsed, e)
        buf.seek(0)
        assert fastavro.schemaless_reader(buf, parsed) == e


def test_replay_reads_write_fields_from_deploys(tmp_path):
    (tmp_path / "deploys.json").write_text(json.dumps([
        {"release_id": "1", "deployed_at": "2026-12-07T11:00:00Z", "writes": ["Quote.Discount__c"]}]))
    # every 501 event is before release 1, so nothing can be automation
    replay(tmp_path, FIX / "events_501.jsonl", FIX / "schema.json")
    rows = [json.loads(x) for x in (tmp_path / "record_changes.jsonl").read_text().splitlines()]
    assert len(rows) == 7 and {r["origin"] for r in rows} == {"user"}


def test_snapshot_rows_skip_blanks_and_match_event_text():
    from release_ledger.snapshot import rows_from_records
    recs = [{"Id": "0Q0A", "Discount__c": 10.0, "Discount_Approved__c": False, "Status": None}]
    rows = list(rows_from_records(recs, "Quote", ["Discount__c", "Discount_Approved__c", "Status"],
                                  "2026-12-07T00:00:00Z"))
    assert [(r["field"], r["value"]) for r in rows] == [
        ("Discount__c", "10"), ("Discount_Approved__c", "false")]
