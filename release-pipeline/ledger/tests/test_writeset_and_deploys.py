import json
from pathlib import Path

import pytest
from release_ledger.record_deploy import record
from release_ledger.store import load
from release_ledger.writeset import apex_writes, is_test, source_writes

FORCE_APP = Path(__file__).resolve().parents[2] / "apps" / "salesforce-org" / "force-app"


def test_reads_the_real_discount_policy():
    classes = FORCE_APP / "main/default/classes"
    assert source_writes(classes.glob("*.cls")) == ["Quote.Discount__c"]  # test class skipped


@pytest.mark.parametrize("src", [
    "// see @isTest helpers\npublic class QuotePolicy { void go(Quote q){ q.Discount__c = 10; } }",
    "/* @isTest\n private class Fake */\npublic class QuotePolicy {}",
    "public class QuotePolicy { String s = '@isTest private class X'; }",
    "// don't @isTest here\npublic class QuotePolicy { String s = 'it''s'; }",
])
def test_istest_in_comment_or_string_is_not_a_test(src):
    assert is_test(src) is False  # else the class is skipped and its writes go unrecorded


@pytest.mark.parametrize("src", [
    "@isTest\nprivate class QuotePolicyTest {}",
    "@IsTest(SeeAllData=false) public with sharing class QuotePolicyTest {}",
])
def test_real_test_class_is_a_test(src):
    assert is_test(src) is True


def test_assignment_patterns():
    src = """
      // q.Ignored__c = 1;
      for (Quote q : quotes) { q.Discount__c = 5; if (q.Status == 'x') {} q.Total__c += 1; }
      Opportunity o = new Opportunity(StageName = 'Won', Amount = 3);
      o.NextStep = 'call';
      String s = 'q.InString__c = 2';
      Account a; a.Name != null;
    """
    assert apex_writes(src) == {
        "Quote.Discount__c", "Quote.Total__c", "Opportunity.StageName",
        "Opportunity.Amount", "Opportunity.NextStep",
    }


def test_record_deploy_tracks_changed_files_and_writes(tmp_path):
    src = tmp_path / "force-app"
    cls = src / "main/default/classes"
    cls.mkdir(parents=True)
    (cls / "Policy.cls").write_text("for (Quote q : qs) { q.Discount__c = 10; }")
    (cls / "Help.cls").write_text("public class Help {}")
    data = tmp_path / "live"

    first = record(data, "500", "aaa", "human_in_the_loop", "first", src, "2026-12-01T00:00:00Z")
    assert len(first["components"]) == 2 and first["writes"] == ["Quote.Discount__c"]

    (cls / "Help.cls").write_text("public class Help { /* v2 */ }")
    second = record(data, "501", "bbb", "agentic", "help only", src, "2026-12-02T00:00:00Z")
    assert second["components"] == ["force-app/main/default/classes/Help.cls"]
    assert second["writes"] == []

    conn = load(data)  # live folder loads like the mock one
    assert [r[0] for r in conn.execute("SELECT release_id FROM deploys ORDER BY 1")] == ["500", "501"]
