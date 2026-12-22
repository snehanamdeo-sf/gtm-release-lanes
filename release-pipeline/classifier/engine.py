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
    llm_status: str | None = None  # None = no reviewer; "ok", or why the reviewer gave no lane

    @property
    def llm_failed(self) -> bool:
        """A reviewer was asked and gave no usable lane: the result is rules-only."""
        return self.llm_status is not None and self.llm_lane is None

    def to_dict(self) -> dict:
        return {
            "lane": self.lane,
            "rules_lane": self.rules_lane,
            "llm_lane": self.llm_lane,
            "escalated_by_llm": self.escalated_by_llm,
            "llm_status": self.llm_status,
            "llm_failed": self.llm_failed,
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

    llm_lane = llm_status = None
    if reviewer is not None:
        op = reviewer.review(files, rules, policy, context)
        llm_lane = op.lane if op.lane in policy.lane_ids else None
        llm_status = op.status if llm_lane is not None or op.status != "ok" else "bad_lane"
        reasons += [f"llm ({op.status}): {r}" for r in op.reasons]

    final = rules.lane if llm_lane is None else policy.stricter(rules.lane, llm_lane)
    return Classification(
        lane=final,
        rules_lane=rules.lane,
        llm_lane=llm_lane,
        escalated_by_llm=final != rules.lane,
        reasons=reasons,
        rules=rules,
        llm_status=llm_status,
    )
