"""Turn raw Focus data into a compact, comparable snapshot."""
from __future__ import annotations

from .focus import FocusClient


def take(client: FocusClient) -> dict:
    courses = client.courses()
    snap = {"student": courses[0]["student"] if courses else "", "courses": {}}
    for c in courses:
        gb = client.gradebook(c)
        snap["courses"][c["id"]] = {
            "name": c["name"],
            "teacher": c["teacher"],
            "grade": gb.get("weighted_grade") or c["grade"],
            "excused": c["excused"],
            "unexcused": c["unexcused"],
            "tardy": c["tardy"],
            "assignments": {str(a["ASSIGNMENT_ID"]): _assignment(a) for a in gb.get("data", [])},
        }
    return snap


def _assignment(a: dict) -> dict:
    earned = a.get("POINTS_EARNED")
    missing = str(earned).strip().upper() == "M" or str(a.get("LETTER") or "").upper() == "M"
    graded = not missing and _num(earned) is not None
    return {
        "title": a.get("ASSIGNMENT_TITLE", ""),
        "category": a.get("CATEGORY_TITLE", ""),
        "due": a.get("DUE_DATE", ""),
        "earned": _num(earned),
        "possible": _num(a.get("POINTS_POSSIBLE")),
        "percent": _num(a.get("PERCENT")) if graded else None,
        "missing": missing,
        "late": bool(a.get("LATE")),
        "excluded": bool(a.get("EXCLUDED") or a.get("EXCLUDED_GRADE")),
    }


def _num(v):
    try:
        return float(str(v).strip().rstrip("%"))
    except (TypeError, ValueError):
        return None
