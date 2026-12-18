"""Triggers: compare two snapshots and produce alert events for anything that got worse.

To add a trigger: add an entry to TRIGGERS (it shows up on the settings page automatically)
and a check for it in diff().
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

LETTERS = "ABCDF"

# key -> label, description, default on/off, and number params (label, default, min, max)
TRIGGERS: dict[str, dict] = {
    "missing": {
        "label": "Missing assignment",
        "desc": "An assignment becomes marked missing (M) by the teacher.",
        "default": True, "params": {},
    },
    "past_due": {
        "label": "Past due, nothing turned in",
        "desc": "The due date has passed and no score has been entered. This can include work that "
                "was turned in but not graded yet. Exempt or excused codes (*, X, AB, EC) don't count.",
        "default": True,
        "params": {"grace_hours": {"label": "Wait this many hours after the due date", "default": 0, "min": 0, "max": 336}},
    },
    "low_score": {
        "label": "Low score",
        "desc": "A new or changed score comes in below the threshold.",
        "default": True,
        "params": {"threshold": {"label": "Alert below (%)", "default": 70, "min": 0, "max": 100}},
    },
    "late": {
        "label": "Marked late",
        "desc": "An assignment gets the late flag.",
        "default": True, "params": {},
    },
    "grade_drop": {
        "label": "Letter grade drops",
        "desc": "A class's letter grade goes down (for example B to C).",
        "default": True, "params": {},
    },
    "grade_below": {
        "label": "Class grade falls below a floor",
        "desc": "A class's percent goes from at or above the floor to below it.",
        "default": True,
        "params": {"floor": {"label": "Floor (%)", "default": 70, "min": 0, "max": 100}},
    },
    "grade_points_drop": {
        "label": "Class grade drops by several points",
        "desc": "A class's percent drops by at least this many points since the last check.",
        "default": False,
        "params": {"points": {"label": "Points", "default": 5, "min": 1, "max": 100}},
    },
    "absence": {
        "label": "Unexcused absence",
        "desc": "A class's unexcused-absence count goes up.",
        "default": True, "params": {},
    },
    "excused_absence": {
        "label": "Excused absence",
        "desc": "A class's excused-absence count goes up.",
        "default": False, "params": {},
    },
    "tardy": {
        "label": "Tardy",
        "desc": "A class's tardy count goes up.",
        "default": True, "params": {},
    },
}


def default_config() -> dict:
    return {k: {"enabled": t["default"], **{p: spec["default"] for p, spec in t["params"].items()}}
            for k, t in TRIGGERS.items()}


def normalize_config(cfg: dict | None) -> dict:
    """Defaults filled in, unknown keys dropped, numbers clamped to their range."""
    out = default_config()
    for k, t in TRIGGERS.items():
        given = (cfg or {}).get(k) or {}
        if "enabled" in given:
            out[k]["enabled"] = bool(given["enabled"])
        for p, spec in t["params"].items():
            if p in given:
                try:
                    v = float(given[p])
                except (TypeError, ValueError):
                    continue
                out[k][p] = min(max(v, spec["min"]), spec["max"])
    return out


@dataclass
class Event:
    kind: str
    course: str
    message: str


def diff(old: dict, new: dict, cfg: dict | None = None) -> list[Event]:
    cfg = normalize_config(cfg)
    on = lambda k: cfg[k]["enabled"]  # noqa: E731
    events: list[Event] = []
    now = _ts(new.get("taken_at")) or datetime.now(timezone.utc)
    then = _ts(old.get("taken_at"))
    grace = timedelta(hours=cfg["past_due"]["grace_hours"])

    for cid, c in new.get("courses", {}).items():
        prev = old.get("courses", {}).get(cid)
        if prev is None:
            continue  # new class (e.g. new semester): baseline only
        name = c["name"]
        add = lambda kind, msg: events.append(Event(kind, name, f"{name}: {msg}"))  # noqa: E731

        for aid, a in c["assignments"].items():
            if a["excluded"]:
                continue
            p = prev["assignments"].get(aid)
            pa = p or {}

            if on("missing") and a["missing"] and not pa.get("missing"):
                add("missing", f"MISSING \"{a['title']}\" (due {a['due']})")
            elif (on("low_score") and a["percent"] is not None
                  and a["percent"] < cfg["low_score"]["threshold"] and a["percent"] != pa.get("percent")):
                pts = f" {_fmt(a['earned'])}/{_fmt(a['possible'])}" if a["possible"] else ""
                add("low_score", f"{a['percent']:.0f}% on \"{a['title']}\"{pts}")

            if on("late") and a["late"] and not pa.get("late"):
                add("late", f"\"{a['title']}\" marked LATE")

            # Past due: crossed into "past due and still blank" since the last check.
            # Assignments saved before this trigger existed (no due_at yet) are baseline only.
            if on("past_due") and (p is None or "due_at" in p):
                is_pd = _past_due(a, now, grace)
                was_pd = p is not None and then is not None and _past_due(p, then, grace)
                if is_pd and not was_pd:
                    add("past_due", f"PAST DUE, nothing turned in: \"{a['title']}\" (was due {a['due']})")

        new_pct, new_letter = _grade(c["grade"])
        old_pct, old_letter = _grade(prev["grade"])
        if (on("grade_drop") and new_letter and old_letter
                and LETTERS.find(new_letter) > LETTERS.find(old_letter)):
            add("grade_drop", f"grade dropped {prev['grade']} -> {c['grade']}")
        elif (on("grade_below") and new_pct is not None and old_pct is not None
              and new_pct < cfg["grade_below"]["floor"] <= old_pct):
            add("grade_below", f"grade fell below {cfg['grade_below']['floor']:g}% ({c['grade']})")
        elif (on("grade_points_drop") and new_pct is not None and old_pct is not None
              and old_pct - new_pct >= cfg["grade_points_drop"]["points"]):
            add("grade_points_drop", f"grade down {old_pct - new_pct:g} points ({prev['grade']} -> {c['grade']})")

        for key, field, label in (("absence", "unexcused", "unexcused absence"),
                                  ("excused_absence", "excused", "excused absence"),
                                  ("tardy", "tardy", "tardy")):
            added = c[field] - prev.get(field, 0)
            if on(key) and added > 0:
                add(key, f"{added} new {label}{'s' if added > 1 else ''} (total {c[field]})")
    return events


def _past_due(a: dict, at: datetime, grace: timedelta) -> bool:
    due = _ts(a.get("due_at"))
    return bool(due and a.get("blank") and not a.get("missing") and not a.get("excluded") and at > due + grace)


def _ts(s):
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


def _grade(s: str):
    m = re.match(r"\s*([\d.]+)%?\s*([A-F])?", s or "")
    if not m:
        return None, None
    return float(m.group(1)), m.group(2)


def _fmt(x):
    return f"{x:g}" if x is not None else "?"
