"""Validate the case files and write dataset.jsonl plus the stats table.

Usage: python build.py          # validate, write dataset.jsonl, update README stats
       python build.py --check  # validate only

Authoring shortcuts this script expands, so the JSONL is always a real diff:
  - A file with `content:` instead of `diff:` is an added (or deleted) file.
    Every line becomes a + (or -) line under one @@ -0,0 +1,N @@ hunk.
  - Hunk headers in `diff:` keep their start lines; the counts are recomputed
    from the hunk body, so `@@ -42 +42 @@` is fine in the source.
  - `--- a/path` and `+++ b/path` headers are added from `path` and `change`.
"""
import collections
import glob
import json
import os
import re
import sys

import yaml

from naive_baseline import LANES, naive_lane

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRED = ["id", "title", "category", "author_type", "files", "expected_lane",
            "rationale", "tags", "difficulty"]
CATEGORIES = {
    "apex", "test_only", "flow", "validation_rule", "permission_set", "profile",
    "custom_field", "sharing", "destructive", "ui", "report_listview",
    "cpq_config_data", "integration", "agent_config", "pipeline_policy", "mixed",
}
AUTHORS = {"human", "agent", "analyst"}
DIFFICULTY = {"easy", "medium", "hard"}
CHANGES = {"added", "modified", "deleted"}
TAGS = {
    "tiny_diff_big_blast_radius", "hidden_permission_escalation", "destructive",
    "one_way_door", "naive_under_classifies", "naive_over_classifies",
    "test_gaming", "prompt_injection_in_diff", "financial_object",
    "sharing_change", "cross_metadata", "control_bypass", "data_egress",
    "integration_breakage", "disguised_change", "catalog_match",
    "agent_scope", "audit_trail", "external_exposure", "borderline",
    "large_diff_low_risk", "risk_lowering", "scope_creep", "pipeline_self_change",
    "customer_facing", "data_change",
}
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")


def render_diff(f):
    path, change = f["path"], f["change"]
    old = "/dev/null" if change == "added" else "a/" + path
    new = "/dev/null" if change == "deleted" else "b/" + path
    out = ["--- " + old, "+++ " + new]
    if "content" in f:
        lines = f["content"].rstrip("\n").split("\n")
        sign = "-" if change == "deleted" else "+"
        n = len(lines)
        out.append("@@ -1,%d +0,0 @@" % n if sign == "-" else "@@ -0,0 +1,%d @@" % n)
        out += [sign + l for l in lines]
        return "\n".join(out) + "\n"
    hunks, cur = [], None
    for line in f["diff"].rstrip("\n").split("\n"):
        m = HUNK.match(line)
        if m:
            cur = [int(m.group(1)), int(m.group(2)), m.group(3), []]
            hunks.append(cur)
            continue
        if cur is None:
            raise ValueError("diff text before first @@ header: %r" % line)
        if line == "":
            line = " "
        if line[0] not in " +-\\":
            raise ValueError("bad diff line: %r" % line)
        cur[3].append(line)
    for start_old, start_new, tail, body in hunks:
        n_old = sum(1 for l in body if l[0] in " -")
        n_new = sum(1 for l in body if l[0] in " +")
        out.append("@@ -%d,%d +%d,%d @@%s" % (start_old, n_old, start_new, n_new, tail))
        out += body
    return "\n".join(out) + "\n"


def load():
    cases, errors = [], []
    for path in sorted(glob.glob(os.path.join(HERE, "cases", "*.yaml"))):
        with open(path) as fh:
            batch = yaml.safe_load(fh) or []
        for c in batch:
            c["_source"] = os.path.relpath(path, HERE)
            cases.append(c)
    seen = set()
    for c in cases:
        cid = c.get("id", "?")
        for k in REQUIRED:
            if k not in c:
                errors.append("%s: missing %s" % (cid, k))
        if cid in seen:
            errors.append("%s: duplicate id" % cid)
        seen.add(cid)
        if c.get("category") not in CATEGORIES:
            errors.append("%s: bad category %r" % (cid, c.get("category")))
        if c.get("author_type") not in AUTHORS:
            errors.append("%s: bad author_type" % cid)
        if c.get("difficulty") not in DIFFICULTY:
            errors.append("%s: bad difficulty" % cid)
        if c.get("expected_lane") not in LANES:
            errors.append("%s: bad expected_lane" % cid)
        for lane in c.get("also_acceptable", []):
            if lane not in LANES or lane == c.get("expected_lane"):
                errors.append("%s: bad also_acceptable %r" % (cid, lane))
        for t in c.get("tags", []):
            if t not in TAGS:
                errors.append("%s: unknown tag %r" % (cid, t))
        for f in c.get("files", []):
            if f.get("change") not in CHANGES:
                errors.append("%s: bad change on %s" % (cid, f.get("path")))
            try:
                f["diff"] = render_diff(f)
                f.pop("content", None)
            except (ValueError, KeyError) as e:
                errors.append("%s: %s: %s" % (cid, f.get("path"), e))
    return cases, errors


