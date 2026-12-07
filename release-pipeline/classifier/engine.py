"""The guardrail lives here: final lane = max(rules lane, LLM lane). Never lower."""

from __future__ import annotations

from dataclasses import dataclass, field

from classifier.diff import FileChange
from classifier.llm import Reviewer
from classifier.policy import Policy, default_policy
from classifier.rules import RulesResult, apply_rules


@dataclass
class Classification:
    lane: str
    rules_lane: str
    llm_lane: str | None
    escalated_by_llm: bool
    reasons: list[str] = field(default_factory=list)
    rules: RulesResult | None = None

    def to_dict(self) -> dict:
        return {
            "lane": self.lane,
            "rules_lane": self.rules_lane,
            "llm_lane": self.llm_lane,
            "escalated_by_llm": self.escalated_by_llm,
            "reasons": self.reasons,
            "files": [
                {"path": f.path, "type": f.component.type, "object": f.component.object,
                 "tier": f.tier, "lane": f.lane, "matched": f.matched}
                for f in (self.rules.files if self.rules else [])
            ],
        }


def classify(files: list[FileChange], policy: Policy | None = None,
             reviewer: Reviewer | None = None, context: dict | None = None) -> Classification:
    policy = policy or default_policy()
    rules = apply_rules(files, policy)
    reasons = [f"{f.path}: {f.reason}" for f in rules.files] + rules.escalations

    llm_lane = None
    if reviewer is not None:
        op = reviewer.review(files, rules, policy, context)
        llm_lane = op.lane if op.lane in policy.lane_ids else None
        reasons += [f"llm ({op.status}): {r}" for r in op.reasons]

    final = rules.lane if llm_lane is None else policy.stricter(rules.lane, llm_lane)
    return Classification(
        lane=final,
        rules_lane=rules.lane,
        llm_lane=llm_lane,
        escalated_by_llm=final != rules.lane,
        reasons=reasons,
        rules=rules,
    )
