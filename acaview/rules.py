"""Compare two snapshots and produce alert events for anything that got worse."""
from __future__ import annotations

import re
from dataclasses import dataclass

LETTERS = "ABCDF"


@dataclass
class Event:
    kind: str      # missing | low_score | late | grade_drop | grade_below | absence | tardy
    course: str
    message: str


def diff(old: dict, new: dict, low_score: float = 70.0, grade_floor: float = 70.0) -> list[Event]:
    events: list[Event] = []
    old_courses = old.get("courses", {})
    for cid, c in new.get("courses", {}).items():
        prev = old_courses.get(cid)
        if prev is None:
            continue  # new class appeared (e.g. new semester): treat as baseline
        name = c["name"]

        # Assignments
        for aid, a in c["assignments"].items():
            if a["excluded"]:
                continue
            p = prev["assignments"].get(aid, {})
            if a["missing"] and not p.get("missing"):
                events.append(Event("missing", name, f"{name}: MISSING \"{a['title']}\" (due {a['due']})"))
            elif a["percent"] is not None and a["percent"] < low_score and a["percent"] != p.get("percent"):
                pts = f"{_fmt(a['earned'])}/{_fmt(a['possible'])}" if a["possible"] else ""
                events.append(Event("low_score", name,
                                    f"{name}: {a['percent']:.0f}% on \"{a['title']}\" {pts}".rstrip()))
            if a["late"] and not p.get("late"):
                events.append(Event("late", name, f"{name}: \"{a['title']}\" marked LATE"))

        # Class grade
        new_pct, new_letter = _grade(c["grade"])
        old_pct, old_letter = _grade(prev["grade"])
        if new_letter and old_letter and LETTERS.find(new_letter) > LETTERS.find(old_letter):
            events.append(Event("grade_drop", name,
                                f"{name}: grade dropped {prev['grade']} -> {c['grade']}"))
        elif new_pct is not None and old_pct is not None and new_pct < grade_floor <= old_pct:
            events.append(Event("grade_below", name,
                                f"{name}: grade fell below {grade_floor:.0f}% ({c['grade']})"))

        # Attendance
        for field, kind, label in (("unexcused", "absence", "unexcused absence"),
                                   ("tardy", "tardy", "tardy")):
            added = c[field] - prev.get(field, 0)
            if added > 0:
                events.append(Event(kind, name,
                                    f"{name}: {added} new {label}{'s' if added > 1 else ''} (total {c[field]})"))
    return events


def _grade(s: str):
    m = re.match(r"\s*([\d.]+)%?\s*([A-F])?", s or "")
    if not m:
        return None, None
    return float(m.group(1)), m.group(2)


def _fmt(x):
    return f"{x:g}" if x is not None else "?"
