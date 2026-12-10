"""Regression tests for fail-open bugs found in the 2026-12-09 review.

Each test is a change that used to reach a looser lane than it should.
"""

import pytest

from classifier import classify, load_policy
from classifier.diff import file_change, parse_git_diff

P = load_policy()
F = "force-app/main/default"

LABEL = f"""diff --git a/{F}/labels/CustomLabels.labels-meta.xml b/{F}/labels/CustomLabels.labels-meta.xml
index 1..2 100644
--- a/{F}/labels/CustomLabels.labels-meta.xml
+++ b/{F}/labels/CustomLabels.labels-meta.xml
@@ -3 +3 @@
-    <value>Hello</value>
+    <value>Hi</value>
"""

# git appends a TAB to ---/+++ lines when the path has a space
LAYOUT = f"""diff --git a/{F}/layouts/Quote-Quote Layout.layout-meta.xml b/{F}/layouts/Quote-Quote Layout.layout-meta.xml
index 1..2 100644
--- a/{F}/layouts/Quote-Quote Layout.layout-meta.xml\t
+++ b/{F}/layouts/Quote-Quote Layout.layout-meta.xml\t
@@ -2 +2 @@
-<label>Pricing</label>
+<label>Discount approval</label>
"""

# git quotes non-ASCII paths with octal escapes
QUOTED = f"""diff --git "a/{F}/classes/Caf\\303\\251.cls" "b/{F}/classes/Caf\\303\\251.cls"
index 1..2 100644
--- "a/{F}/classes/Caf\\303\\251.cls"
+++ "b/{F}/classes/Caf\\303\\251.cls"
@@ -1 +1 @@
-public class Café {{}}
+public class Café {{ void d(){{ delete [SELECT Id FROM Opportunity]; }} }}
"""

RENAME = f"""diff --git a/{F}/layouts/Quote-Quote Layout.layout-meta.xml b/{F}/layouts/Quote-Quote Layout v2.layout-meta.xml
similarity index 100%
rename from {F}/layouts/Quote-Quote Layout.layout-meta.xml
rename to {F}/layouts/Quote-Quote Layout v2.layout-meta.xml
"""

BINARY = f"""diff --git a/{F}/staticresources/Logo Big.png b/{F}/staticresources/Logo Big.png
index 1..2 100644
Binary files a/{F}/staticresources/Logo Big.png and b/{F}/staticresources/Logo Big.png differ
"""


def test_path_with_space_is_kept():
    files = parse_git_diff(LABEL + LAYOUT)
    assert [f.path for f in files][1] == f"{F}/layouts/Quote-Quote Layout.layout-meta.xml"
    assert classify(parse_git_diff(LABEL), P).lane == "agentic"
    assert classify(files, P).lane != "agentic"  # the layout now counts


def test_quoted_non_ascii_path_is_unquoted():
    [f] = parse_git_diff(QUOTED)
    assert f.path == f"{F}/classes/Café.cls"
    assert classify([f], P).lane == "ai_assisted"  # touches Opportunity


def test_rename_with_space_keeps_both_paths():
    [f] = parse_git_diff(RENAME)
    assert f.path.endswith("Quote-Quote Layout v2.layout-meta.xml")
    assert f.renamed_from.endswith("Quote-Quote Layout.layout-meta.xml")
    assert f.change == "modified"


def test_binary_file_with_space_read_from_header():
    [f] = parse_git_diff(BINARY)
    assert f.path == f"{F}/staticresources/Logo Big.png"


@pytest.mark.parametrize("text", [
    'diff --git weird header\n--- x\n',                          # no a/ b/ paths at all
    'diff --git a/x b/y z\nold mode 100644\nnew mode 100755\n',   # ambiguous header, no ---/+++
    'this is not a diff\n',                                       # wrong input entirely
])
def test_unreadable_chunk_fails_closed(text):
    files = parse_git_diff(text)
    assert len(files) == 1 and files[0].unparsed
    assert classify(files, P).lane == "ai_assisted"


def test_unreadable_chunk_does_not_hide_behind_agentic_file():
    files = parse_git_diff(LABEL + "diff --git ???\n+anything\n")
    assert classify(files, P).lane == "ai_assisted"


def test_empty_diff_unchanged():
    assert parse_git_diff("") == []


# ---- test class detection -------------------------------------------------------------

def new_class(name, body):
    return file_change(f"{F}/classes/{name}.cls", "added", "\n".join("+" + x for x in body.splitlines()))


