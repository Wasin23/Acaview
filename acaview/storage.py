"""Where the last snapshot is kept between runs.

On Vercel there is no persistent disk, so we use Upstash Redis over its REST API
(the Vercel marketplace integration sets KV_REST_API_URL / KV_REST_API_TOKEN, or
UPSTASH_REDIS_REST_URL / UPSTASH_REDIS_REST_TOKEN). Locally, a JSON file is used.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import requests

KEY = "acaview:state"


def get_store():
    url = os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL")
    token = os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return RedisStore(url, token)
    data_dir = Path(os.environ.get("ACAVIEW_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
    return FileStore(data_dir / "state.json")


class RedisStore:
    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.h = {"Authorization": f"Bearer {token}"}

    def _cmd(self, *args):
        r = requests.post(self.url, headers=self.h, json=list(args), timeout=15)
        r.raise_for_status()
        return r.json().get("result")

    def load(self):
        raw = self._cmd("GET", KEY)
        return json.loads(raw) if raw else None

    def save(self, state: dict):
        self._cmd("SET", KEY, json.dumps(state))


class FileStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self):
        return json.loads(self.path.read_text()) if self.path.exists() else None

    def save(self, state: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(state, indent=1))
