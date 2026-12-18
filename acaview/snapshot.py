"""Turn raw Focus data into a compact, comparable snapshot."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .focus import FocusClient

# Grade codes that mean "nothing entered yet". Others (*, X, AB, EC...) are exempt/excused/extra credit.
BLANK_CODES = {"", "NG"}


def tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("TIMEZONE", "America/New_York"))


def take(client: FocusClient) -> dict:
    courses = client.courses()
    snap = {
        "student": courses[0]["student"] if courses else "",
        "taken_at": datetime.now(timezone.utc).isoformat(),
        "courses": {},
    }
    for c in courses:
        gb = client.gradebook(c)
        snap["courses"][c["id"]] = {
            "name": c["name"],
            "teacher": c["teacher"],
            "grade": gb.get("weighted_grade") or c["grade"],
            "excused": c["excused"],
            "unexcused": c["unexcused"],
            "tardy": c["tardy"],
            "categories": [{"title": k.get("title"), "weight": k.get("final_grade_percent"),
                            "grade": k.get("percent"), "points": k.get("points_range")}
                           for k in gb.get("weighted_categories") or []],
            "assignments": {str(a["ASSIGNMENT_ID"]): _assignment(a) for a in gb.get("data", [])},
        }
    return snap


def _assignment(a: dict) -> dict:
    earned = a.get("POINTS_EARNED")
    letter = str(a.get("LETTER") or "").strip().upper()
    missing = str(earned).strip().upper() == "M" or letter == "M"
    graded = not missing and _num(earned) is not None
    blank = (earned is None or str(earned).strip() == "") and letter in BLANK_CODES
    return {
        "title": a.get("ASSIGNMENT_TITLE", ""),
        "category": a.get("CATEGORY_TITLE", ""),
        "due": a.get("DUE_DATE", ""),
        "due_at": _due_at(a.get("RAW_DUE"), bool(a.get("SHOW_DUE_TIME"))),
        "earned": _num(earned),
        "possible": _num(a.get("POINTS_POSSIBLE")),
        "percent": _num(a.get("PERCENT")) if graded else None,
        "missing": missing,
        "blank": blank,
        "late": bool(a.get("LATE")),
        "excluded": bool(a.get("EXCLUDED") or a.get("EXCLUDED_GRADE")),
        "display": str(a.get("CUSTOM_GRADE_DISPLAY") or a.get("LETTER") or ""),
        "class_avg": a.get("CLASS_AVERAGE"),
        "comment": a.get("COMMENT"),
    }


def _due_at(raw: str | None, has_time: bool) -> str | None:
    """Due moment as UTC ISO. Date-only due dates count as due at the end of that day (school timezone)."""
    if not raw:
        return None
    try:
        local = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    if not has_time:
        local = local.replace(hour=23, minute=59, second=0)
    return local.replace(tzinfo=tz()).astimezone(timezone.utc).isoformat()


def _num(v):
    try:
        return float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None
