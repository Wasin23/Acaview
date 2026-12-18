"""Vercel entrypoint: every path is routed here.

  GET  /                  settings page (HTML; data needs the key)
  GET  /api/check         run one check (Vercel Cron calls this hourly). ?dry_run=1 to not notify/save,
                          &details=1 to include alert text in the response.
  GET  /api/settings      trigger definitions + current config
  POST /api/settings      save config
  POST /api/test-notify   send a test alert through notify.send
  POST /mcp/<MCP_TOKEN>   MCP server for the Claude app (custom connector); see acaview/mcp.py

All /api/* routes require "Authorization: Bearer $CRON_SECRET" (Vercel Cron sends it automatically).
"""
import hmac
import json
import os
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timezone  # noqa: E402

from acaview import legal, mcp, notify, rules, storage, subscribers  # noqa: E402
from acaview.page import HTML  # noqa: E402
from acaview.run import load_config, run_check, save_config  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path, q = self._route()
        if path in ("/", "/index.html"):
            return self._send(200, HTML.encode(), "text/html; charset=utf-8")
        pages = {"/optin": legal.optin_html, "/privacy": legal.privacy_html, "/terms": legal.terms_html}
        if path in pages:
            return self._send(200, pages[path]().encode(), "text/html; charset=utf-8")
        if path.startswith("/verify/"):  # page with a Confirm button (link previews must not verify)
            token = re.sub(r"[^A-Za-z0-9_-]", "", path[len("/verify/"):])[:64]
            return self._send(200, legal.verify_html(token).encode(), "text/html; charset=utf-8")
        if path.startswith("/mcp"):  # stateless server: no SSE stream to open
            return self._json(405 if self._mcp_authed(path) else 404, {"error": "use POST"})
        if not self._authed():
            return self._json(401, {"error": "unauthorized"})
        if path == "/api/check":
            dry = q.get("dry_run", ["0"])[0] in ("1", "true")
            details = dry and q.get("details", ["0"])[0] in ("1", "true")
            return self._guard(lambda: self._check(dry, details))
        if path == "/api/settings":
            return self._guard(lambda: self._json(200, {"triggers": rules.TRIGGERS, "config": load_config()}))
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path, _ = self._route()
        if path.startswith("/mcp"):
            if not self._mcp_authed(path):
                return self._json(404, {"error": "not found"})
            resp = mcp.handle(self._body(), base_url=self._base_url())
            if resp is None:  # notifications only
                return self._send(202, b"", "application/json")
            return self._json(200, resp)
        if path == "/api/optin":  # public: records SMS consent
            return self._guard(lambda: self._optin(self._body()))
        if path == "/api/verify":  # public: the token itself is the proof
            return self._guard(lambda: self._verify(self._body()))
        if not self._authed():
            return self._json(401, {"error": "unauthorized"})
        if path == "/api/settings":
            body = self._body()
            return self._guard(lambda: self._json(200, {"config": save_config(body)}))
        if path == "/api/test-notify":
            ev = [rules.Event("test", "Acaview", "Acaview: test alert. If you got this, alerts are working.")]
            return self._guard(lambda: (notify.send(ev, student=os.environ.get("STUDENT_NAME", "")),
                                        self._json(200, {"sent": True})))
        return self._json(404, {"error": "not found"})

    # -- helpers -------------------------------------------------------------
    def _check(self, dry, details):
        result = run_check(dry_run=dry)
        # Alert text is only returned for dry runs from the settings page; never logged.
        out = {"status": result["status"], "classes": result["classes"],
               "alerts": len(result["events"]), "dry_run": dry}
        if details:
            out["events"] = result["events"]
        return self._json(200, out)

    def _optin(self, body):
        digits = re.sub(r"\D", "", str(body.get("phone", "")))
        if len(digits) == 10:
            digits = "1" + digits
        if not (len(digits) == 11 and digits.startswith("1")):
            return self._json(400, {"error": "Enter a 10-digit US mobile number."})
        if body.get("consent") is not True:
            return self._json(400, {"error": "Please check the consent box."})
        store = storage.get_store()
        log = store.get("optins") or []
        log.append({"phone": "+" + digits, "at": datetime.now(timezone.utc).isoformat(),
                    "ua": self.headers.get("User-Agent", "")[:200]})
        store.set("optins", log[-50:])
        return self._json(200, {"ok": True})

    def _verify(self, body):
        sub = subscribers.verify(str(body.get("token", "")))
        if not sub:
            return self._json(400, {"error": "This link is invalid or expired. Ask for a new one."})
        return self._json(200, {"ok": True, "schedule": subscribers.describe(sub).split(": ", 1)[1].split(" (")[0]})

    def _base_url(self):
        prod = os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
        if prod:
            return "https://" + prod
        host = self.headers.get("Host", "localhost")
        return ("http://" if host.startswith(("localhost", "127.")) else "https://") + host

    def _route(self):
        u = urlparse(self.path)
        return u.path.rstrip("/") or "/", parse_qs(u.query)

    def _authed(self):
        secret = os.environ.get("CRON_SECRET", "")
        return bool(secret) and hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {secret}")

    def do_DELETE(self):  # session termination: nothing to clean up in a stateless server
        path, _ = self._route()
        return self._json(405 if self._mcp_authed(path) else 404, {"error": "stateless"})

    def _mcp_authed(self, path):
        token = os.environ.get("MCP_TOKEN", "")
        given = path[len("/mcp/"):] if path.startswith("/mcp/") else ""
        return bool(token) and hmac.compare_digest(given, token)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def _guard(self, fn):
        try:
            return fn()
        except Exception as e:
            traceback.print_exc()
            return self._json(500, {"error": type(e).__name__, "detail": str(e)[:300]})

    def _json(self, code, body):
        return self._send(code, json.dumps(body).encode(), "application/json")

    def _send(self, code, data, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)
