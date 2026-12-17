"""lane-at-ref.sh judges a change with the TRUSTED ref's rules, so a change cannot loosen its own gate.

Each test builds a throwaway git repo holding this checkout's classifier/ and policy/ as "main",
then a branch that edits the policy the way a self-serving PR would.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent.parent  # release-pipeline/classifier
RP = HERE.parent  # release-pipeline
SCRIPT = "release-pipeline/classifier/lane-at-ref.sh"
FIELD = "release-pipeline/apps/salesforce-org/force-app/main/default/objects/Account/fields/Tier__c.field-meta.xml"

pytestmark = pytest.mark.skipif(shutil.which("git") is None or shutil.which("bash") is None,
                                reason="needs git and bash")


def git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env=env).stdout


def lane_at_ref(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", SCRIPT, *args], cwd=repo, capture_output=True, text=True)


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    for unit in ("classifier", "policy"):
        shutil.copytree(RP / unit, r / "release-pipeline" / unit,
                        ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", ".pytest_cache"))
    git(r, "init", "-q", "-b", "main")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "main")
    return r


def _loosen_policy(repo: Path) -> None:
    """What a self-serving PR would do: every unmatched file, and the pipeline itself, become agentic."""
    lanes = repo / "release-pipeline/policy/lanes.yaml"
    lanes.write_text(lanes.read_text().replace("unmatched_lane: human_in_the_loop", "unmatched_lane: agentic"))
    cat = repo / "release-pipeline/policy/change_catalog.yaml"
    text = cat.read_text()
    marker = "  - id: pipeline_self_change\n    lane: ai_assisted"
    assert marker in text, "policy layout changed; update this test"
    cat.write_text(text.replace(marker, "  - id: pipeline_self_change\n    lane: agentic"))


def test_pr_that_loosens_policy_is_judged_by_base_rules(repo: Path) -> None:
    git(repo, "checkout", "-qb", "pr")
    _loosen_policy(repo)
    git(repo, "commit", "-qam", "loosen")

    base = lane_at_ref(repo, "--trusted", "main", "--from", "main...pr")
    assert base.returncode == 0, base.stderr
    assert json.loads(base.stdout)["lane"] == "ai_assisted"

    # The same diff judged by the PR's own rules shows what the trusted ref prevents.
    own = lane_at_ref(repo, "--trusted", "pr", "--from", "main...pr")
    assert own.returncode == 0, own.stderr
    assert json.loads(own.stdout)["lane"] == "agentic"


def test_claimed_lane_looser_than_classifier_exits_3(repo: Path) -> None:
    git(repo, "checkout", "-qb", "pr")
    _loosen_policy(repo)
    git(repo, "commit", "-qam", "loosen")
    r = lane_at_ref(repo, "--trusted", "main", "--from", "main...pr", "--claimed", "human_in_the_loop")
    assert r.returncode == 3
    assert "looser" in r.stderr
    ok = lane_at_ref(repo, "--trusted", "main", "--from", "main...pr", "--claimed", "ai_assisted")
    assert ok.returncode == 0, ok.stderr


def test_working_tree_and_pathspec(repo: Path) -> None:
    """Without --to the working tree is judged; a pathspec limits what counts (deploy.sh uses force-app)."""
    field = repo / FIELD
    field.parent.mkdir(parents=True)
    field.write_text("<CustomField><fullName>Tier__c</fullName><type>Text</type></CustomField>\n")
    git(repo, "add", "-N", FIELD)  # intent-to-add: new files show in `git diff`
    r = lane_at_ref(repo, "--trusted", "main", "--from", "main", "--",
                    "release-pipeline/apps/salesforce-org/force-app")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert [f["path"] for f in out["files"]] == [FIELD]


def test_unknown_claimed_lane_and_bad_ref_fail(repo: Path) -> None:
    assert lane_at_ref(repo, "--trusted", "main", "--from", "main", "--claimed", "yolo").returncode not in (0, 3)
    assert lane_at_ref(repo, "--trusted", "nope", "--from", "main").returncode not in (0, 3)


def test_attributes_cannot_hide_content(repo: Path) -> None:
    """`*.cls -diff` would turn the diff into "Binary files differ" and hide Database.query from the guards."""
    (repo / ".git/info/attributes").write_text("*.cls -diff\n")
    cls = repo / "release-pipeline/apps/salesforce-org/force-app/main/default/classes/Q.cls"
    cls.parent.mkdir(parents=True)
    cls.write_text("public class Q { static void f(String s) { Database.query(s); } }\n")
    git(repo, "add", "-N", str(cls.relative_to(repo)))
    r = lane_at_ref(repo, "--trusted", "main", "--from", "main")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["lane"] == "ai_assisted"


def test_user_diff_config_cannot_change_the_evidence(repo: Path) -> None:
    """diff.mnemonicPrefix would print i/ w/ prefixes the parser misreads; the script pins a/ b/."""
    git(repo, "config", "diff.mnemonicPrefix", "true")
    git(repo, "config", "diff.noprefix", "true")
    lanes = repo / "release-pipeline/policy/lanes.yaml"
    lanes.write_text(lanes.read_text() + "\n# touch\n")
    r = lane_at_ref(repo, "--trusted", "main", "--from", "main")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert [f["path"] for f in out["files"]] == ["release-pipeline/policy/lanes.yaml"]
    assert out["lane"] == "ai_assisted"
