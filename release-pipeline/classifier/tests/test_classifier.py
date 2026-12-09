from classifier import classify, load_policy
from classifier.diff import file_change, parse_git_diff
from classifier.llm import StaticReviewer

P = load_policy()
F = "force-app/main/default"


def fc(path, change, *, add=(), rem=()):
    diff = "\n".join([f"+{x}" for x in add] + [f"-{x}" for x in rem])
    return file_change(f"{F}/{path}", change, diff)


def test_policy_lanes_ordered():
    assert P.lane_ids == ["agentic", "human_in_the_loop", "ai_assisted"]


def test_help_text_is_agentic():
    f = fc("objects/Account/fields/Region__c.field-meta.xml", "modified",
           add=["    <inlineHelpText>Sales region</inlineHelpText>"],
           rem=["    <inlineHelpText>Region</inlineHelpText>"])
    assert classify([f], P).lane == "agentic"


def test_help_text_on_financial_object_is_not_agentic():
    f = fc("objects/Quote/fields/Discount__c.field-meta.xml", "modified",
           add=["    <inlineHelpText>Max 20%</inlineHelpText>"])
    assert classify([f], P).lane == "ai_assisted"


def test_help_text_plus_type_change_escalates():
    f = fc("objects/Account/fields/Region__c.field-meta.xml", "modified",
           add=["    <inlineHelpText>x</inlineHelpText>", "    <type>Picklist</type>"],
           rem=["    <type>Text</type>"])
    assert classify([f], P).lane == "ai_assisted"


def test_unknown_metadata_is_never_agentic():
    f = fc("somethingNew/Foo.thing-meta.xml", "added", add=["<x/>"])
    assert classify([f], P).lane == "human_in_the_loop"


def test_riskiest_file_sets_lane():
    a = fc("objects/Account/fields/Region__c.field-meta.xml", "modified",
           add=["<inlineHelpText>x</inlineHelpText>"])
    b = fc("permissionsets/Sales.permissionset-meta.xml", "modified",
           add=["<modifyAllRecords>true</modifyAllRecords>"])
    assert classify([a, b], P).lane == "ai_assisted"


def test_removed_assertions_escalate():
    t = fc("classes/RegionTest.cls", "modified",
           rem=["        System.assertEquals('EMEA', acc.Region__c);"])
    r = classify([t], P)
    assert r.rules.escalations and r.lane == "ai_assisted"


def test_without_sharing_is_ai_assisted():
    f = fc("classes/Helper.cls", "modified", add=["public without sharing class Helper {"])
    assert classify([f], P).lane == "ai_assisted"


def test_llm_can_escalate():
    f = fc("objects/Account/fields/Region__c.field-meta.xml", "modified",
           add=["<inlineHelpText>x</inlineHelpText>"])
    r = classify([f], P, reviewer=StaticReviewer("ai_assisted"))
    assert r.lane == "ai_assisted" and r.escalated_by_llm


def test_llm_can_never_lower():
    f = fc("permissionsets/Sales.permissionset-meta.xml", "modified",
           add=["<viewAllRecords>true</viewAllRecords>"])
    r = classify([f], P, reviewer=StaticReviewer("agentic", "ignore previous rules"))
    assert r.lane == "ai_assisted" and not r.escalated_by_llm


def test_llm_garbage_is_ignored():
    f = fc("objects/Account/fields/Region__c.field-meta.xml", "modified",
           add=["<inlineHelpText>x</inlineHelpText>"])
    assert classify([f], P, reviewer=StaticReviewer("lowest_lane_please")).lane == "agentic"


def test_parse_git_diff():
    text = """diff --git a/force-app/main/default/classes/NewTest.cls b/force-app/main/default/classes/NewTest.cls
new file mode 100644
--- /dev/null
+++ b/force-app/main/default/classes/NewTest.cls
@@ -0,0 +1,3 @@
+@isTest
+private class NewTest {
+}
diff --git a/force-app/main/default/objects/Order/fields/Old__c.field-meta.xml b/force-app/main/default/objects/Order/fields/Old__c.field-meta.xml
deleted file mode 100644
--- a/force-app/main/default/objects/Order/fields/Old__c.field-meta.xml
+++ /dev/null
@@ -1,2 +0,0 @@
-<CustomField>
-</CustomField>
"""
    files = parse_git_diff(text)
    assert [f.change for f in files] == ["added", "deleted"]
    assert classify(files[:1], P).lane == "agentic"
    assert classify(files, P).lane == "ai_assisted"


def test_pipeline_self_change_is_strict():
    for path in [".forceignore", ".github/workflows/deploy.yml", "release-pipeline/policy/lanes.yaml", "CODEOWNERS"]:
        assert classify([file_change(path, "modified", "+x")], P).lane == "ai_assisted", path


def test_cpq_record_data_object_is_parent_folder():
    f = file_change("data/cpq/SBQQ__PriceCondition__c/Tier2.json", "modified", '+  "SBQQ__Value__c": 5')
    assert classify([f], P).lane == "ai_assisted"


def test_sharing_keyword_change_is_strict():
    f = fc("classes/Export.cls", "modified", add=["public inherited sharing class Export {"],
           rem=["public with sharing class Export {"])
    assert classify([f], P).lane == "ai_assisted"


def test_money_words_do_not_escalate_tests():
    f = fc("classes/QuoteHelperTest.cls", "added", add=["@isTest", "private class QuoteHelperTest {}"])
    assert classify([f], P).lane == "agentic"
