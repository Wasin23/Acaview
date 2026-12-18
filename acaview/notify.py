"""Delivery of alerts: Twilio SMS, plus an optional JSON webhook.

`send(events)` is called once per check with every new event, combined into one text.
Any delivery failure raises, so the snapshot isn't saved and the same alerts are retried
on the next check.

Twilio settings (Vercel environment variables):
    TWILIO_ACCOUNT_SID   AC...
    TWILIO_AUTH_TOKEN
    TWILIO_FROM          your Twilio number in +1XXXXXXXXXX form
                         (or TWILIO_MESSAGING_SERVICE_SID, MG..., instead)
    ALERT_TO             number(s) to text, comma-separated, +1XXXXXXXXXX form

Optional: NOTIFY_WEBHOOK_URL receives {"title", "message", "events": [{kind, course, message}]}.
"""
from __future__ import annotations

import os
from dataclasses import asdict

import requests

from .rules import Event

SMS_MAX = 1500  # Twilio's hard limit is 1600 characters per message


def send(events: list[Event], student: str = "") -> None:
    if not events:
        return
    n = len(events)
    title = f"{student or 'School'}: {n} new alert{'s' if n > 1 else ''}"
    lines = [e.message for e in events]

    if not os.environ.get("VERCEL"):  # keep grade details out of Vercel's logs
        print(title)
        print("\n".join(lines))

    if os.environ.get("TWILIO_ACCOUNT_SID") and os.environ.get("ALERT_TO"):
        for body in sms_bodies(title, lines):
            send_sms(body)

    url = os.environ.get("NOTIFY_WEBHOOK_URL")
    if url:
        r = requests.post(url, json={"title": title, "message": "\n".join(lines),
                                     "events": [asdict(e) for e in events]}, timeout=20)
        r.raise_for_status()


def sms_bodies(title: str, lines: list[str]) -> list[str]:
    """Split into as few texts as possible, never cutting an alert in half."""
    bodies, cur = [], title
    for line in lines:
        line = _ascii(line)
        if len(line) > SMS_MAX - 50:
            line = line[: SMS_MAX - 53] + "..."
        if len(cur) + 1 + len(line) > SMS_MAX:
            bodies.append(cur)
            cur = f"{title} (cont.)"
        cur += "\n" + line
    bodies.append(cur)
    return bodies


def _ascii(s: str) -> str:
    """Plain ASCII keeps each SMS segment at 160 chars (one fancy character halves it)."""
    table = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-",
             "\u2026": "...", "\u2192": "->", "\u00a0": " "}
    return "".join(table.get(ch, ch) for ch in s).encode("ascii", "replace").decode()


class TwilioError(RuntimeError):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


OPTED_OUT = 21610  # recipient replied STOP


def send_sms(body: str, to: list[str] | str | None = None) -> None:
    """Text `to` (default: ALERT_TO). Raises TwilioError on rejection."""
    if not os.environ.get("TWILIO_ACCOUNT_SID"):
        raise RuntimeError("Texting isn't set up (TWILIO_* variables missing)")
    sid = os.environ["TWILIO_ACCOUNT_SID"]
    token = os.environ["TWILIO_AUTH_TOKEN"]
    if to is None:
        to = os.environ.get("ALERT_TO", "")
    to_numbers = [n.strip() for n in (to.split(",") if isinstance(to, str) else to) if n.strip()]
    if not to_numbers:
        raise RuntimeError("No phone number to text")
    body = _ascii(body)
    sender = ({"MessagingServiceSid": os.environ["TWILIO_MESSAGING_SERVICE_SID"]}
              if os.environ.get("TWILIO_MESSAGING_SERVICE_SID")
              else {"From": os.environ["TWILIO_FROM"]})
    for to in to_numbers:
        r = requests.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                          auth=(sid, token), data={"To": to, "Body": body, **sender}, timeout=20)
        if r.status_code >= 400:
            code = None
            try:
                err = r.json()
                code = err.get("code")
                detail = f"{code}: {err.get('message')}"
            except ValueError:
                detail = r.text[:200]
            raise TwilioError(f"Twilio rejected the text to ...{to[-4:]} ({detail})", code)
