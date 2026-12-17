"""A failed --llm review must be visible in the output, not read like an agreeing one."""

import json

import pytest

import classifier.llm as llm_mod
from classifier import classify, load_policy
from classifier.__main__ import main
from classifier.diff import file_change
from classifier.llm import Opinion, StaticReviewer

P = load_policy()
HELP = file_change("force-app/main/default/objects/Account/fields/R__c.field-meta.xml", "modified",
                   "+<inlineHelpText>x</inlineHelpText>")
DIFF = """diff --git a/force-app/main/default/objects/Account/fields/R__c.field-meta.xml b/force-app/main/default/objects/Account/fields/R__c.field-meta.xml
--- a/force-app/main/default/objects/Account/fields/R__c.field-meta.xml
+++ b/force-app/main/default/objects/Account/fields/R__c.field-meta.xml
@@ -1 +1 @@
-<inlineHelpText>a</inlineHelpText>
+<inlineHelpText>b</inlineHelpText>
"""


class Failing:
    def __init__(self, status="error"):
        self.status = status

    def review(self, files, rules, policy, context=None):
        return Opinion(None, [f"llm {self.status}"], status=self.status)


@pytest.mark.parametrize("status", ["error", "refusal", "unparseable", "bad_lane"])
def test_failed_review_is_flagged(status):
    r = classify([HELP], P, reviewer=Failing(status))
    assert r.lane == "agentic" and r.llm_failed and r.llm_status == status
    assert r.to_dict()["llm_failed"] is True


def test_no_reviewer_is_not_a_failure():
    r = classify([HELP], P)
    assert r.llm_status is None and not r.llm_failed


def test_ok_review_is_not_a_failure():
    r = classify([HELP], P, reviewer=StaticReviewer("agentic"))
    assert r.llm_status == "ok" and not r.llm_failed


def test_reviewer_without_a_lane_counts_as_failed():
    r = classify([HELP], P, reviewer=StaticReviewer(None))
    assert r.llm_failed


@pytest.fixture
def failing_cli(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_mod, "ClaudeReviewer", lambda: Failing("error"))
    p = tmp_path / "d.diff"
    p.write_text(DIFF)
    return str(p)


def test_cli_text_output_warns(failing_cli, capsys):
    assert main([failing_cli, "--llm"]) == 0
    out = capsys.readouterr().out
    assert "WARNING: --llm review failed (error)" in out


def test_cli_json_output_flags(failing_cli, capsys):
    main([failing_cli, "--llm", "--json"])
    d = json.loads(capsys.readouterr().out)
    assert d["llm_failed"] is True and d["llm_status"] == "error" and d["lane"] == "agentic"
