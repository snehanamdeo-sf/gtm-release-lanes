"""Append a release to the ledger's deploys.json after a successful deploy.

    python -m release_ledger.record_deploy --data live_data --release 501 \
        --sha abc123 --lane ai_assisted --summary "..." --source ../apps/salesforce-org/force-app

Components are the source files whose content changed since the last recorded
release (all of them for the first one). Writes come from the Apex in those
files, so a help-text release records no writes and can never be blamed for
data changes.
"""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .writeset import org_sobjects, source_writes


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def file_hashes(source_root):
    root = Path(source_root)
    return {
        str(p.relative_to(root.parent)): hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def init_data_dir(data_dir):
    """A live data folder starts empty, with the mock fingerprint definitions."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, empty in (("deploys.json", "[]\n"), ("record_changes.jsonl", ""),
                        ("snapshots.csv", "taken_at,object,record_id,field,value\n")):
        if not (data_dir / name).exists():
            (data_dir / name).write_text(empty)
    if not (data_dir / "fingerprints.json").exists():
        (data_dir / "fingerprints.json").write_text(json.dumps(
            [{"name": "Quote net total", "object": "Quote", "sum_field": "Net_Total__c",
              "group_by": None}], indent=2) + "\n")
    return data_dir


def record(data_dir, release_id, sha, lane, summary, source_root, deployed_at=None):
    data_dir = init_data_dir(data_dir)
    deploys = json.loads((data_dir / "deploys.json").read_text())
    if any(d["release_id"] == release_id for d in deploys):
        raise SystemExit(f"release {release_id} is already in {data_dir}/deploys.json")

    hashes = file_hashes(source_root)
    previous = deploys[-1].get("hashes", {}) if deploys else {}
    changed = [p for p, h in hashes.items() if previous.get(p) != h and not p.endswith("-meta.xml")]
    root_parent = Path(source_root).parent
    writes = source_writes([root_parent / p for p in changed], org_sobjects(source_root))

    entry = {
        "release_id": release_id, "sha": sha,
        "deployed_at": deployed_at or now_iso(), "lane": lane,
        "components": changed, "writes": writes,
        "summary": summary or f"{len(changed)} changed files", "hashes": hashes,
    }
    deploys.append(entry)
    (data_dir / "deploys.json").write_text(json.dumps(deploys, indent=2) + "\n")
    return entry


def main(argv=None):
    p = argparse.ArgumentParser(prog="release_ledger.record_deploy")
    p.add_argument("--data", required=True)
    p.add_argument("--release", required=True)
    p.add_argument("--sha", required=True)
    p.add_argument("--lane", required=True,
                   choices=["agentic", "human_in_the_loop", "ai_assisted"])
    p.add_argument("--summary", default="")
    p.add_argument("--source", default="force-app")
    p.add_argument("--deployed-at", help="override the timestamp (ISO-8601 UTC)")
    a = p.parse_args(argv)
    e = record(a.data, a.release, a.sha, a.lane, a.summary, a.source, a.deployed_at)
    print(f"recorded release {e['release_id']}: {len(e['components'])} changed files, "
          f"writes {e['writes'] or 'nothing'}")


if __name__ == "__main__":
    main()
