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


# ---- 2026-12-17 backlog batch A ---------------------------------------------------------

def _added_class(code):
    return file_change(f"{F}/classes/LeadCleanup.cls", "added", "\n".join("+" + x for x in code.splitlines()))


@pytest.mark.parametrize("code", [
    "public class LeadCleanup { void go(){ delete [SELECT Id FROM Lead]; } }",
    "public class LeadCleanup { void go(){ delete[SELECT Id FROM Lead]; } }",
    "public class LeadCleanup { void go(Lead a, Lead b){ merge a b; } }",
    "public class LeadCleanup { void go(Lead a, List<Lead> b){ merge a new List<Lead>(b); } }",
    "public class LeadCleanup { void go(Lead a, Lead b){ Database.merge(a, b); } }",
    "public class LeadCleanup { void go(Lead a, Lead b){ Database.merge(a, b, false); } }",
    "public class LeadCleanup { void go(List<Lead> l){ merge l[0] l[1]; } }",
    "public class LeadCleanup { void go(Lead a, Lead b){ merge a.Parent b; } }",
    "public class LeadCleanup { void go(Lead m, Lead a, Lead b){ merge m new List<Lead>{\n a, b }; } }",
    "public class LeadCleanup { void go(List<Lead> l){ merge l.get(0) l.get(1); } }",
])
def test_deletes_and_merges_are_data_deletes(code):
    r = classify([_added_class(code)], P)
    assert r.lane == "ai_assisted" and "data_delete" in r.rules.files[0].matched, r.reasons


@pytest.mark.parametrize("value", ["Records are deleted nightly", "Merge fields here", "Undelete is allowed"])
def test_delete_and_merge_words_in_copy_stay_agentic(value):
    f = file_change(f"{F}/labels/CustomLabels.labels-meta.xml", "modified",
                    f"-    <value>x</value>\n+    <value>{value}</value>")
    assert classify([f], P).lane == "agentic"


def test_delete_in_a_component_name_is_not_a_data_delete():
    f = file_change(f"{F}/lwc/deleteButton/deleteButton.html", "modified", "+<p>Hi</p>")
    assert "data_delete" not in classify([f], P).rules.files[0].matched


TRIG = f"{F}/triggers/QLITrigger.trigger"


def _trigger_edit(hunk_header_tail="", context=""):
    return (f"diff --git a/{TRIG} b/{TRIG}\nindex 1..2 100644\n--- a/{TRIG}\n+++ b/{TRIG}\n"
            f"@@ -3,2 +3,2 @@ {hunk_header_tail}\n{context}"
            "-    for (SObject r : Trigger.new) { r.put('X__c', 1); }\n"
            "+    for (SObject r : Trigger.new) { r.put('X__c', 0); }\n")


def test_trigger_object_read_from_hunk_header():
    [f] = parse_git_diff(_trigger_edit("trigger QLITrigger on QuoteLineItem (before update) {"))
    comp = classify([f], P).rules.files[0].component
    assert comp.object == "QuoteLineItem"
    assert classify([f], P).lane == "ai_assisted"


def test_trigger_object_read_from_context_line():
    [f] = parse_git_diff(_trigger_edit(context=" trigger QLITrigger on Lead (before update) {\n"))
    r = classify([f], P)
    assert r.rules.files[0].component.object == "Lead"
    assert r.lane == "human_in_the_loop"  # a standard object keeps its normal lane


def test_trigger_with_unknown_object_fails_closed():
    [f] = parse_git_diff(_trigger_edit())
    r = classify([f], P)
    assert r.rules.files[0].component.object_unknown
    assert r.lane == "ai_assisted" and "trigger_object_unknown" in r.rules.files[0].matched


@pytest.mark.parametrize("decoy", [" // this trigger fires on update\n",
                                   " String s = 'trigger x on Contact (';\n"])
def test_trigger_object_not_read_from_comment_or_string(decoy):
    [f] = parse_git_diff(_trigger_edit(context=decoy))
    r = classify([f], P)
    assert r.rules.files[0].component.object_unknown and r.lane == "ai_assisted"


def test_comment_in_added_line_does_not_hide_removed_header():
    f = file_change(TRIG, "modified", "-trigger T on Asset (before update) {\n"
                    "+trigger T on Lead (before update) { /* moved\n  here */")
    assert set(classify([f], P).rules.files[0].component.objects) == {"Lead", "Asset"}


@pytest.mark.parametrize("obj", ["quote", "ASSET", "sbqq__quote__c"])
def test_object_tier_ignores_case(obj):
    assert P.tier_of(obj) == "financial"


