"""One check: scrape, compare with the saved snapshot, notify, save. Shared by the CLI and the API."""
from __future__ import annotations

import os

from . import notify, rules, snapshot, storage, subscribers
from .focus import FocusClient


def load_config(store=None) -> dict:
    store = store or storage.get_store()
    return rules.normalize_config(store.get("config"))


def save_config(cfg: dict, store=None) -> dict:
    store = store or storage.get_store()
    cfg = rules.normalize_config(cfg)
    store.set("config", cfg)
    return cfg


def run_check(dry_run: bool = False) -> dict:
    missing = [k for k in ("FOCUS_URL", "FOCUS_USERNAME", "FOCUS_PASSWORD") if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Missing settings: {', '.join(missing)}")

    client = FocusClient(os.environ["FOCUS_URL"], os.environ["FOCUS_USERNAME"], os.environ["FOCUS_PASSWORD"])
    snap = snapshot.take(client)

    store = storage.get_store()
    old = store.get("state")
    if old is None:
        if not dry_run:
            store.set("state", snap)
        return {"status": "baseline", "classes": len(snap["courses"]), "events": []}

    events = rules.diff(old, snap, load_config(store))
    if not dry_run:
        notify.send(events, student=os.environ.get("STUDENT_NAME") or snap.get("student", ""))
        if events:  # history for the MCP get_recent_alerts tool
            log = store.get("alerts") or []
            log += [{"at": snap["taken_at"], "kind": e.kind, "course": e.course, "message": e.message} for e in events]
            store.set("alerts", log[-500:])
        store.set("state", snap)  # only after alerts went out, so a failed send is retried next run
        subscribers.enqueue_and_deliver(events, snap["taken_at"], store)  # connector subscribers
    return {"status": "ok", "classes": len(snap["courses"]), "events": [e.message for e in events]}
