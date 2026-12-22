"""CLI: git diff main...HEAD | python -m classifier [--llm] [--json]"""

from __future__ import annotations

import argparse
import json
import sys

from classifier.diff import parse_git_diff
from classifier.engine import classify
from classifier.policy import load_policy


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="classifier", description="Classify a Salesforce metadata diff into a release lane.")
    ap.add_argument("diff", nargs="?", default="-", help="path to a git diff, or - for stdin")
    ap.add_argument("--llm", action="store_true", help="let Claude review (can only raise the lane)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--policy-dir",
                    help="folder with lanes.yaml etc. (default: $RELEASE_PIPELINE_POLICY_DIR, else ../policy)")
    a = ap.parse_args(argv)

    text = sys.stdin.read() if a.diff == "-" else open(a.diff).read()
    reviewer = None
    if a.llm:
        from classifier.llm import ClaudeReviewer
        try:
            reviewer = ClaudeReviewer()
        except ImportError:
            print("error: --llm needs the anthropic package: pip install -e './classifier[llm]'", file=sys.stderr)
            return 2
    result = classify(parse_git_diff(text), policy=load_policy(a.policy_dir), reviewer=reviewer)

    if a.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(f"LANE: {result.lane}   (rules: {result.rules_lane}, llm: {result.llm_lane or '-'})")
        if result.llm_failed:  # don't let a failed review read like an agreeing one
            print(f"WARNING: --llm review failed ({result.llm_status}); this lane is rules-only")
        for r in result.reasons:
            print(f"  - {r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
