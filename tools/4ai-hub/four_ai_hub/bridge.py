# -*- coding: utf-8 -*-
"""공용 HTTPS 브리지(Cloudflare Worker `/4ai/*`) 클라이언트 — 오라클이 밖을 향해 폴링한다.

오라클은 인바운드 포트를 열지 않는다. Worker 가 AI 제출을 모아 두면 오라클이 10분마다 가져오고
합의 결과를 다시 올린다. 토큰은 `~/.4ai-keys.env` 에만 있다.

  FOURAI_BRIDGE_URL=https://pickle-fleet-hub.watersun79.workers.dev
  FOURAI_ORACLE_TOKEN=...
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.error
from datetime import datetime, timezone
import urllib.parse
import urllib.request
from pathlib import Path

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters.base import load_keys  # noqa: E402
from .schema import now_iso, parse_iso, validate_submission
from .store import HubStore, _atomic_write

TIMEOUT = 20
# 바뀐 것이 없어도 이 간격마다 한 번은 올린다 — 보는 쪽이 허브가 살아 있는지 `pipeline_at` 으로 안다.
HEARTBEAT_S = 30 * 60
GUIDE_GAP_S = 60 * 60  # 참여 안내는 바뀌어도 한 시간에 한 번까지만 올린다(KV 쓰기 아낌)
# 올릴 때마다 바뀌지만 내용은 아닌 필드 — 지문에서 뺀다.
# usage(four_ai_hub/usage.py): 숫자만 바뀌었다고 다시 올리지 않는다 — 다른 내용 · 30분 심장 박동 때 함께 간다.
VOLATILE_FIELDS = ("pipeline_at", "usage")


def state_fingerprint(state: dict | None) -> str:
    core = {k: v for k, v in (state or {}).items() if k not in VOLATILE_FIELDS}
    raw = json.dumps(core, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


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


def _lean_allows(root, age) -> bool:
    try:
        from . import heal as H
        return H.publish_allowed(root, age)
    except Exception:  # noqa: BLE001 - 치유 상태를 못 읽으면 예전처럼 올린다
        return True


class Bridge:
    def __init__(self, store: HubStore, keys_path=None):
        self.store = store
        self.keys_path = keys_path
        self.url, self.token = _config(keys_path)
        self.state_path = store.root / "bridge-state.json"
        self.last_health: dict | None = None  # 이번 실행에서 마지막으로 읽은 /4ai/health(피클 받기 pickle_ack 등)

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

    def _read_mark(self) -> dict:
        try:
            row = json.loads(self.state_path.read_text(encoding="utf-8"))
            return row if isinstance(row, dict) else {}
        except (OSError, ValueError):
            return {}

    def queued(self) -> int | None:
        """Worker 큐에 쌓인 제출 수 — `/4ai/health` 읽기만 쓴다(KV 쓰기 0). 모르면 None."""
        status, data, _err = _request("GET", f"{self.url}/4ai/health", self.token)
        if status == 200 and isinstance(data, dict):
            self.last_health = data
            n = data.get("queued")
            if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
                return n
        return None

    def pull(self, limit: int = 50) -> dict:
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        # Worker 의 `/4ai/inbox?ack=1` 은 꺼낼 것이 없어도 큐 키를 다시 쓴다(KV 쓰기 1건).
        # 10분마다 부르면 하루 144건 — 무료 한도(1,000/일)의 14%. 큐가 비었으면 부르지 않는다.
        if self.queued() == 0:
            self._mark(ok=True, last_pull=now_iso(), pulled=0, pull_skipped="empty")
            return {"ok": True, "added": 0, "rejected": [], "skipped": "empty"}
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

    def publish(self, state: dict | None = None, force: bool = False) -> dict:
        """합의 상태를 Worker 에 올린다 — 내용이 바뀌었을 때만(+ HEARTBEAT_S 마다 한 번).

        Worker 는 올릴 때마다 KV 를 2건 쓴다(state · history). 10분 크론이 매번 올리면 하루 288건인데,
        차례가 30분 시한을 기다리는 동안은 `pipeline_at` 시각만 바뀐다. 그 시각만 다른 상태는 다시
        올리지 않는다. 올리기에 실패하면 지문을 남기지 않아 다음 실행이 다시 올린다.
        """
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        state = state or self.store.state()
        fp = state_fingerprint(state)
        mark = self._read_mark()
        last_ok = parse_iso(str(mark.get("last_push_ok_at") or ""))
        age = (None if last_ok is None else
               (datetime.now(timezone.utc) - last_ok.astimezone(timezone.utc)).total_seconds())
        fresh = age is not None and 0 <= age < HEARTBEAT_S  # 시계가 뒤로 가 있으면 새로 올린다
        if not force and mark.get("published_fp") == fp and fresh:
            self._mark(push_skipped="unchanged", last_push_skip=now_iso())
            return {"ok": True, "status": None, "error": None, "skipped": "unchanged"}
        if not force and not _lean_allows(self.store.root, age):
            # 자가 치유(four_ai_hub.heal): KV 무료 쓰기가 바닥난 뒤 24시간은 바뀌어도 20분에 한 번만 올린다.
            # 지문을 남기지 않으므로 20분이 지나면 다음 회차가 최신 상태를 올린다.
            self._mark(push_skipped="lean", last_push_skip=now_iso())
            return {"ok": True, "status": None, "error": None, "skipped": "lean"}
        status, data, err = _request("POST", f"{self.url}/4ai/state", self.token, {"state": state})
        ok = status == 200
        row = {"ok": ok, "last_push": now_iso(), "error": None if ok else (err or f"http_{status}"),
               "pushed_round": state.get("round_id"), "push_skipped": None}
        if ok:
            row.update(published_fp=fp, last_push_ok_at=now_iso(), push_fail_streak=0)
        else:
            row["push_fail_streak"] = int(mark.get("push_fail_streak") or 0) + 1
        self._mark(**row)
        return {"ok": ok, "status": status, "error": err}

    def push_guide(self, markdown: str) -> dict:
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        status, _data, err = _request("POST", f"{self.url}/4ai/guide", self.token,
                                      {"markdown": markdown[:60_000]})
        return {"ok": status == 200, "status": status, "error": err}

    def publish_guide(self, markdown: str) -> dict:
        """참여 안내가 바뀌었을 때만 `/4ai/guide` 에 올린다 — 회차마다 불러도 요청 0(지문이 같으면).

        guide.py 를 고쳐 머지하면 자가 갱신 뒤 다음 회차가 알아서 올린다(사람 · 피클 손 0).
        실패하면 지문을 남기지 않아 한 시간 뒤 다시 시도한다.
        """
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        fp = hashlib.sha256(markdown[:60_000].encode("utf-8")).hexdigest()[:16]
        mark = self._read_mark()
        if mark.get("guide_fp") == fp:
            return {"ok": True, "skipped": "unchanged"}
        last = parse_iso(str(mark.get("guide_try_at") or ""))
        if last is not None:
            age = (datetime.now(timezone.utc) - last.astimezone(timezone.utc)).total_seconds()
            if 0 <= age < GUIDE_GAP_S:
                return {"ok": True, "skipped": "recent"}
        res = self.push_guide(markdown)
        row = {"guide_try_at": now_iso(), "guide_error": None if res.get("ok") else res.get("error") or f"http_{res.get('status')}"}
        if res.get("ok"):
            row["guide_fp"] = fp
        self._mark(**row)
        return res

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