@pytest.mark.parametrize("name,body", [
    ("AccountLatest", "public class AccountLatest {\n  void run(){ for(Account a:[SELECT Id FROM Account]){ a.AnnualRevenue=0; } }\n}"),
    ("LeadCleanup", "// @isTest coverage lives elsewhere\npublic class LeadCleanup {\n  void run(){ delete leads; }\n}"),
    ("QuoteSyncLatest", "public class QuoteSyncLatest { void go(){ for(Quote q:[SELECT Id FROM Quote]){ q.Discount=50; } } }"),
    ("OrderHelper", "public class OrderHelper { String s='@isTest testMethod'; void go(){ update [SELECT Id FROM Order]; } }"),
    ("BlockHelper", "/* @isTest\n private class Fake */\npublic class BlockHelper { void go(){ update [SELECT Id FROM Order]; } }"),
])
def test_production_class_is_not_a_test(name, body):
    r = classify([new_class(name, body)], P)
    assert r.lane != "agentic", r.reasons
    assert r.rules.files[0].component.is_test is False


@pytest.mark.parametrize("decl", [
    "@isTest\nprivate class AccountServiceTest {",
    "@IsTest(SeeAllData=false)\npublic with sharing class AccountServiceTest {",
    "@isTest private class AccountServiceTest {",
])
def test_real_test_class_still_agentic(decl):
    body = decl + "\n  @isTest static void t(){ System.assert(true); }\n}"
    meta = file_change(f"{F}/classes/AccountServiceTest.cls-meta.xml", "added",
                       "+<ApexClass><apiVersion>62.0</apiVersion><status>Active</status></ApexClass>")
    assert classify([new_class("AccountServiceTest", body), meta], P).lane == "agentic"


def test_meta_xml_alone_is_not_a_test():
    meta = file_change(f"{F}/classes/FooTest.cls-meta.xml", "added", "+<ApexClass/>")
    assert classify([meta], P).lane != "agentic"


def test_removing_istest_is_not_a_test():
    f = file_change(f"{F}/classes/Foo.cls", "modified",
                    "-@isTest\n-private class Foo {\n+public class Foo {\n+ void go(){ update [SELECT Id FROM Quote]; }")
    assert classify([f], P).lane == "ai_assisted"


def test_modified_test_still_escalates_on_removed_asserts():
    f = file_change(f"{F}/classes/CaseServiceTest.cls", "modified",
                    "-        System.assertEquals(1, n);\n+        // fine")
    r = classify([f], P)
    assert any("removed_assertions" in e for e in r.rules.escalations)


# ---- the pipeline's own controls -------------------------------------------------------

@pytest.mark.parametrize("path", [
    "release-pipeline/classifier/rules.py",
    "release-pipeline/classifier/engine.py",
    "release-pipeline/evals/dataset/cases/apex.yaml",
    "release-pipeline/evals/harness.py",
    "release-pipeline/apps/salesforce-org/scripts/deploy.sh",
    "release-pipeline/policy/lanes.yaml",
    ".github/workflows/release-pipeline-classifier.yml",
])
def test_control_paths_are_strictest(path):
    assert classify([file_change(path, "modified", "+x")], P).lane == "ai_assisted", path


def test_moving_a_file_out_of_controls_is_strictest():
    [f] = parse_git_diff("diff --git a/release-pipeline/classifier/rules.py b/tmp/rules.py\n"
                         "similarity index 100%\nrename from release-pipeline/classifier/rules.py\n"
                         "rename to tmp/rules.py\n")
    assert classify([f], P).lane == "ai_assisted"


# ---- policy location -------------------------------------------------------------------

def test_policy_dir_from_env(tmp_path, monkeypatch):
    import shutil
    from classifier.policy import POLICY_DIR, POLICY_ENV, load_policy as lp
    shutil.copytree(POLICY_DIR, tmp_path / "pol")
    monkeypatch.setenv(POLICY_ENV, str(tmp_path / "pol"))
    assert lp().lane_ids == P.lane_ids


def test_missing_policy_says_how_to_fix(tmp_path, monkeypatch):
    from classifier.policy import POLICY_ENV, load_policy as lp
    monkeypatch.setenv(POLICY_ENV, str(tmp_path))
    with pytest.raises(FileNotFoundError, match=POLICY_ENV):
        lp()


def test_flow_keeps_other_objects_it_writes():
    f = file_change(f"{F}/flows/Account_Sync.flow-meta.xml", "modified",
                    "+<object>Account</object>\n+<object>Opportunity</object>")
    comp = classify([f], P).rules.files[0].component
    assert comp.also_touches == ["Opportunity"] and comp.looks_like_test is False
