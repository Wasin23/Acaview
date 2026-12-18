"""Text-alert subscribers added through the Claude connector (MCP).

Flow: an agent calls subscribe(phone) -> we text a verification link -> the person opens it and taps
Confirm -> they're verified and get alerts on their chosen schedule:

    immediate     every hourly check that finds something new
    daily         one summary a day (default 6pm)
    twice_daily   two summaries a day (default 8am and 6pm)

Alerts are queued per subscriber and sent as one summary when a delivery time comes up. Delivery
times are local hours (TIMEZONE, default US Eastern); checks run hourly 7am-9pm, so a time outside
that window is delivered at the next check.
Stored in Redis under "subscribers": {"+1XXXXXXXXXX": {...}}.
"""
from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from . import notify, snapshot, storage

FREQUENCIES = {"immediate": [], "daily": [18], "twice_daily": [8, 18]}
MAX_SUBSCRIBERS = 10
MAX_LINKS_PER_DAY = 3
LINK_TTL = timedelta(hours=24)
PROGRAM = "Acaview Grade Alerts"


# -- helpers -------------------------------------------------------------------
def normalize_phone(raw) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 10:
        digits = "1" + digits
    return "+" + digits if len(digits) == 11 and digits.startswith("1") else None


def mask(phone: str) -> str:
    return f"(***) ***-{phone[-4:]}"


def _now():
    return datetime.now(timezone.utc)


def _load(store):
    return store.get("subscribers") or {}


def _save(store, subs):
    store.set("subscribers", subs)


def _student():
    return os.environ.get("STUDENT_NAME") or "your student"


def _times_for(frequency: str, times) -> list[int]:
    need = len(FREQUENCIES[frequency])
    if not need:
        return []
    if times is None:
        return list(FREQUENCIES[frequency])
    try:
        hours = sorted({int(h) for h in (times if isinstance(times, list) else [times])})
    except (TypeError, ValueError):
        raise ValueError("times must be hours of the day, 0-23 (e.g. [8, 18])")
    if len(hours) != need or not all(0 <= h <= 23 for h in hours):
        raise ValueError(f"{frequency} needs exactly {need} hour(s) between 0 and 23")
    return hours


def describe(sub: dict) -> str:
    f = sub["frequency"]
    if sub.get("paused"):
        when = "paused"
    elif f == "immediate":
        when = "every hourly check that finds something new"
    else:
        when = ("once a day at " if f == "daily" else "twice a day at ") + \
               " and ".join(datetime(2000, 1, 1, h).strftime("%I%p").lstrip("0").lower() for h in sub["times"])
    state = "verified" if sub.get("verified") else "waiting for the person to tap the verification link"
    return f"{mask(sub['phone'])}: {when} ({state})"


# -- actions (called by the MCP tools) -------------------------------------------
def subscribe(phone, frequency: str = "immediate", times=None, base_url: str = "") -> str:
    p = normalize_phone(phone)
    if not p:
        return "That doesn't look like a US mobile number. Ask for a 10-digit number."
    if frequency not in FREQUENCIES:
        return f"frequency must be one of: {', '.join(FREQUENCIES)}"
    try:
        hours = _times_for(frequency, times)
    except ValueError as e:
        return str(e)

    store = storage.get_store()
    subs = _load(store)
    sub = subs.get(p)
    if sub and sub.get("verified") and not sub.get("stopped"):
        sub.update(frequency=frequency, times=hours, paused=False)
        _save(store, subs)
        return f"Already subscribed and verified; schedule updated. {describe(sub)}"
    if not sub and len([s for s in subs.values() if not s.get("stopped")]) >= MAX_SUBSCRIBERS:
        return f"The subscriber limit ({MAX_SUBSCRIBERS}) has been reached."

    today = _now().date().isoformat()
    sends = [d for d in (sub or {}).get("link_sends", []) if d == today]
    if len(sends) >= MAX_LINKS_PER_DAY:
        return "Too many verification texts sent to this number today. Try again tomorrow."

    token = secrets.token_urlsafe(24)
    sub = {
        "phone": p, "frequency": frequency, "times": hours, "verified": False, "paused": False,
        "stopped": False, "queue": [], "last_slot": None, "created": _now().isoformat(),
        "token": token, "token_expires": (_now() + LINK_TTL).isoformat(), "link_sends": sends + [today],
    }
    link = f"{base_url.rstrip('/')}/verify/{token}"
    notify.send_sms(
        f"{PROGRAM}: tap to confirm text alerts about {_student()}'s grades: {link}\n"
        f"Ignore this if you didn't ask. Msg & data rates may apply. Reply STOP to opt out.", to=p)
    subs[p] = sub
    _save(store, subs)
    return (f"Verification link texted to {mask(p)}. Alerts start once they open it and tap Confirm "
            f"(the link expires in 24 hours). Schedule: {describe(sub).split(': ', 1)[1].split(' (')[0]}.")


