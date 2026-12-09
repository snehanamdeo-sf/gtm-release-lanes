"""python -m evals [paths ...] [--llm] [--max-under 0.0] [--json out.json]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from evals.harness import load_cases, run, split_of

HERE = Path(__file__).resolve().parent
DEFAULTS = [HERE / "seed", HERE / "dataset" / "dataset.jsonl"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="evals")
    ap.add_argument("paths", nargs="*", help="case files or folders (default: seed + dataset.jsonl if present)")
    ap.add_argument("--llm", action="store_true", help="add the Claude reviewer (costs API calls)")
    ap.add_argument("--max-under", type=float, default=None,
                    help="exit 1 if the under-classification rate is above this (CI gate)")
    ap.add_argument("--split", choices=["all", "dev", "holdout"], default="all",
                    help="dev = cases rules may be tuned on; holdout = never look at misses here")
    ap.add_argument("--json", type=Path, help="write the summary as JSON here")
    ap.add_argument("--show-holdout-misses", action="store_true",
                    help="list holdout misses too. For a human labeler only; agents must not use it")
    a = ap.parse_args(argv)

    paths = a.paths or [p for p in DEFAULTS if p.exists()]
    cases = load_cases(*paths)
    if a.split != "all":
        cases = [c for c in cases if split_of(c.id) == a.split]
    reviewer = None
    if a.llm:
        from classifier.llm import ClaudeReviewer
        reviewer = ClaudeReviewer()
    report = run(cases, reviewer=reviewer, show_holdout=a.show_holdout_misses)
    print(report.markdown())
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(report.summary(), indent=2))
    if a.max_under is not None and report.summary()["under_rate"] > a.max_under:
        print(f"\nFAIL: under-classification {report.summary()['under_rate']:.1%} > {a.max_under:.1%}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
