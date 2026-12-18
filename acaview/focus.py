"""Focus SIS client (plain HTTP, no browser): parent login, class list, gradebooks.

How Focus works under the hood:
- Login is an XHR form POST to the site root: login=true&data=<urlencoded username/password>.
- The portal page embeds its data as JSON; the class list lives under "grades": {"rows": [...]}.
- Gradebook data comes from POST classes/FocusModule.class.php with a "__call__" JSON payload.
  Each call must carry a signed per-controller "key" and a "__token__", both of which are
  embedded in the gradebook page's HTML, so we load that page first and pull them out.
"""
from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests

PORTAL = "Modules.php?modname=misc/Portal.php"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


class LoginError(RuntimeError):
    pass


class FocusError(RuntimeError):
    pass


class FocusClient:
    def __init__(self, base_url: str, username: str, password: str, timeout: float = 30):
        self.base = base_url.rstrip("/") + "/"
        self.timeout = timeout
        self.s = requests.Session()
        self.s.headers["User-Agent"] = UA
        self._login(username, password)

    # -- auth --------------------------------------------------------------
    def _login(self, username: str, password: str):
        self.s.get(self.base, timeout=self.timeout)
        r = self.s.post(
            self.base,
            data={"login": "true", "data": f"username={quote(username, safe='')}&password={quote(password, safe='')}"},
            headers={"X-Requested-With": "XMLHttpRequest"},
            timeout=self.timeout,
        )
        try:
            res = r.json()
        except ValueError:
            raise LoginError(f"Unexpected login response (HTTP {r.status_code})")
        if not res.get("success"):
            raise LoginError(f"Login failed: {res.get('error') or 'unknown error'}")

    # -- data --------------------------------------------------------------
    def courses(self) -> list[dict]:
        """One entry per class from the portal: grade, attendance counts, gradebook URL."""
        html = self.s.get(self.base + PORTAL, timeout=self.timeout).text
        rows = _embedded_json(html, '"grades":{"rows":')
        out = []
        for row in rows:
            href = next((v for k, v in row.items() if k.endswith("_mp_grade_href") and v), None)
            if not href:
                continue
            grade = next((v for k, v in row.items() if k.endswith("_mp_grade") and v), "") or ""
            out.append({
                "id": str(row.get("cp_id") or parse_qs(urlparse(href).query)["course_period_id"][0]),
                "student": f"{row.get('student_first_name', '')}".strip(),
                "name": (row.get("course_name") or "").title(),
                "teacher": row.get("teacher_name") or "",
                "grade": str(grade),
                "excused": _int(row.get("excused")),
                "unexcused": _int(row.get("unexcused")),
                "tardy": _int(row.get("tardy")),
                "href": urljoin(self.base, href),
            })
        if not out and 'name="password"' in html:
            raise LoginError("Session not logged in when loading the portal")
        return out

    def gradebook(self, course: dict) -> dict:
        """getGradebookGrid result for one class: weighted_grade, categories, assignments."""
        page_url = course["href"]
        html = self.s.get(page_url, timeout=self.timeout).text
        m = re.search(r'"((?:[^"\\]|\\.){20,600})":\{"StudentGBGradesController"', html)
        tokens = re.findall(r"setSessionToken\(`([^`]+)`", html)
        sid = re.search(r"get session_id\(\)\s*\{\s*return `([^`]+)`", html)
        req_url = re.search(r'get request_url\(\)\s*\{\s*return "([^"]+)"', html)
        if not (m and tokens and sid):
            raise FocusError(f"Couldn't find the request key/token on the gradebook page for {course['name']}")
        key = json.loads('"' + m.group(1) + '"')
        cpid = int(course["id"])
        call = [{"controller": "StudentGBGradesController", "method": "getGradebookGrid",
                 "args": [cpid, False], "key": key}]
        post_url = urljoin(self.base, req_url.group(1)) if req_url else \
            self.base + "classes/FocusModule.class.php?" + page_url.split("?", 1)[1]
        origin = "{0.scheme}://{0.netloc}".format(urlparse(self.base))
        r = self.s.post(
            post_url,
            files={"course_period_id": (None, str(cpid)),
                   "__call__": (None, json.dumps(call)),
                   "__token__": (None, tokens[-1])},
            headers={"Accept": "application/x-ndjson", "Authorization": f"Bearer {sid.group(1)}",
                     "Origin": origin, "Referer": page_url},
            timeout=self.timeout,
        )
        r.raise_for_status()
        return _ndjson_result(r.text)


def _embedded_json(html: str, marker: str):
    i = html.find(marker)
    if i < 0:
        raise FocusError(f"Couldn't find {marker!r} in the page; Focus layout may have changed")
    value, _ = json.JSONDecoder().raw_decode(html, i + len(marker))
    return value


def _ndjson_result(body: str) -> dict:
    for line in body.splitlines():
        if not line.strip():
            continue
        ev = json.loads(line).get("event", {})
        if ev.get("event") == "result":
            return ev["data"]
        if ev.get("event") == "error":
            raise FocusError(f"Focus returned an error: {str(ev.get('data'))[:200]}")
    raise FocusError("No result in gradebook response")


def _int(v) -> int:
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return 0
