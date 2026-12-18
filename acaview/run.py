"""One check: scrape, compare with the saved snapshot, notify, save. Shared by the CLI and the API."""
from __future__ import annotations

import os

from . import notify, rules, snapshot, storage
from .focus import FocusClient


def run_check(dry_run: bool = False) -> dict:
    missing = [k for k in ("FOCUS_URL", "FOCUS_USERNAME", "FOCUS_PASSWORD") if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Missing settings: {', '.join(missing)}")

    client = FocusClient(os.environ["FOCUS_URL"], os.environ["FOCUS_USERNAME"], os.environ["FOCUS_PASSWORD"])
    snap = snapshot.take(client)

    store = storage.get_store()
    old = store.load()
    if old is None:
        if not dry_run:
            store.save(snap)
        return {"status": "baseline", "classes": len(snap["courses"]), "events": []}

    events = rules.diff(old, snap,
                        low_score=float(os.environ.get("LOW_SCORE", 70)),
                        grade_floor=float(os.environ.get("GRADE_FLOOR", 70)))
    if not dry_run:
        notify.send(events, student=os.environ.get("STUDENT_NAME") or snap.get("student", ""))
        store.save(snap)  # only after alerts went out, so a failed send is retried next run
    return {"status": "ok", "classes": len(snap["courses"]), "events": [e.message for e in events]}
