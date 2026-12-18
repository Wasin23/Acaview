"""Key-value storage between runs: the last snapshot ("state") and trigger settings ("config").

On Vercel there is no persistent disk, so we use Upstash Redis over its REST API
(the Vercel marketplace integration sets KV_REST_API_URL / KV_REST_API_TOKEN, possibly
with a custom prefix). Locally, JSON files in data/ are used.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import requests

PREFIX = "acaview:"


def _env_suffix(*suffixes):
    """Find an env var by suffix: the Vercel integration may add a custom prefix (e.g. STORAGE_KV_REST_API_URL)."""
    for suf in suffixes:
        if os.environ.get(suf):
            return os.environ[suf]
    for k, v in os.environ.items():
        if v and any(k.endswith("_" + s) for s in suffixes):
            return v
    return None


def get_store():
    url = _env_suffix("KV_REST_API_URL", "UPSTASH_REDIS_REST_URL")
    token = _env_suffix("KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return RedisStore(url, token)
    if os.environ.get("VERCEL"):
        raise RuntimeError("No Redis storage configured: connect Upstash Redis to this project "
                           "(Storage tab) so KV_REST_API_URL / KV_REST_API_TOKEN are set, then redeploy.")
    data_dir = Path(os.environ.get("ACAVIEW_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
    return FileStore(data_dir)


class RedisStore:
    def __init__(self, url: str, token: str):
        self.url = url.rstrip("/")
        self.h = {"Authorization": f"Bearer {token}"}

    def _cmd(self, *args):
        r = requests.post(self.url, headers=self.h, json=list(args), timeout=15)
        r.raise_for_status()
        return r.json().get("result")

    def get(self, name: str):
        raw = self._cmd("GET", PREFIX + name)
        return json.loads(raw) if raw else None

    def set(self, name: str, value) -> None:
        self._cmd("SET", PREFIX + name, json.dumps(value))


class FileStore:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)

    def get(self, name: str):
        p = self.dir / f"{name}.json"
        return json.loads(p.read_text()) if p.exists() else None

    def set(self, name: str, value) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{name}.json").write_text(json.dumps(value, indent=1))
