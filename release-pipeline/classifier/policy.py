"""Load and validate policy/*.yaml. Bad policy fails loudly at load time."""

from __future__ import annotations

import fnmatch
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

# The policy is its own unit (release-pipeline/policy/), shared with evals, so it is not packaged.
# A source checkout finds it next to this package; any other install must say where it is.
POLICY_ENV = "RELEASE_PIPELINE_POLICY_DIR"
POLICY_DIR = Path(__file__).resolve().parent.parent / "policy"


def resolve_policy_dir() -> Path:
    d = Path(os.environ[POLICY_ENV]) if os.environ.get(POLICY_ENV) else POLICY_DIR
    if not (d / "lanes.yaml").is_file():
        raise FileNotFoundError(
            f"no policy at {d}. Install with `pip install -e ./classifier` from release-pipeline/, "
            f"or set {POLICY_ENV} (or pass --policy-dir) to the release-pipeline/policy folder.")
    return d

Change = Literal["added", "modified", "deleted"]


class Lane(BaseModel):
    id: str
    name: str
    summary: str
    gates: list[str]
    rollback: str


class Match(BaseModel):
    types: list[str] | None = None
    change: list[Change] | None = None
    object_tier: Literal["financial", "sensitive", "standard"] | None = None
    only_elements: list[str] | None = None
    any_elements: list[str] | None = None
    text_matches: str | None = None
    is_test: bool | None = None
    object_unknown: bool | None = None

    @field_validator("text_matches")
    @classmethod
    def _regex_compiles(cls, v: str | None) -> str | None:
        if v is not None:
            re.compile(v)
        return v


class ChangeType(BaseModel):
    id: str
    lane: str
    why: str
    match: Match


class Escalator(BaseModel):
    id: str
    why: str
    when: Literal["test_and_logic_together", "assertions_removed", "file_count_over"]
    raise_by: int = 0
    min_lane: str | None = None
    threshold: int | None = None


class Policy(BaseModel):
    lanes: list[Lane]
    unmatched_lane: str
    change_types: list[ChangeType]  # first match wins
    guards: list[ChangeType] = Field(default_factory=list)  # all matches apply
    escalators: list[Escalator] = Field(default_factory=list)
    tiers: dict[str, list[str]]

    @model_validator(mode="after")
    def _lanes_exist(self) -> "Policy":
        ids = {lane.id for lane in self.lanes}
        refs = [self.unmatched_lane]
        refs += [c.lane for c in self.change_types + self.guards]
        refs += [e.min_lane for e in self.escalators if e.min_lane]
        unknown = sorted({r for r in refs if r not in ids})
        if unknown:
            raise ValueError(f"policy references unknown lanes: {unknown}")
        all_ids = [x.id for x in self.change_types + self.guards]
        dupes = {i for i in all_ids if all_ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate change type ids: {sorted(dupes)}")
        return self

    # ---- lane arithmetic: lanes are ordered least -> most strict ----
    @property
    def lane_ids(self) -> list[str]:
        return [lane.id for lane in self.lanes]

    def rank(self, lane: str) -> int:
        return self.lane_ids.index(lane)

    def stricter(self, a: str, b: str) -> str:
        return a if self.rank(a) >= self.rank(b) else b

    def raise_lane(self, lane: str, by: int) -> str:
        return self.lane_ids[min(self.rank(lane) + by, len(self.lanes) - 1)]

    def tier_of_all(self, objs: list[str]) -> str:
        order = ["standard", "sensitive", "financial"]
        tiers = [self.tier_of(o) for o in objs] or ["standard"]
        return max(tiers, key=order.index)

    def tier_of(self, obj: str | None) -> str:
        if not obj:
            return "standard"
        for tier, patterns in self.tiers.items():
            # Salesforce API names are case-insensitive: `on quote` is the Quote object
            if any(fnmatch.fnmatchcase(obj.lower(), p.lower()) for p in patterns):
                return tier
        return "standard"


def load_policy(policy_dir: Path | str | None = None) -> Policy:
    d = Path(policy_dir) if policy_dir is not None else resolve_policy_dir()
    lanes = yaml.safe_load((d / "lanes.yaml").read_text())
    catalog = yaml.safe_load((d / "change_catalog.yaml").read_text())
    objects = yaml.safe_load((d / "objects.yaml").read_text())
    return Policy(
        lanes=lanes["lanes"],
        unmatched_lane=lanes["unmatched_lane"],
        change_types=catalog["change_types"],
        guards=catalog.get("guards", []),
        escalators=catalog.get("escalators", []),
        tiers=objects["tiers"],
    )


@lru_cache(maxsize=1)
def default_policy() -> Policy:
    return load_policy()
