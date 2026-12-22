"""SFDX source path -> metadata component (type, object, name).

Salesforce source format puts the metadata type in the folder name:
  force-app/main/default/objects/Quote/fields/Discount__c.field-meta.xml
                         ^^^^^^^ ^^^^^ ^^^^^^ ^^^^^^^^^^^
                         folder  object child  name
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from classifier.diff import FileChange

# top-level folder -> metadata type
FOLDERS = {
    "classes": "ApexClass",
    "triggers": "ApexTrigger",
    "flows": "Flow",
    "layouts": "Layout",
    "flexipages": "FlexiPage",
    "lwc": "LightningComponentBundle",
    "aura": "AuraDefinitionBundle",
    "permissionsets": "PermissionSet",
    "permissionsetgroups": "PermissionSetGroup",
    "mutingpermissionsets": "MutingPermissionSet",
    "profiles": "Profile",
    "roles": "Role",
    "groups": "Group",
    "queues": "Queue",
    "sharingRules": "SharingRules",
    "reports": "Report",
    "dashboards": "Dashboard",
    "reportTypes": "ReportType",
    "labels": "CustomLabels",
    "customMetadata": "CustomMetadata",
    "staticresources": "StaticResource",
    "quickActions": "QuickAction",
    "namedCredentials": "NamedCredential",
    "externalCredentials": "ExternalCredential",
    "remoteSiteSettings": "RemoteSiteSetting",
    "connectedApps": "ConnectedApp",
    "externalServiceRegistrations": "ExternalService",
    "platformEventChannels": "PlatformEventChannel",
    "cspTrustedSites": "CspTrustedSite",
    "workflows": "WorkflowRule",
    "approvalProcesses": "ApprovalProcess",
    "duplicateRules": "DuplicateRule",
    "pages": "ApexPage",
    "components": "ApexComponent",
    "corsWhitelistOrigins": "CorsOrigin",
    # Agentforce / agent configuration
    "bots": "AgentConfig",
    "genAiPlugins": "AgentConfig",
    "genAiFunctions": "AgentConfig",
    "genAiPromptTemplates": "AgentConfig",
    "genAiPlannerBundles": "AgentConfig",
    "agents": "AgentConfig",
}

# objects/<Object>/<child folder>/... -> type
OBJECT_CHILDREN = {
    "fields": "CustomField",
    "validationRules": "ValidationRule",
    "listViews": "ListView",
    "recordTypes": "RecordType",
    "compactLayouts": "CompactLayout",
    "webLinks": "WebLink",
    "fieldSets": "FieldSet",
    "businessProcesses": "BusinessProcess",
}

PIPELINE_FILES = {".forceignore", "CODEOWNERS", "sfdx-project.json", "package.xml", ".gitattributes"}

# The pipeline's own controls. A change here can change what every other change is allowed to do,
# so it is classified as PipelineConfig (strictest lane). Paths are from the repo root.
CONTROL_PREFIXES = (
    ".github/",
    "release-pipeline/policy/",
    "release-pipeline/classifier/",
    "release-pipeline/evals/",
    "release-pipeline/apps/salesforce-org/scripts/",
)

# A test class is one whose declaration carries @isTest. Salesforce forbids non-test code from
# calling an @isTest class, so that annotation is a real guarantee; a name or a comment is not.
_TEST_CLASS_DECL = re.compile(
    r"@isTest\b(\s*\([^)]*\))?\s+((public|private|global|virtual|abstract|with|without|inherited|sharing)\s+)*class\s+\w+",
    re.I)
# Weaker signals: used only to make a change stricter (escalators), never to reach the agentic lane.
_TEST_HINT = re.compile(r"@isTest|\btestMethod\b", re.I)
_COMMENT_OR_STRING = re.compile(r"//[^\n]*|/\*.*?\*/|'(?:[^'\\\n]|\\.)*'", re.S)


def _is_control(path: str) -> bool:
    """A control path, from the repo root or under any leading folder (an unknown diff prefix)."""
    p = "/" + path.replace("\\", "/")
    return any("/" + c in p for c in CONTROL_PREFIXES)


def _code_only(lines: list[str]) -> str:
    """Apex source with comments and string literals blanked out."""
    return _COMMENT_OR_STRING.sub(" ", "\n".join(lines))


# The trigger declaration, at the start of a line: `trigger QLITrigger on QuoteLineItem (`.
# Anchored and run on code only, so a comment like "this trigger fires on update" can't name an object.
_TRIGGER_OBJECT = re.compile(r"^\s*trigger\s+\w+\s+on\s+(\w+)\s*\(", re.IGNORECASE | re.MULTILINE)
_FLOW_OBJECT = re.compile(r"<object>\s*([\w]+)\s*</object>")


@dataclass
class Component:
    type: str
    object: str | None
    name: str
    is_test: bool = False
    looks_like_test: bool = False  # weaker signal; may only raise a lane
    also_touches: list[str] = field(default_factory=list)  # other objects a flow or trigger touches
    object_unknown: bool = False  # a trigger whose object the diff doesn't show; fails closed

    @property
    def objects(self) -> list[str]:
        return [o for o in [self.object, *self.also_touches] if o]


def _strip_meta(name: str) -> str:
    name = re.sub(r"-meta\.xml$", "", name)
    return name.split(".")[0]


def component_for(fc: FileChange) -> Component:
    parts = fc.path.replace("\\", "/").split("/")
    base = parts[-1]

    if fc.unparsed:
        return Component("Unparsed", None, fc.path)

    if re.match(r"destructiveChanges(Pre|Post)?\.xml$", base):
        return Component("DestructiveChanges", None, base)

    # the pipeline's own controls: policy, owners, CI, what gets deployed at all
    paths = [fc.path] + ([fc.renamed_from] if fc.renamed_from else [])
    if any(p.split("/")[-1] in PIPELINE_FILES or _is_control(p) for p in paths):
        return Component("PipelineConfig", None, base)

    # anonymous Apex scripts run straight against an org
    if base.endswith(".apex"):
        return Component("AnonymousApex", None, base)

    # record data exports, e.g. data/cpq/SBQQ__PriceRule__c/rules.json (CPQ config as data)
    if "data" in parts and len(parts) - parts.index("data") >= 3:
        return Component("RecordData", parts[-2], base)

    if "objects" in parts:
        i = parts.index("objects")
        obj = parts[i + 1] if i + 1 < len(parts) else None
        if i + 2 < len(parts) - 1 and parts[i + 2] in OBJECT_CHILDREN:
            return Component(OBJECT_CHILDREN[parts[i + 2]], obj, _strip_meta(base))
        return Component("CustomObject", obj, obj or base)

    for p in parts:
        if p in FOLDERS:
            mtype = FOLDERS[p]
            name = _strip_meta(base)
            obj = None
            if mtype == "Layout":  # layouts/Quote-Quote Layout.layout-meta.xml
                obj = name.split("-")[0]
            elif mtype == "SharingRules":  # sharingRules/Opportunity.sharingRules-meta.xml
                obj = name
            elif mtype == "Flow":  # a flow can start on Account and update Opportunity
                found = list(dict.fromkeys(_FLOW_OBJECT.findall("\n".join(fc.changed_lines))))
                if not found:  # convention: flows are named <Object>_<Purpose>
                    found = [name.split("_")[0]]
                obj = found[0]
                return Component(mtype, obj, name, also_touches=found[1:])
            elif mtype == "ApexTrigger":
                # The `trigger X on Object` line may be outside the changed lines (a body edit).
                # Look in context lines too; git usually prints it after the hunk header.
                # Every object named counts, so a trigger moved from Account to Quote is Quote too.
                # Each stream is cleaned on its own: joined, a comment opened in an added line
                # could swallow a removed header.
                code = "\n".join(_code_only(lines) for lines in (fc.added, fc.removed, fc.context))
                found = list(dict.fromkeys(_TRIGGER_OBJECT.findall(code)))
                if not found:  # fail closed: an unknown object may be a financial one
                    return Component(mtype, None, name, object_unknown=True)
                return Component(mtype, found[0], name, also_touches=found[1:])
            # only the post-change text counts: removing @isTest must not keep the class a test
            is_test = mtype == "ApexClass" and bool(_TEST_CLASS_DECL.search(_code_only(fc.added)))
            looks_like_test = mtype == "ApexClass" and (
                is_test or bool(_TEST_HINT.search(_code_only(fc.changed_lines)))
                or name.lower().endswith("test"))
            return Component(mtype, obj, name, is_test, looks_like_test)

    return Component("Unknown", None, base)