def verify(token: str) -> dict | None:
    store = storage.get_store()
    subs = _load(store)
    for sub in subs.values():
        if sub.get("token") and secrets.compare_digest(sub["token"], token or ""):
            if datetime.fromisoformat(sub["token_expires"]) < _now():
                return None
            sub.update(verified=True, stopped=False, token=None, verified_at=_now().isoformat(),
                       last_slot=_now().isoformat())
            _save(store, subs)
            try:
                notify.send_sms(f"{PROGRAM}: you're subscribed. Schedule: "
                                f"{describe(sub).split(': ', 1)[1].split(' (')[0]}. Reply STOP to opt out.",
                                to=sub["phone"])
            except Exception:
                pass  # confirmation text is nice-to-have
            return sub
    return None


def update(phone, frequency: str | None = None, times=None, paused: bool | None = None) -> str:
    p = normalize_phone(phone)
    store = storage.get_store()
    subs = _load(store)
    sub = subs.get(p) if p else None
    if not sub or sub.get("stopped"):
        return "No subscription for that number. Use subscribe_notifications first."
    if frequency is not None:
        if frequency not in FREQUENCIES:
            return f"frequency must be one of: {', '.join(FREQUENCIES)}"
        sub["frequency"] = frequency
        times = times if times is not None else (sub["times"] if len(sub["times"]) == len(FREQUENCIES[frequency]) else None)
    if frequency is not None or times is not None:
        try:
            sub["times"] = _times_for(sub["frequency"], times)
        except ValueError as e:
            return str(e)
    if paused is not None:
        sub["paused"] = bool(paused)
    _save(store, subs)
    return f"Updated. {describe(sub)}"


def unsubscribe(phone) -> str:
    p = normalize_phone(phone)
    store = storage.get_store()
    subs = _load(store)
    if not p or p not in subs:
        return "No subscription for that number."
    del subs[p]
    _save(store, subs)
    return f"{mask(p)} unsubscribed. They won't get any more texts."


def status(phone=None) -> str:
    subs = _load(storage.get_store())
    if phone:
        p = normalize_phone(phone)
        sub = subs.get(p) if p else None
        if not sub:
            return "That number isn't subscribed."
        extra = f"; {len(sub.get('queue', []))} alert(s) waiting for the next summary" if sub.get("queue") else ""
        return describe(sub) + (" (opted out by replying STOP)" if sub.get("stopped") else "") + extra
    active = [s for s in subs.values() if not s.get("stopped")]
    if not active:
        return "No one is subscribed through the connector yet."
    return "Subscribers:\n" + "\n".join("- " + describe(s) for s in active)


# -- delivery (called by each hourly check) -----------------------------------
def enqueue_and_deliver(events, taken_at: str, store=None) -> None:
    """Queue new events for every verified subscriber, then send whatever is due. Never raises."""
    store = store or storage.get_store()
    subs = _load(store)
    if not subs:
        return
    now = _now()
    items = [{"at": taken_at, "message": e.message} for e in events]
    for sub in subs.values():
        if not sub.get("verified") or sub.get("stopped") or sub.get("paused"):
            continue
        sub["queue"] = (sub.get("queue") or []) + items
        slot = _due_slot(sub, now)
        if slot is None:
            continue
        if sub["queue"]:
            n = len(sub["queue"])
            s = "s" if n > 1 else ""
            title = (f"{_student()}: {n} new alert{s}" if sub["frequency"] == "immediate"
                     else f"{_student()} summary: {n} alert{s} since the last one")
            try:
                for body in notify.sms_bodies(title, [q["message"] for q in sub["queue"]]):
                    notify.send_sms(body, to=sub["phone"])
            except notify.TwilioError as e:
                if e.code == notify.OPTED_OUT:
                    sub["stopped"] = True
                continue  # keep the queue; retried next check
            except Exception:
                continue
            sub["queue"] = []
        sub["last_slot"] = slot
    _save(store, subs)


def _due_slot(sub, now: datetime) -> str | None:
    """The delivery slot that is due now (as ISO), or None if nothing is due yet."""
    if sub["frequency"] == "immediate":
        return now.isoformat()
    tz = snapshot.tz()
    local = now.astimezone(tz)
    candidates = []
    for h in sub["times"]:
        t = local.replace(hour=h, minute=0, second=0, microsecond=0)
        candidates.append(t if t <= local else t - timedelta(days=1))
    latest = max(candidates).astimezone(timezone.utc)
    last = sub.get("last_slot")
    if last and datetime.fromisoformat(last) >= latest:
        return None
    return latest.isoformat()
