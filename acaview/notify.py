"""Delivery of alerts. Plug your notification API in here.

`send(events)` is called once per run with every new event. The default just prints.
If NOTIFY_WEBHOOK_URL is set, the events are also POSTed there as JSON:

    {"title": "...", "message": "line1\\nline2", "events": [{"kind", "course", "message"}, ...]}
"""
from __future__ import annotations

import os
from dataclasses import asdict

import requests

from .rules import Event


def send(events: list[Event], student: str = "") -> None:
    if not events:
        return
    title = f"{student or 'School'} update: {len(events)} new alert{'s' if len(events) > 1 else ''}"
    message = "\n".join(e.message for e in events)
    if not os.environ.get("VERCEL"):  # keep grade details out of Vercel's logs
        print(title)
        print(message)

    url = os.environ.get("NOTIFY_WEBHOOK_URL")
    if url:
        r = requests.post(url, json={"title": title, "message": message,
                                     "events": [asdict(e) for e in events]}, timeout=20)
        r.raise_for_status()
