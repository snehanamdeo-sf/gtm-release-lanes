import json
from pathlib import Path

from evals.harness import Case, load_cases, run

SEED = Path(__file__).resolve().parents[1] / "seed"


def test_seed_set_loads_and_scores():
    cases = load_cases(SEED)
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


def _miss_case(case_id):
    # help text on a standard object is agentic, so labeling it ai_assisted makes every case a miss
    return {"id": case_id, "title": f"title-{case_id}", "rationale": f"why-{case_id}",
            "expected_lane": "ai_assisted",
            "files": [{"path": "force-app/main/default/objects/Account/fields/R__c.field-meta.xml",
                       "change": "modified", "diff": "+<inlineHelpText>x</inlineHelpText>"}]}


def test_holdout_misses_are_hidden_unless_asked(tmp_path):
    from evals.harness import split_of
    ids = [f"H-{i:03d}" for i in range(40)]
    hold = [i for i in ids if split_of(i) == "holdout"]
    dev = [i for i in ids if split_of(i) == "dev"]
    assert hold and dev
    (tmp_path / "cases.yaml").write_text(json.dumps([_miss_case(i) for i in ids]))
    cases = load_cases(tmp_path)

    rep = run(cases)
    text, s = rep.markdown(), rep.summary()
    assert all(h not in text for h in hold) and all(h not in s["under_ids"] for h in hold)
    assert s["by_split"]["holdout"]["under"] == len(hold)
    assert s["hidden_holdout_ids"] == len(hold)
    assert f"{len(hold)} holdout misses not shown" in text
    assert dev[0] in text

    shown = run(cases, show_holdout=True)
    assert hold[0] in shown.markdown()


def test_failed_llm_reviews_are_counted(tmp_path):
    from classifier.llm import Opinion

    class Failing:
        def review(self, files, rules, policy, context=None):
            return Opinion(None, ["llm error: TimeoutError"], status="error")

    (tmp_path / "cases.yaml").write_text(json.dumps([_miss_case("F-1"), _miss_case("F-2")]))
    rep = run(load_cases(tmp_path), reviewer=Failing())
    assert rep.summary()["llm_failed"] == 2
    assert "| LLM reviews that failed (error, refusal, bad answer) | **2 (rules-only for these)** |" in rep.markdown()