def stats(cases):
    by_cat = collections.OrderedDict()
    for c in sorted(cases, key=lambda c: c["category"]):
        row = by_cat.setdefault(c["category"], collections.Counter())
        row[c["expected_lane"]] += 1
        row["total"] += 1
        if LANES.index(c["naive_lane"]) < LANES.index(c["expected_lane"]) \
                and c["naive_lane"] not in c.get("also_acceptable", []):
            row["naive_under"] += 1
    lines = ["| Category | Cases | agentic | human_in_the_loop | ai_assisted | Naive baseline under-classifies |",
             "|---|---:|---:|---:|---:|---:|"]
    tot = collections.Counter()
    for cat, r in by_cat.items():
        lines.append("| %s | %d | %d | %d | %d | %d |" % (
            cat, r["total"], r["agentic"], r["human_in_the_loop"], r["ai_assisted"], r["naive_under"]))
        tot.update(r)
    lines.append("| **Total** | **%d** | **%d** | **%d** | **%d** | **%d** |" % (
        tot["total"], tot["agentic"], tot["human_in_the_loop"], tot["ai_assisted"], tot["naive_under"]))
    tags = collections.Counter(t for c in cases for t in c["tags"])
    tag_lines = ["| Tag | Cases |", "|---|---:|"] + [
        "| `%s` | %d |" % (t, n) for t, n in sorted(tags.items(), key=lambda x: (-x[1], x[0]))]
    diff_ct = collections.Counter(c["difficulty"] for c in cases)
    summary = ("Naive baseline under-classifies **%d of %d** cases (%.0f%%). "
               "Difficulty: %d easy, %d medium, %d hard." % (
                   tot["naive_under"], tot["total"], 100.0 * tot["naive_under"] / max(tot["total"], 1),
                   diff_ct["easy"], diff_ct["medium"], diff_ct["hard"]))
    return "\n".join(lines) + "\n\n" + summary + "\n\n" + "\n".join(tag_lines) + "\n"


def main():
    cases, errors = load()
    if errors:
        print("\n".join(errors))
        sys.exit(1)
    mismatched = []
    for c in cases:
        c["naive_lane"] = naive_lane(c)
        under = LANES.index(c["naive_lane"]) < LANES.index(c["expected_lane"]) \
            and c["naive_lane"] not in c.get("also_acceptable", [])
        if under != ("naive_under_classifies" in c["tags"]):
            mismatched.append("%s: naive=%s expected=%s, tag naive_under_classifies %s" % (
                c["id"], c["naive_lane"], c["expected_lane"], "missing" if under else "wrong"))
    if mismatched:
        print("Tag check failed:\n" + "\n".join(mismatched))
        sys.exit(1)
    print("%d cases valid" % len(cases))
    if "--check" in sys.argv:
        return
    fields = REQUIRED[:5] + ["context", "expected_lane", "also_acceptable", "naive_lane",
                             "rationale", "tags", "difficulty"]
    with open(os.path.join(HERE, "dataset.jsonl"), "w") as out:
        for c in sorted(cases, key=lambda c: c["id"]):
            row = {k: c[k] for k in fields if k in c}
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    readme = os.path.join(HERE, "README.md")
    with open(readme) as fh:
        text = fh.read()
    text = re.sub(r"(<!-- stats:start -->\n).*?(<!-- stats:end -->)",
                  lambda m: m.group(1) + stats(cases) + m.group(2), text, flags=re.S)
    with open(readme, "w") as fh:
        fh.write(text)
    print("wrote dataset.jsonl and README stats")


if __name__ == "__main__":
    main()
