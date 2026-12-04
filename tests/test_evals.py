"""The eval gates run in CI like any other test."""

from salesify import evals


def test_eval_gates_pass():
    policy, scenarios = evals.run()
    failing = [s for s in scenarios if not s["passed"]]
    misses = [r for r in policy["rows"] if r["verdict"] in ("UNDER", "error")]
    assert not misses, misses
    assert not failing, failing
