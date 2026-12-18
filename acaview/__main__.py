"""Run one check: scrape Focus, compare with the last run, alert on anything new.

    python -m acaview             # normal run (schedule this)
    python -m acaview --dry-run   # show what would alert, don't notify or save
    python -m acaview --summary   # print the current snapshot

The first run only records a baseline, so it doesn't send alerts for old history.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from . import notify, rules, snapshot
from .focus import FocusClient, LoginError

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser(prog="acaview")
    ap.add_argument("--dry-run", action="store_true", help="don't notify or save state")
    ap.add_argument("--summary", action="store_true", help="print current grades and exit")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    data_dir = Path(os.environ.get("ACAVIEW_DATA_DIR", ROOT / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    state_file = data_dir / "state.json"

    try:
        base, user, pw = (os.environ[k] for k in ("FOCUS_URL", "FOCUS_USERNAME", "FOCUS_PASSWORD"))
    except KeyError as e:
        print(f"Missing setting {e} (see .env.example)", file=sys.stderr)
        return 2

    try:
        with FocusClient(base, user, pw, data_dir / "session.json", headless=not args.headed) as fc:
            snap = snapshot.take(fc)
    except LoginError as e:
        print(f"Login problem: {e}", file=sys.stderr)
        return 1

    if args.summary:
        for c in snap["courses"].values():
            missing = sum(a["missing"] for a in c["assignments"].values())
            print(f"{c['grade']:>8}  {c['name']:<32} missing={missing} "
                  f"unexcused={c['unexcused']} tardy={c['tardy']}")
        return 0

    if not state_file.exists():
        print(f"First run: baseline saved with {len(snap['courses'])} classes. No alerts sent.")
        if not args.dry_run:
            state_file.write_text(json.dumps(snap, indent=1))
        return 0

    old = json.loads(state_file.read_text())
    events = rules.diff(old, snap,
                        low_score=float(os.environ.get("LOW_SCORE", 70)),
                        grade_floor=float(os.environ.get("GRADE_FLOOR", 70)))

    if args.dry_run:
        print(f"{len(events)} event(s):")
        for e in events:
            print(" -", e.message)
        return 0

    notify.send(events, student=os.environ.get("STUDENT_NAME", ""))
    state_file.write_text(json.dumps(snap, indent=1))  # only after alerts were sent
    if not events:
        print("No changes worth alerting.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
