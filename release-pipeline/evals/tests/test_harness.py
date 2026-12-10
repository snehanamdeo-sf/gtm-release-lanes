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
