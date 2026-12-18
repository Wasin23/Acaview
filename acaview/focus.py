"""Focus SIS client: logs in with a parent account and reads grades/attendance.

Focus signs every background request with a one-time key, so instead of calling the
JSON endpoints directly we drive a real (headless) browser and capture the JSON the
pages load for themselves.
"""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

PORTAL = "Modules.php?modname=misc/Portal.php"


class LoginError(RuntimeError):
    pass


class FocusClient:
    def __init__(self, base_url: str, username: str, password: str,
                 session_file: Path, headless: bool = True):
        self.base = base_url.rstrip("/") + "/"
        self.username = username
        self.password = password
        self.session_file = Path(session_file)
        self.headless = headless

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self):
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self.headless)
        state = str(self.session_file) if self.session_file.exists() else None
        self._ctx = self._browser.new_context(storage_state=state)
        self.page = self._ctx.new_page()
        self._ensure_logged_in()
        return self

    def __exit__(self, *exc):
        try:
            self._ctx.storage_state(path=str(self.session_file))
        finally:
            self._browser.close()
            self._pw.stop()

    # -- auth --------------------------------------------------------------
    def _on_login_page(self) -> bool:
        return self.page.locator("input[name=password]:visible").count() > 0

    def _ensure_logged_in(self):
        self.page.goto(self.base + PORTAL, wait_until="networkidle")
        if not self._on_login_page():
            return  # saved session still valid
        self.page.locator("input[name=username]:visible").fill(self.username)
        self.page.locator("input[name=password]:visible").fill(self.password)
        self.page.locator("button:visible", has_text="Log In").click()
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_timeout(3000)
        if self.page.locator("input[name='2fa-code']:visible").count():
            raise LoginError("Focus is asking for a 2FA code; automated login can't continue.")
        if self._on_login_page():
            raise LoginError("Login failed (still on the login page). Check FOCUS_USERNAME/FOCUS_PASSWORD.")
        if "Portal.php" not in self.page.url:
            self.page.goto(self.base + PORTAL, wait_until="networkidle")

    # -- data --------------------------------------------------------------
    def courses(self) -> list[dict]:
        """Rows of the portal's grade table: one per class, with grade and attendance counts."""
        self.page.goto(self.base + PORTAL, wait_until="networkidle")
        rows = self.page.eval_on_selector_all(
            "tr.student-grade",
            """trs => trs.map(tr => {
                const cells = Object.fromEntries(Array.from(tr.querySelectorAll('td[data-field]'))
                    .map(td => [td.dataset.field, td.innerText.trim()]));
                const a = tr.querySelector("a[href*='StudentGBGrades.php']");
                return {cells, href: a ? a.href : null};
            })""",
        )
        out = []
        for r in rows:
            if not r["href"]:
                continue
            c = r["cells"]
            q = parse_qs(urlparse(r["href"]).query)
            grade = next((v for k, v in c.items() if k.startswith("mp_") and v), "")
            out.append({
                "id": q["course_period_id"][0],
                "student_id": q.get("student_id", [""])[0],
                "name": c.get("course_name", "").title() or q["course_period_id"][0],
                "teacher": c.get("teacher_name", ""),
                "grade": grade,
                "excused": _int(c.get("excused")),
                "unexcused": _int(c.get("unexcused")),
                "tardy": _int(c.get("tardy")),
                "href": r["href"],
            })
        return out

    def gradebook(self, course: dict) -> dict:
        """The JSON Focus loads for one class's gradebook page (getGradebookGrid)."""
        with self.page.expect_response(
            lambda r: "getGradebookGrid" in (r.request.post_data or ""), timeout=30000
        ) as resp:
            self.page.goto(course["href"], wait_until="domcontentloaded")
        return _ndjson_result(resp.value.text())


def _ndjson_result(body: str) -> dict:
    for line in body.splitlines():
        if not line.strip():
            continue
        ev = json.loads(line).get("event", {})
        if ev.get("event") == "result":
            return ev["data"]
    raise ValueError("No result event in gradebook response")


def _int(v) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0