def test_trigger_moved_to_another_object_counts_both():
    f = file_change(TRIG, "modified", "-trigger T on Lead (before update) {\n+trigger T on Quote (before update) {")
    comp = classify([f], P).rules.files[0].component
    assert set(comp.objects) == {"Lead", "Quote"}


POL = "release-pipeline/policy/lanes.yaml"
CLS = f"{F}/classes/Foo.cls"


def test_combined_diff_after_git_section_is_its_own_file():
    text = (f"diff --git a/{CLS} b/{CLS}\n--- a/{CLS}\n+++ b/{CLS}\n@@ -1 +1 @@\n-x\n+y\n"
            f"diff --cc {POL}\nindex 1,2..3\n--- a/{POL}\n+++ b/{POL}\n"
            "@@@ -1,1 -1,1 +1,1 @@@\n- x\n -y\n++z\n")
    files = parse_git_diff(text)
    assert [f.path for f in files] == [CLS, POL]
    assert files[0].added == ["y"] and files[0].removed == ["x"]  # the --cc lines stay out of Foo.cls
    assert files[1].added == ["z"] and files[1].removed == ["x", "y"]
    assert classify(files, P).lane == "ai_assisted"


@pytest.mark.parametrize("src,dst", [("i/", "w/"), ("c/", "w/"), ("c/", "i/"), ("o/", "w/"), ("w/", "i/"),
                                     ("1/", "2/"), ("", "")])
def test_mnemonic_and_no_prefix_paths(src, dst):
    text = f"diff --git {src}{POL} {dst}{POL}\n--- {src}{POL}\n+++ {dst}{POL}\n@@ -1 +1 @@\n-x\n+y\n"
    [f] = parse_git_diff(text)
    assert f.path == POL and not f.unparsed
    assert classify([f], P).lane == "ai_assisted"


def test_mnemonic_added_file_and_mode_change():
    added = f"diff --git i/{POL} w/{POL}\nnew file mode 100644\n--- /dev/null\n+++ w/{POL}\n@@ -0,0 +1 @@\n+x\n"
    [f] = parse_git_diff(added)
    assert (f.path, f.change) == (POL, "added")
    mode = f"diff --git c/{POL} w/{POL}\nold mode 100644\nnew mode 100755\n"
    [g] = parse_git_diff(mode)
    assert g.path == POL


def test_no_prefix_path_that_starts_with_a_is_kept():
    text = "diff --git a/x.cls a/x.cls\n--- a/x.cls\n+++ a/x.cls\n@@ -1 +1 @@\n-x\n+y\n"
    [f] = parse_git_diff(text)
    assert f.path == "a/x.cls"


@pytest.mark.parametrize("text", [
    f"diff --git a/{POL} b/{POL}\n--- a/{POL}\n+++ b/other.yaml\n@@ -1 +1 @@\n-x\n+y\n",  # ---/+++ disagree with header
    f"diff --git x/{POL} y/{POL}\n--- q/{POL}\n+++ r/{POL}\n@@ -1 +1 @@\n-x\n+y\n",     # unknown prefixes
    f"diff --git a/{POL} b/{POL}\nrename from {POL}\n",                                 # half a rename
    f"diff --git x/{POL} y/{POL}\n--- x/{POL}\n+++ y/{POL}\n@@ -1 +1 @@\n-x\n+y\n",     # custom prefixes
])
def test_unresolvable_paths_fail_closed(text):
    [f] = parse_git_diff(text)
    assert f.unparsed and classify([f], P).lane == "ai_assisted"


def test_control_path_under_unknown_prefix_is_still_a_control():
    f = file_change("src/" + POL, "modified", "+x")  # e.g. a custom --src-prefix that wasn't stripped
    assert classify([f], P).lane == "ai_assisted"


def test_removed_line_starting_with_dashes_is_kept():
    text = f"diff --git a/{CLS} b/{CLS}\n--- a/{CLS}\n+++ b/{CLS}\n@@ -1,2 +1 @@\n--- old\n-x\n+++y\n"
    [f] = parse_git_diff(text)
    assert f.removed == ["-- old", "x"] and f.added == ["++y"]


def test_hunks_before_first_section_fail_closed():
    text = f"@@ -1 +1 @@\n-a\n+b\ndiff --git a/{CLS} b/{CLS}\n--- a/{CLS}\n+++ b/{CLS}\n@@ -1 +1 @@\n-x\n+y\n"
    files = parse_git_diff(text)
    assert files[0].unparsed and classify(files, P).lane == "ai_assisted"


def test_commit_message_preamble_is_ignored():
    text = f"commit abc\n\n    fix\n---\n 1 file changed\n\n{LABEL}"
    files = parse_git_diff(text)
    assert len(files) == 1 and classify(files, P).lane == "agentic"
