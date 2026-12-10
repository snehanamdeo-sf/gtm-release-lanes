import subprocess
from pathlib import Path

RP = Path(__file__).resolve().parents[2]


# ---- the whole demo ---------------------------------------------------------------

def test_offline_demo_lists_exactly_the_records_the_bad_release_changed():
    out = subprocess.run(["bash", str(RP / "demos/bad-release/run_offline.sh")],
                         check=True, capture_output=True, text=True).stdout
    report = out.split("what did release 501 change?")[1]
    changed = report.split("Records this release changed")[1].split("Fix plan")[0]
    assert [line.split()[1] for line in changed.splitlines() if line.startswith("  Quote")] == \
        ["Q1", "Q4", "Q2"]           # Q3 was edited too, but its discount never moved
    plan = report.split("Fix plan")[1].split("Business fingerprints")[0]
    actions = {line.split()[2]: line.split()[0] for line in plan.splitlines()
               if line.startswith(("  revert", "  conflict"))}
    assert actions == {"Q1": "revert", "Q4": "revert", "Q2": "conflict"}
