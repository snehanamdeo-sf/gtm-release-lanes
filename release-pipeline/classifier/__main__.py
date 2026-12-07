"""CLI: git diff main...HEAD | python -m classifier [--llm] [--json]"""

from __future__ import annotations

import argparse
import json
import sys

from classifier.diff import parse_git_diff
from classifier.engine import classify


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="classifier", description="Classify a Salesforce metadata diff into a release lane.")
    ap.add_argument("diff", nargs="?", default="-", help="path to a git diff, or - for stdin")
    ap.add_argument("--llm", action="store_true", help="let Claude review (can only raise the lane)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)

    text = sys.stdin.read() if a.diff == "-" else open(a.diff).read()
    reviewer = None
    if a.llm:
        from classifier.llm import ClaudeReviewer
        reviewer = ClaudeReviewer()
    result = classify(parse_git_diff(text), reviewer=reviewer)

    if a.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(f"LANE: {result.lane}   (rules: {result.rules_lane}, llm: {result.llm_lane or '-'})")
        for r in result.reasons:
            print(f"  - {r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
