"""python -m release_ledger [--data DIR] <command> [release_id]

Commands:
  releases              list deploys
  what-changed ID       records the release changed, before and after
  fix-plan ID           revert or conflict, per record field
  silent                values that moved with no change event
  fingerprint ID        business totals before and after the deploy
  report ID             all of the above for one release
"""

import argparse
import sys

from . import queries as q
from .store import DEFAULT_DATA, fingerprint_defs, load


def table(rows, cols):
    if not rows:
        print("  (none)\n")
        return
    text = [[("" if r.get(c) is None else str(r.get(c))) for c in cols] for r in rows]
    widths = [max(len(c), *(len(t[i]) for t in text)) for i, c in enumerate(cols)]
    print("  " + "  ".join(c.ljust(w) for c, w in zip(cols, widths)))
    print("  " + "  ".join("-" * w for w in widths))
    for t in text:
        print("  " + "  ".join(v.ljust(w) for v, w in zip(t, widths)))
    print()


def main(argv=None):
    p = argparse.ArgumentParser(prog="release_ledger", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=DEFAULT_DATA, help="folder with the four input files")
    p.add_argument("command", choices=["releases", "what-changed", "fix-plan", "silent",
                                       "fingerprint", "report"])
    p.add_argument("release_id", nargs="?")
    a = p.parse_args(argv)
    if a.command in ("what-changed", "fix-plan", "fingerprint", "report") and not a.release_id:
        p.error(f"{a.command} needs a release id")

    conn = load(a.data)
    try:
        if a.release_id:
            r = q.release(conn, a.release_id)
            print(f"Release {r['release_id']} ({r['sha']}, {r['lane']}) at {r['deployed_at']}: "
                  f"{r['summary']}\n")
    except KeyError as e:
        print(e.args[0], file=sys.stderr)
        return 2

    cmd = a.command
    if cmd == "releases":
        table([dict(r) for r in conn.execute("SELECT * FROM deploys ORDER BY deployed_at")],
              ["release_id", "sha", "deployed_at", "lane", "summary"])
    if cmd in ("what-changed", "report"):
        print("Records this release changed")
        table(q.what_changed(conn, a.release_id),
              ["object", "record_id", "field", "before", "after", "changed_at", "triggered_by"])
    if cmd in ("fix-plan", "report"):
        print("Fix plan (nothing is written)")
        table(q.fix_plan(conn, a.release_id),
              ["action", "object", "record_id", "field", "current", "restore_to", "reason"])
    if cmd in ("fingerprint", "report"):
        print("Business fingerprints, snapshot before vs after")
        table(q.fingerprint(conn, a.release_id, fingerprint_defs(a.data)),
              ["metric", "before", "next_snapshot", "latest", "delta_to_latest"])
    if cmd in ("silent", "report"):
        print("Silent changes: moved with no change event")
        rows = q.silent_changes(conn)
        if a.release_id:
            rows = [r for r in rows if a.release_id in r["candidate_releases"]]
        for r in rows:
            r["candidates"] = ", ".join(r["candidate_releases"])
        table(rows, ["object", "record_id", "field", "was", "now", "candidates"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
