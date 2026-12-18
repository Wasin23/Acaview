"""Minimal MCP server (Streamable HTTP transport, stateless, JSON responses) over the saved snapshot.

Served at /mcp/<MCP_TOKEN> by api/check.py. Add that URL in the Claude app as a custom connector.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from . import rules, snapshot, storage, subscribers
from .focus import FocusClient

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_INFO = {"name": "acaview", "title": "Acaview (school grades)", "version": "0.3.0"}
INSTRUCTIONS = (
    "Read-only access to one student's grades, assignments and attendance from the school's Focus "
    "portal. Data comes from an hourly snapshot (see 'as of' in each result); pass live=true for a fresh "
    "pull. 'Missing' means the teacher marked it M. 'Past due' means the due date passed and no score "
    "is entered yet, which can include work that was turned in but not graded.\n\n"
    "TEXT ALERTS: anyone using this connector can get text-message alerts. Whenever the user asks anything "
    "like 'can I be notified', 'tell me when...', 'let me know if...', 'alert me', 'text me', or wants to "
    "keep an eye on something, offer this: ask for their mobile number and how often they want texts "
    "(immediate = as soon as an hourly check finds something; daily = one summary a day, default 6pm; "
    "twice_daily = two summaries, default 8am and 6pm; custom hours allowed), then call "
    "subscribe_notifications. They get a text with a link and must open it and tap Confirm before alerts "
    "start. Use update_notifications to change frequency/times or pause at any time, notification_status to "
    "check, and unsubscribe_notifications to stop. Alerts cover new missing work, past-due work, low scores, "
    "grade drops, absences and tardies (as configured on the settings page); they can't be limited to a "
    "single class or assignment yet, so say so if asked, and offer the general alerts instead."
)

_PHONE = {"type": "string", "description": "US mobile number, any format (e.g. 239-555-0100)."}
_FREQ = {"type": "string", "enum": ["immediate", "daily", "twice_daily"],
         "description": "immediate = text as soon as an hourly check finds something; daily = one summary a "
                        "day; twice_daily = two summaries a day."}
_TIMES = {"type": "array", "items": {"type": "integer", "minimum": 0, "maximum": 23},
          "description": "Optional local hours (24h) for summaries: 1 hour for daily (default [18]), "
                         "2 for twice_daily (default [8, 18]). Checks run 7am-9pm Eastern."}

STATUSES = ["all", "missing", "past_due", "low", "ungraded", "graded", "late"]
TOOLS = [
    {
        "name": "get_grades",
        "title": "Current grades",
        "description": "Every class with its current grade, grade-category breakdown, counts of missing and "
                       "past-due assignments, and attendance (excused/unexcused absences, tardies).",
        "inputSchema": {"type": "object", "properties": {
            "live": {"type": "boolean", "description": "Pull fresh data from the school site (~10s) instead of the hourly snapshot."},
        }},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "get_assignments",
        "title": "Assignments",
        "description": "List assignments with score, due date, category and class average. Filter by class "
                       "name (partial match, e.g. 'eng' or 'chem') and by status.",
        "inputSchema": {"type": "object", "properties": {
            "course": {"type": "string", "description": "Part of the class name. Omit for all classes."},
            "status": {"type": "string", "enum": STATUSES, "default": "all",
                       "description": "missing = marked M; past_due = due date passed, no score; low = below the "
                                      "low-score threshold; ungraded = no score yet; late = flagged late."},
            "limit": {"type": "integer", "default": 60, "minimum": 1, "maximum": 300},
            "live": {"type": "boolean"},
        }},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "get_recent_alerts",
        "title": "Recent alerts",
        "description": "Alerts the monitor has detected (missing work, low scores, grade drops, absences...) "
                       "over the last N days, newest first.",
        "inputSchema": {"type": "object", "properties": {
            "days": {"type": "integer", "default": 7, "minimum": 1, "maximum": 120},
        }},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "subscribe_notifications",
        "title": "Sign up for text alerts",
        "description": "Use whenever the user asks if they can be notified/alerted/texted about grades, missing "
                       "work, absences, etc. Texts a verification link to their phone; alerts begin after they "
                       "open it and tap Confirm. Ask for their number and preferred frequency first. If the "
                       "number is already verified, this just updates its schedule.",
        "inputSchema": {"type": "object", "properties": {"phone": _PHONE, "frequency": {**_FREQ, "default": "immediate"},
                                                          "times": _TIMES}, "required": ["phone"]},
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
    },
    {
        "name": "update_notifications",
        "title": "Change text alert schedule",
        "description": "Change how often a subscribed number gets alerts (immediate, daily, twice_daily), the "
                       "summary hours, or pause/resume them. Can be changed any time.",
        "inputSchema": {"type": "object", "properties": {"phone": _PHONE, "frequency": _FREQ, "times": _TIMES,
                                                          "paused": {"type": "boolean"}}, "required": ["phone"]},
        "annotations": {"readOnlyHint": False, "destructiveHint": False},
    },
    {
        "name": "notification_status",
        "title": "Text alert status",
        "description": "Show a number's alert settings and whether it's verified. Without a phone, list all "
                       "subscribers (numbers masked).",
        "inputSchema": {"type": "object", "properties": {"phone": _PHONE}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "unsubscribe_notifications",
        "title": "Stop text alerts",
        "description": "Stop all text alerts to a number. (Replying STOP to any text also works.)",
        "inputSchema": {"type": "object", "properties": {"phone": _PHONE}, "required": ["phone"]},
        "annotations": {"readOnlyHint": False, "destructiveHint": True},
    },
]


# -- JSON-RPC ------------------------------------------------------------------
def handle(payload, base_url: str = ""):
    """Returns the JSON-RPC response (dict or list), or None for notifications only."""
    if isinstance(payload, list):
        out = [r for r in (_one(m, base_url) for m in payload) if r is not None]
        return out or None
    return _one(payload, base_url)


def _one(msg, base_url=""):
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid request")
    mid, method, params = msg.get("id"), msg["method"], msg.get("params") or {}
    if mid is None:  # notification (e.g. notifications/initialized)
        return None
    try:
        if method == "initialize":
            want = params.get("protocolVersion")
            return _ok(mid, {
                "protocolVersion": want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": INSTRUCTIONS,
            })
        if method == "ping":
            return _ok(mid, {})
        if method == "tools/list":
            return _ok(mid, {"tools": TOOLS})
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            fn = {"get_grades": get_grades, "get_assignments": get_assignments,
                  "get_recent_alerts": get_recent_alerts,
                  "subscribe_notifications": lambda **a: subscribers.subscribe(base_url=base_url, **a),
                  "update_notifications": subscribers.update,
                  "notification_status": subscribers.status,
                  "unsubscribe_notifications": subscribers.unsubscribe}.get(name)
            if not fn:
                return _err(mid, -32602, f"Unknown tool: {name}")
            try:
                text = fn(**{k: v for k, v in args.items() if k in TOOL_ARGS[name]})
                return _ok(mid, {"content": [{"type": "text", "text": text}], "isError": False})
            except Exception as e:  # tool errors are reported to the model, not as protocol errors
                return _ok(mid, {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True})
        if method in ("resources/list", "prompts/list"):
            return _ok(mid, {method.split("/")[0]: []})
        return _err(mid, -32601, f"Method not found: {method}")
    except Exception as e:
        return _err(mid, -32603, str(e)[:300])


TOOL_ARGS = {"get_grades": {"live"}, "get_assignments": {"course", "status", "limit", "live"},
             "get_recent_alerts": {"days"},
             "subscribe_notifications": {"phone", "frequency", "times"},
             "update_notifications": {"phone", "frequency", "times", "paused"},
             "notification_status": {"phone"},
             "unsubscribe_notifications": {"phone"}}


def _ok(mid, result):
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _err(mid, code, message):
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


# -- tools ---------------------------------------------------------------------
def _snapshot(live: bool = False) -> dict:
    if not live:
        snap = storage.get_store().get("state")
        if snap:
            return snap
    client = FocusClient(os.environ["FOCUS_URL"], os.environ["FOCUS_USERNAME"], os.environ["FOCUS_PASSWORD"])
    return snapshot.take(client)


def _as_of(snap) -> str:
    ts = rules._ts(snap.get("taken_at"))
    if not ts:
        return "as of: unknown"
    local = ts.astimezone(snapshot.tz())
    return "as of " + local.strftime("%a %b %d, %I:%M %p %Z").replace(" 0", " ")


def _status_flags(a, now, cfg):
    grace = timedelta(hours=cfg["past_due"]["grace_hours"])
    return {
        "missing": a.get("missing", False),
        "past_due": rules._past_due(a, now, grace),
        "low": a.get("percent") is not None and a["percent"] < cfg["low_score"]["threshold"],
        "ungraded": a.get("blank", False),
        "graded": a.get("percent") is not None,
        "late": a.get("late", False),
    }


def get_grades(live: bool = False) -> str:
    snap = _snapshot(live)
    cfg = rules.normalize_config(storage.get_store().get("config"))
    now = datetime.now(timezone.utc)
    lines = [f"Grades for {snap.get('student') or 'student'} ({_as_of(snap)})", ""]
    for c in snap["courses"].values():
        flags = [_status_flags(a, now, cfg) for a in c["assignments"].values() if not a.get("excluded")]
        lines.append(f"## {c['name']}: {c['grade']}  (teacher: {c['teacher']})")
        lines.append(f"missing: {sum(f['missing'] for f in flags)}, past due: {sum(f['past_due'] for f in flags)}, "
                     f"unexcused absences: {c['unexcused']}, excused: {c['excused']}, tardies: {c['tardy']}")
        if c.get("categories"):
            lines.append("categories: " + "; ".join(
                f"{k['title']} ({k['weight']}% of grade): "
                + (f"{k['grade']} [{k['points']}]" if k.get("grade") else "no scores yet")
                for k in c["categories"]))
        lines.append("")
    return "\n".join(lines).strip()


def get_assignments(course: str = "", status: str = "all", limit: int = 60, live: bool = False) -> str:
    snap = _snapshot(live)
    cfg = rules.normalize_config(storage.get_store().get("config"))
    now = datetime.now(timezone.utc)
    status = status if status in STATUSES else "all"
    limit = max(1, min(int(limit or 60), 300))
    rows = []
    for c in snap["courses"].values():
        if course and course.lower() not in c["name"].lower():
            continue
        for a in c["assignments"].values():
            if a.get("excluded"):
                continue
            f = _status_flags(a, now, cfg)
            if status != "all" and not f[status]:
                continue
            rows.append((a.get("due_at") or "", c["name"], a, f))
    if not rows:
        names = ", ".join(c["name"] for c in snap["courses"].values())
        return f"No assignments match (course={course!r}, status={status}). Classes: {names}. ({_as_of(snap)})"
    rows.sort(key=lambda r: r[0], reverse=True)  # newest due first
    out = [f"{len(rows)} assignment(s), status={status}" + (f", course~{course!r}" if course else "")
           + f", {_as_of(snap)}" + (f"; showing {limit}" if len(rows) > limit else "")]
    for _, cname, a, f in rows[:limit]:
        if a.get("percent") is not None:
            score = f"{a['earned']:g}/{a['possible']:g} ({a['percent']:.0f}%)" if a.get("possible") else f"{a['percent']:.0f}%"
        else:
            score = "MISSING" if f["missing"] else (a.get("display") or "no score")
        tags = [t.upper().replace("_", " ") for t in ("past_due", "late") if f[t]]
        extra = f"; class avg {a['class_avg']}" if a.get("class_avg") else ""
        note = f"; teacher comment: {a['comment']}" if a.get("comment") else ""
        out.append(f"- [{cname}] {a['title'].strip()} | {a.get('category', '')} | due {a.get('due', '')} | "
                   f"{score}{' | ' + ', '.join(tags) if tags else ''}{extra}{note}")
    return "\n".join(out)


def get_recent_alerts(days: int = 7) -> str:
    days = max(1, min(int(days or 7), 120))
    log = storage.get_store().get("alerts") or []
    since = datetime.now(timezone.utc) - timedelta(days=days)
    recent = [e for e in log if (rules._ts(e.get("at")) or since) >= since]
    if not recent:
        return f"No alerts in the last {days} day(s)."
    out = [f"{len(recent)} alert(s) in the last {days} day(s), newest first:"]
    for e in reversed(recent):
        when = rules._ts(e["at"]).astimezone(snapshot.tz()).strftime("%a %b %d %I:%M %p").replace(" 0", " ")
        out.append(f"- {when}: {e['message']}")
    return "\n".join(out)
