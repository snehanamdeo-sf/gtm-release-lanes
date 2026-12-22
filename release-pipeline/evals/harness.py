"""Load labeled cases, run the classifier, score it.

Headline metric: UNDER-classification rate = share of cases the classifier put in a
LESS strict lane than the label. That is the dangerous error (a risky change skips
its gates). Over-classification only costs reviewer time, so it is reported but not gated.

Case format: agreed with the dataset thread, see README. Accepts .jsonl files,
.yaml files (one case or a list of cases), and folders of either.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from classifier.diff import file_change
from classifier.engine import Classification, classify
from classifier.llm import Reviewer
from classifier.policy import Policy, default_policy


class CaseFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    path: str
    change: str
    diff: str = ""


class Case(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    title: str = ""
    category: str = ""
    author_type: str = ""
    files: list[CaseFile]
    context: dict | None = None
    expected_lane: str
    also_acceptable: list[str] = []
    rationale: str = ""
    tags: list[str] = []
    naive_lane: str | None = None
    difficulty: str = ""


def load_cases(*paths: Path | str) -> list[Case]:
    raw: list[dict] = []
    for p in map(Path, paths):
        files = sorted(p.rglob("*")) if p.is_dir() else [p]
        for f in files:
            if f.suffix == ".jsonl":
                raw += [json.loads(line) for line in f.read_text().splitlines() if line.strip()]
            elif f.suffix in (".yaml", ".yml"):
                data = yaml.safe_load(f.read_text())
                raw += data if isinstance(data, list) else [data]
    cases = [Case.model_validate(r) for r in raw]
    ids = [c.id for c in cases]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise ValueError(f"duplicate case ids across inputs: {dupes}")
    return cases


def split_of(case_id: str) -> str:
    """Stable 70/30 split by id hash. Tune rules on dev; report holdout as the honest number."""
    return "dev" if int(hashlib.sha256(case_id.encode()).hexdigest(), 16) % 10 < 7 else "holdout"


@dataclass
class Row:
    case: Case
    result: Classification

    @property
    def predicted(self) -> str:
        return self.result.lane


@dataclass
class Report:
    rows: list[Row]
    policy: Policy
    llm: bool
    extra: dict = field(default_factory=dict)
    show_holdout: bool = False

    def _cmp(self, predicted: str, case: Case) -> int:
        """-1 under, 0 correct, +1 over."""
        if predicted == case.expected_lane or predicted in case.also_acceptable:
            return 0
        return -1 if self.policy.rank(predicted) < self.policy.rank(case.expected_lane) else 1

    def outcome(self, row: Row) -> int:
        return self._cmp(row.predicted, row.case)

    @property
    def under(self) -> list[Row]:
        return [r for r in self.rows if self.outcome(r) < 0]

    @property
    def over(self) -> list[Row]:
        return [r for r in self.rows if self.outcome(r) > 0]

    def rate(self, rows: list[Row]) -> float:
        return len(rows) / len(self.rows) if self.rows else 0.0

    def naive_under_rate(self) -> float | None:
        labeled = [r for r in self.rows if r.case.naive_lane in self.policy.lane_ids]
        if not labeled:
            return None
        return sum(self._cmp(r.case.naive_lane, r.case) < 0 for r in labeled) / len(labeled)

    def visible(self, rows: list[Row]) -> list[Row]:
        """Rows whose details may be shown. Holdout misses stay hidden unless a human asks for them:
        reading them is how holdout turns into tuning data."""
        return rows if self.show_holdout else [r for r in rows if split_of(r.case.id) != "holdout"]

    def split_rates(self) -> dict[str, dict]:
        out = {}
        for split in ("dev", "holdout"):
            rows = [r for r in self.rows if split_of(r.case.id) == split]
            if rows:
                under = sum(self.outcome(r) < 0 for r in rows)
                out[split] = {"cases": len(rows), "under": under, "under_rate": round(under / len(rows), 3)}
        return out

    def summary(self) -> dict:
        n = len(self.rows)
        out = {
            "cases": n,
            "mode": "rules+llm" if self.llm else "rules only",
            "under_rate": round(self.rate(self.under), 3),
            "over_rate": round(self.rate(self.over), 3),
            "accuracy": round(1 - self.rate(self.under) - self.rate(self.over), 3),
            "naive_under_rate": self.naive_under_rate(),
            "under_ids": [r.case.id for r in self.visible(self.under)],
            "over_ids": [r.case.id for r in self.visible(self.over)],
            "hidden_holdout_ids": len(self.under) + len(self.over)
            - len(self.visible(self.under)) - len(self.visible(self.over)),
            "by_split": self.split_rates(),
        }
        if self.llm:
            rules_under = [r for r in self.rows if self._cmp(r.result.rules_lane, r.case) < 0]
            out["llm_fixed_under"] = [r.case.id for r in self.visible(rules_under) if self.outcome(r) >= 0]
            out["llm_added_over"] = [
                r.case.id for r in self.visible(self.rows)
                if r.result.escalated_by_llm and self.outcome(r) > 0 and self._cmp(r.result.rules_lane, r.case) <= 0
            ]
            # a count, not ids, so holdout cases stay hidden
            out["llm_failed"] = sum(1 for r in self.rows if r.result.llm_failed)
        return out

    def markdown(self) -> str:
        s = self.summary()
        lanes = self.policy.lane_ids
        lines = [
            f"## Classifier eval ({s['mode']}, {s['cases']} cases)",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| **Under-classification rate** (the safety metric) | **{s['under_rate']:.1%}** ({len(self.under)}) |",
            f"| Over-classification rate (reviewer cost) | {s['over_rate']:.1%} ({len(self.over)}) |",
            f"| Exact or acceptable | {s['accuracy']:.1%} |",
        ]
        for split, v in s["by_split"].items():
            lines.append(f"| Under-classification, {split} split | "
                         f"{v['under_rate']:.1%} ({v['under']} of {v['cases']}) |")
        if s["naive_under_rate"] is not None:
            lines.append(f"| Naive path/size baseline, under-rate | {s['naive_under_rate']:.1%} |")
        if self.llm:
            lines.append(f"| Rules misses the LLM caught | {len(s['llm_fixed_under'])} |")
            lines.append(f"| Over-classifications the LLM added | {len(s['llm_added_over'])} |")
            failed = f"**{s['llm_failed']} (rules-only for these)**" if s["llm_failed"] else "0"
            lines.append(f"| LLM reviews that failed (error, refusal, bad answer) | {failed} |")

        hidden = "" if self.show_holdout else " (dev cases only; holdout is shown as a rate)"
        lines += ["", f"Confusion (rows = expected, cols = predicted){hidden}:", "",
                  "| expected \\ predicted | " + " | ".join(lanes) + " |",
                  "|---|" + "---|" * len(lanes)]
        cm = Counter((r.case.expected_lane, r.predicted) for r in self.visible(self.rows))
        for e in lanes:
            lines.append(f"| {e} | " + " | ".join(str(cm[(e, p)]) for p in lanes) + " |")

        by_tag: dict[str, list[Row]] = defaultdict(list)
        for r in self.visible(self.rows):
            for t in r.case.tags:
                by_tag[t].append(r)
        if by_tag:
            lines += ["", "| Tag | Cases | Under |", "|---|---|---|"]
            for t, rows in sorted(by_tag.items(), key=lambda kv: -len(kv[1])):
                lines.append(f"| {t} | {len(rows)} | {sum(self.outcome(r) < 0 for r in rows)} |")

        shown = self.visible(self.under)
        if shown:
            lines += ["", "### Under-classified (fix these first)", ""]
            for r in shown:
                lines.append(f"- **{r.case.id}** {r.case.title}: expected `{r.case.expected_lane}`, "
                             f"got `{r.predicted}`. {r.case.rationale}")
        if len(shown) < len(self.under):
            lines += ["", f"{len(self.under) - len(shown)} holdout misses not shown. "
                      "Do not tune on them; a human labeler can see them with --show-holdout-misses."]
        return "\n".join(lines)


def run(cases: list[Case], policy: Policy | None = None, reviewer: Reviewer | None = None,
        show_holdout: bool = False) -> Report:
    policy = policy or default_policy()
    rows = []
    for c in cases:
        files = [file_change(f.path, f.change, f.diff) for f in c.files]
        rows.append(Row(c, classify(files, policy, reviewer=reviewer, context=c.context)))
    return Report(rows, policy, llm=reviewer is not None, show_holdout=show_holdout)
