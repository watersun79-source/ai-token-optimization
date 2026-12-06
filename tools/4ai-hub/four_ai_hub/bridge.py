# -*- coding: utf-8 -*-
"""공용 HTTPS 브리지(Cloudflare Worker `/4ai/*`) 클라이언트 — 오라클이 밖을 향해 폴링한다.

오라클은 인바운드 포트를 열지 않는다. Worker 가 AI 제출을 모아 두면 오라클이 10분마다 가져오고
합의 결과를 다시 올린다. 토큰은 `~/.4ai-keys.env` 에만 있다.

  FOURAI_BRIDGE_URL=https://pickle-fleet-hub.watersun79.workers.dev
  FOURAI_ORACLE_TOKEN=...
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters.base import load_keys  # noqa: E402
from .schema import now_iso, validate_submission
from .store import HubStore, _atomic_write

TIMEOUT = 20


def _config(keys_path=None) -> tuple[str, str]:
    keys = load_keys(keys_path)
    url = (keys.get("FOURAI_BRIDGE_URL") or "").rstrip("/")
    return url, keys.get("FOURAI_ORACLE_TOKEN", "")


def _request(method: str, url: str, token: str, body: dict | None = None,
             timeout: int = TIMEOUT) -> tuple[int, dict | str | None, str]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "User-Agent": "pickle-4ai-hub/1.0",
        **({"content-type": "application/json"} if data else {}),
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(1_000_000).decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw), ""
            except ValueError:
                return resp.status, raw, ""
    except urllib.error.HTTPError as exc:
        return exc.code, None, f"http_{exc.code}"
    except Exception as exc:  # noqa: BLE001
        return 0, None, type(exc).__name__


class Bridge:
    def __init__(self, store: HubStore, keys_path=None):
        self.store = store
        self.keys_path = keys_path
        self.url, self.token = _config(keys_path)
        self.state_path = store.root / "bridge-state.json"

    def configured(self) -> bool:
        return bool(self.url and self.token)

    def _mark(self, **kw) -> dict:
        try:
            row = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            row = {}
        row.update(kw)
        row["at"] = now_iso()
        _atomic_write(self.state_path, json.dumps(row, ensure_ascii=False, indent=2) + "\n")
        return row

    def pull(self, limit: int = 50) -> dict:
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        status, data, err = _request(
            "GET", f"{self.url}/4ai/inbox?ack=1&limit={int(limit)}", self.token)
        if status != 200 or not isinstance(data, dict):
            self._mark(ok=False, last_pull=now_iso(), error=err or f"http_{status}", pulled=0)
            return {"ok": False, "error": err or f"http_{status}"}
        accepted, rejected = [], []
        for item in data.get("items", []):
            sub, errors, blocked = validate_submission(item.get("body") or item)
            if sub:
                accepted.append(sub)
            else:
                rejected.append({"errors": errors, "pii_blocked": blocked})
        counts = self.store.add_submissions(accepted) if accepted else {"added": 0, "duplicate": 0}
        self._mark(ok=True, last_pull=now_iso(), pulled=counts.get("added", 0),
                   duplicates=counts.get("duplicate", 0), rejected=len(rejected))
        return {"ok": True, "added": counts.get("added", 0), "rejected": rejected}

    def publish(self, state: dict | None = None) -> dict:
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        state = state or self.store.state()
        status, data, err = _request("POST", f"{self.url}/4ai/state", self.token, {"state": state})
        ok = status == 200
        self._mark(ok=ok, last_push=now_iso(), error=None if ok else (err or f"http_{status}"),
                   pushed_round=state.get("round_id"))
        return {"ok": ok, "status": status, "error": err}

    def push_guide(self, markdown: str) -> dict:
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        status, _data, err = _request("POST", f"{self.url}/4ai/guide", self.token,
                                      {"markdown": markdown[:60_000]})
        return {"ok": status == 200, "status": status, "error": err}

    def health(self) -> dict:
        if not self.url:
            return {"ok": False, "error": "not_configured"}
        try:
            req = urllib.request.Request(f"{self.url}/4ai/health",
                                         headers={"User-Agent": "pickle-4ai-hub/1.0"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return {"ok": resp.status == 200, "status": resp.status}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": type(exc).__name__}
