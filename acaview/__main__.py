"""Run a check from the command line (local testing; on Vercel the cron calls api/check.py).

    python -m acaview             # normal run
    python -m acaview --dry-run   # show what would alert; don't notify or save
    python -m acaview --summary   # print current grades
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from . import snapshot
from .focus import FocusClient, LoginError
from .run import run_check


def main() -> int:
    ap = argparse.ArgumentParser(prog="acaview")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")

    try:
        if args.summary:
            fc = FocusClient(os.environ["FOCUS_URL"], os.environ["FOCUS_USERNAME"], os.environ["FOCUS_PASSWORD"])
            for c in snapshot.take(fc)["courses"].values():
                missing = sum(a["missing"] for a in c["assignments"].values())
                print(f"{c['grade']:>8}  {c['name']:<32} missing={missing} "
                      f"unexcused={c['unexcused']} tardy={c['tardy']}")
            return 0
        result = run_check(dry_run=args.dry_run)
    except (LoginError, RuntimeError, KeyError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if result["status"] == "baseline":
        print(f"First run: baseline saved for {result['classes']} classes. No alerts sent.")
    else:
        print(f"{len(result['events'])} event(s)" + (" (dry run)" if args.dry_run else ""))
        for m in result["events"]:
            print(" -", m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
