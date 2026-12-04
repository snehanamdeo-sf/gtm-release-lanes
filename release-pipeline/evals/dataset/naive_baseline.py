"""Naive baseline: a lane picked from file paths and diff size alone.

This is the "rules without semantics" floor. It is what a pipeline gets if it
routes on metadata type and object name and never reads what the change does.
The dataset records its answer as `naive_lane` so a real classifier can be
scored against it. Cases tagged `naive_under_classifies` are the ones this
baseline routes to a less strict lane than the label.

Rules, applied to every file in the change; the strictest file wins:
  1. ai_assisted if the path is a permission set, profile, sharing rule,
     destructive manifest, or sits under a financial object folder, or is an
     Apex class or trigger whose name mentions money words.
  2. agentic if the path is a test class, custom labels, a report, a list
     view, LWC html/css, or a field change whose only changed XML element
     is inlineHelpText.
  3. human_in_the_loop otherwise.
Then, if more than 300 lines changed in total, bump one lane stricter.
"""
import re

LANES = ["agentic", "human_in_the_loop", "ai_assisted"]

FINANCIAL_OBJECTS = (
    "Opportunity", "OpportunityLineItem", "Quote", "QuoteLineItem", "Order",
    "OrderItem", "Contract", "Invoice__c", "Revenue_Schedule__c",
    "Billing_Account__c", "Commission__c",
)
MONEY_WORDS = re.compile(
    r"(Quote|Price|Pricing|Billing|Invoice|Revenue|Order|Contract|Discount|Commission|Tax)",
)
STRICT_PATH = re.compile(
    r"(/permissionsets/|/permissionsetgroups/|/profiles/|/sharingRules/|destructiveChanges[^/]*\.xml$)"
)


def _is_financial_object_path(path):
    m = re.search(r"/objects/([^/]+)/", path)
    if not m:
        return False
    obj = m.group(1)
    return obj in FINANCIAL_OBJECTS or obj.startswith("SBQQ__")


def _changed_lines(diff):
    return [l for l in diff.splitlines()
            if (l.startswith("+") or l.startswith("-"))
            and not l.startswith("+++") and not l.startswith("---")]


def _file_lane(f):
    path, diff = f["path"], f["diff"]
    name = path.rsplit("/", 1)[-1]
    if STRICT_PATH.search(path) or _is_financial_object_path(path):
        return "ai_assisted"
    if re.search(r"/(classes|triggers)/", path) and MONEY_WORDS.search(name) \
            and not re.search(r"Test\.cls", name):
        return "ai_assisted"
    if re.search(r"Tests?\.cls(-meta\.xml)?$", name):
        return "agentic"
    if re.search(r"/(labels|reports)/", path) or "/listViews/" in path:
        return "agentic"
    if re.search(r"/lwc/.+\.(html|css)$", path):
        return "agentic"
    if path.endswith(".field-meta.xml"):
        changed = _changed_lines(diff)
        if changed and all("inlineHelpText" in l for l in changed):
            return "agentic"
    return "human_in_the_loop"


def naive_lane(case):
    lane = max((_file_lane(f) for f in case["files"]), key=LANES.index)
    total = sum(len(_changed_lines(f["diff"])) for f in case["files"])
    if total > 300:
        lane = LANES[min(LANES.index(lane) + 1, 2)]
    return lane
