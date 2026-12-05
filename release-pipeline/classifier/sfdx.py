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

_TEST_MARK = re.compile(r"@isTest|testMethod", re.I)
_FLOW_OBJECT = re.compile(r"<object>\s*([\w]+)\s*</object>")


@dataclass
class Component:
    type: str
    object: str | None
    name: str
    is_test: bool = False
    also_touches: list[str] = field(default_factory=list)  # other objects a flow writes

    @property
    def objects(self) -> list[str]:
        return [o for o in [self.object, *self.also_touches] if o]


def _strip_meta(name: str) -> str:
    name = re.sub(r"-meta\.xml$", "", name)
    return name.split(".")[0]


def component_for(fc: FileChange) -> Component:
    parts = fc.path.replace("\\", "/").split("/")
    base = parts[-1]

    if re.match(r"destructiveChanges(Pre|Post)?\.xml$", base):
        return Component("DestructiveChanges", None, base)

    # the pipeline's own controls: policy, owners, CI, what gets deployed at all
    if (base in PIPELINE_FILES or fc.path.startswith(".github/")
            or fc.path.startswith("release-pipeline/policy/")):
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
                return Component(mtype, obj, name, False, found[1:])
            elif mtype == "ApexTrigger":
                m = re.search(r"trigger\s+\w+\s+on\s+(\w+)", "\n".join(fc.changed_lines), re.I)
                obj = m.group(1) if m else None
            is_test = mtype == "ApexClass" and (
                bool(_TEST_MARK.search("\n".join(fc.changed_lines))) or name.lower().endswith("test")
            )
            return Component(mtype, obj, name, is_test)

    return Component("Unknown", None, base)
