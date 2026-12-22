"""Deterministic rules: catalog match per file, then change-level escalators."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from classifier.diff import FileChange
from classifier.policy import ChangeType, Match, Policy
from classifier.sfdx import Component, component_for

_ASSERT = re.compile(r"\b(System\.assert\w*|Assert\.\w+)\s*\(")


@dataclass
class FileResult:
    path: str
    component: Component
    tier: str
    lane: str
    matched: list[str] = field(default_factory=list)  # change type ids
    reason: str = ""


@dataclass
class RulesResult:
    lane: str
    files: list[FileResult]
    escalations: list[str] = field(default_factory=list)


def _matches(m: Match, fc: FileChange, comp: Component, tier: str) -> bool:
    if m.types is not None and comp.type not in m.types:
        return False
    if m.change is not None and fc.change not in m.change:
        return False
    if m.object_tier is not None and tier != m.object_tier:
        return False
    if m.is_test is not None and comp.is_test != m.is_test:
        return False
    if m.object_unknown is not None and comp.object_unknown != m.object_unknown:
        return False
    elements = fc.changed_elements()
    if m.only_elements is not None and (not elements or not elements <= set(m.only_elements)):
        return False
    if m.any_elements is not None and not (elements & set(m.any_elements)):
        return False
    if m.text_matches is not None and not re.search(m.text_matches, "\n".join([fc.path, *fc.changed_lines]), re.I):
        return False
    return True


def classify_file(fc: FileChange, policy: Policy, comp: Component | None = None) -> FileResult:
    comp = comp or component_for(fc)
    tier = policy.tier_of_all(comp.objects)
    base: ChangeType | None = next(
        (ct for ct in policy.change_types if _matches(ct.match, fc, comp, tier)), None)
    guards = [g for g in policy.guards if _matches(g.match, fc, comp, tier)]

    lane = base.lane if base else policy.unmatched_lane
    reason = f"{base.id}: {base.why}" if base else f"no catalog entry for {comp.type}; default lane"
    for g in guards:
        if policy.rank(g.lane) > policy.rank(lane):
            lane, reason = g.lane, f"guard {g.id}: {g.why}"
    matched = ([base.id] if base else []) + [g.id for g in guards]
    return FileResult(fc.path, comp, tier, lane, matched, reason)


def _count_asserts(lines: list[str]) -> int:
    return sum(len(_ASSERT.findall(line)) for line in lines)


def apply_rules(files: list[FileChange], policy: Policy) -> RulesResult:
    comps = [component_for(fc) for fc in files]
    # X.cls-meta.xml has no code of its own: it is a test only if X.cls in the same change is one
    test_classes = {fc.path for fc, c in zip(files, comps) if c.is_test and fc.path.endswith(".cls")}
    for fc, c in zip(files, comps):
        if fc.path.endswith(".cls-meta.xml") and fc.path[: -len("-meta.xml")] in test_classes:
            c.is_test = c.looks_like_test = True
    results = [classify_file(fc, policy, c) for fc, c in zip(files, comps)]
    if not results:
        return RulesResult(policy.unmatched_lane, [], ["empty diff; default lane"])

    lane = results[0].lane
    for r in results[1:]:
        lane = policy.stricter(lane, r.lane)  # the riskiest file sets the lane

    escalations: list[str] = []
    # escalators may only raise, so they use the loose test signal
    tests = [(fc, r) for fc, r in zip(files, results) if r.component.looks_like_test]
    logic = [r for r in results
             if r.component.type in ("ApexClass", "ApexTrigger") and not r.component.looks_like_test]

    for esc in policy.escalators:
        fired = False
        if esc.when == "test_and_logic_together":
            fired = any(fc.change == "modified" for fc, _ in tests) and bool(logic)
        elif esc.when == "assertions_removed":
            fired = any(_count_asserts(fc.removed) > _count_asserts(fc.added) for fc, _ in tests)
        elif esc.when == "file_count_over":
            fired = len(files) > (esc.threshold or 0)
        if not fired:
            continue
        new = policy.raise_lane(lane, esc.raise_by)
        if esc.min_lane:
            new = policy.stricter(new, esc.min_lane)
        if new != lane:
            escalations.append(f"{esc.id}: {esc.why} ({lane} -> {new})")
            lane = new

    return RulesResult(lane, results, escalations)
