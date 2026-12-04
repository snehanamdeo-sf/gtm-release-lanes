import json
from types import SimpleNamespace as NS

from classifier import classify, load_policy
from classifier.diff import file_change
from classifier.llm import ClaudeReviewer
from evals.harness import Case, load_cases, run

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


def test_seed_set_loads_and_scores():
    cases = load_cases("evals/seed")
    assert len(cases) >= 10
    s = run(cases).summary()
    assert s["under_rate"] <= 0.10  # known gap: SEED-011 (pricing logic hidden in custom metadata)


def test_also_acceptable_counts_as_correct(tmp_path):
    case = {"id": "X-1", "expected_lane": "agentic", "also_acceptable": ["human_in_the_loop"],
            "files": [{"path": "force-app/main/default/lwc/a/a.html", "change": "modified",
                       "diff": "+<p>Hi</p>"}]}
    (tmp_path / "cases.yaml").write_text(json.dumps([case]))  # JSON is valid YAML; list form
    rep = run(load_cases(tmp_path))
    assert rep.summary()["accuracy"] == 1.0


def test_jsonl_loads(tmp_path):
    c = Case(id="J-1", expected_lane="ai_assisted",
             files=[{"path": "force-app/main/default/profiles/Admin.profile-meta.xml", "change": "modified",
                     "diff": "+<userPermissions><name>ModifyAllData</name></userPermissions>"}])
    (tmp_path / "d.jsonl").write_text(c.model_dump_json() + "\n")
    assert run(load_cases(tmp_path / "d.jsonl")).summary()["under_rate"] == 0.0
