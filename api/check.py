"""Vercel function: GET /api/check runs one check. Called hourly by Vercel Cron (see vercel.json).

Vercel Cron sends "Authorization: Bearer $CRON_SECRET"; any other caller is rejected.
Add ?dry_run=1 to see what would alert without notifying or saving.
"""
import hmac
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from acaview.run import run_check  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        secret = os.environ.get("CRON_SECRET", "")
        auth = self.headers.get("Authorization", "")
        if not secret or not hmac.compare_digest(auth, f"Bearer {secret}"):
            return self._send(401, {"error": "unauthorized"})

        dry = parse_qs(urlparse(self.path).query).get("dry_run", ["0"])[0] in ("1", "true")
        try:
            result = run_check(dry_run=dry)
            # Don't echo grade details into Vercel logs/responses; counts only.
            return self._send(200, {"status": result["status"], "classes": result["classes"],
                                    "alerts": len(result["events"]), "dry_run": dry})
        except Exception as e:  # surface failures in Vercel's function logs
            traceback.print_exc()
            return self._send(500, {"error": type(e).__name__, "detail": str(e)[:300]})

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
