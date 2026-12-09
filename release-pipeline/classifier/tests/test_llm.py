import json
from types import SimpleNamespace as NS

from classifier import classify, load_policy
from classifier.diff import file_change
from classifier.llm import ClaudeReviewer

P = load_policy()
HELP = file_change("force-app/main/default/objects/Account/fields/R__c.field-meta.xml", "modified",
                   "+<inlineHelpText>x</inlineHelpText>")


def reviewer_with(create):
    r = ClaudeReviewer.__new__(ClaudeReviewer)  # skip real client
    r.model, r.effort = "claude-opus-5-5", "low"
    r.client = NS(beta=NS(messages=NS(create=create)))
    return r


def test_claude_reviewer_escalates_on_valid_json():
    resp = NS(stop_reason="end_turn",
              content=[NS(type="text", text=json.dumps({"lane": "ai_assisted", "reasons": ["r"]}))])
    out = classify([HELP], P, reviewer=reviewer_with(lambda **kw: resp))
    assert out.lane == "ai_assisted" and out.escalated_by_llm


def test_claude_reviewer_error_keeps_rules_lane():
    def boom(**kw):
        raise TimeoutError
    assert classify([HELP], P, reviewer=reviewer_with(boom)).lane == "agentic"


def test_claude_reviewer_refusal_keeps_rules_lane():
    resp = NS(stop_reason="refusal", content=[])
    assert classify([HELP], P, reviewer=reviewer_with(lambda **kw: resp)).lane == "agentic"
