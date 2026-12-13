#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""oracle-webcheck API — 브라우저(Lightpanda 먼저 · 안 되면 헤드리스 Chromium)가 되는지 HTTP 로 묻는 가벼운 서버(FastAPI · uvicorn).

  GET /health/browser                              헤더 X-API-Key 필수 — https://example.com, 제목 "Example Domain" 확인
  GET /health/browser?url=…&expect_title=…         다른 주소(기대 제목은 선택)
  → 200 {"status": "ok", "http_code": 200, "title": "Example Domain", "elapsed_sec": 1.2, "engine": "lightpanda", ...}
  → 502 {"status": "error", "error": "...", ...}    브라우저 · 사이트가 안 될 때
  → 400 막힌 주소(사설 · 루프백 · 메타데이터) · 401 키가 없거나 틀림 · 429 다른 확인이 도는 중
  GET /health                                       헤더 X-API-Key 필수 — 서버만 살아 있는지(브라우저 안 띄움)

키: ~/.4ai-keys.env 의 ORACLE_WEBCHECK_API_KEY(설치 스크립트가 처음 한 번 만든다 — 출력 · 로그에 쓰지 않는다).
  ORACLE_WEBCHECK_KEYS_FILE 로 파일을 바꾼다. 키가 없으면 서버는 뜨되 모든 요청을 503 으로 거절한다.
열리는 곳: ORACLE_WEBCHECK_HOST(기본 127.0.0.1) : ORACLE_WEBCHECK_PORT(기본 8790).
  허브 규칙대로 호기에 인바운드 포트를 열지 않는다 — 밖에서 직접 부르려면 HOST=0.0.0.0 과 함께
  OCI 보안 목록 · iptables 에서 그 포트를 열어야 한다(사람이 정한다).
브라우저는 한 번에 하나만(952MB 호기). 확인 한 번은 oracle_webcheck.py 를 따로 띄워(--json, 엔진 auto)
  시한이 지나면 그 프로세스 나무를 통째로 끝낸다 — 서버에 Chromium 이 남지 않는다.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parent
if str(HUB) not in sys.path:
    sys.path.insert(0, str(HUB))

KEY_NAME = "ORACLE_WEBCHECK_API_KEY"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8790
CHECK_TIMEOUT_S = 45
DEFAULT_URL = "https://example.com"
BUSY_WAIT_S = 15.0       # 다른 확인이 끝나기를 이만큼 기다리고 안 되면 429(busy)
RATE_PER_MIN = 20
MAX_URL = 2000


def keys_file(environ=None) -> Path:
    env = os.environ if environ is None else environ
    return Path(env.get("ORACLE_WEBCHECK_KEYS_FILE") or "~/.4ai-keys.env").expanduser()


def load_key(environ=None) -> str:
    """KEY=값 줄에서 키 하나. 따옴표는 벗긴다. 없으면 ''."""
    try:
        text = keys_file(environ).read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        k, sep, v = line.partition("=")
        if sep and k.strip() == KEY_NAME:
            return v.strip().strip("'\"")
    return ""


def key_ok(given: str | None, expected: str) -> bool:
    if not expected or not given:
        return False
    return hmac.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))


def check_cmd(url: str, timeout_s: float = CHECK_TIMEOUT_S, expect_title: str | None = None) -> list[str]:
    """엔진 auto(Lightpanda 먼저) — 사설 주소는 늘 막힌다. 스크린샷 없음."""
    cmd = [sys.executable, "-I", str(HERE / "oracle_webcheck.py"), url, "--json", "--no-screenshot",
           "--block-private", "--engine", "auto", "--timeout", str(int(timeout_s))]
    if expect_title:
        cmd += ["--expect-title", expect_title]
    return cmd


def parse_result(stdout: str, returncode: int | None, elapsed: float) -> dict:
    lines = [ln for ln in (stdout or "").strip().splitlines() if ln.strip()]
    try:
        res = json.loads(lines[-1])
        if isinstance(res, dict):
            return res
    except (ValueError, IndexError):
        pass
    return {"status": "error", "http_code": None, "title": None, "elapsed_sec": round(elapsed, 2),
            "error": f"check_failed:rc={returncode}"}


def http_status(res: dict) -> int:
    if res.get("status") == "ok":
        return 200
    err = str(res.get("error") or "")
    if err.startswith(("blocked:", "scheme")):
        return 400
    return 502


def public_view(res: dict) -> dict:
    keep = ("status", "http_code", "title", "elapsed_sec", "engine", "url", "final_url", "error", "partial",
            "peak_mb", "fallback", "expect_title", "total_sec")
    return {k: res[k] for k in keep if k in res}


class Limiter:
    """1분 창에 RATE_PER_MIN 번까지(키를 가진 쪽도 브라우저를 쉬지 않고 돌리지 못하게)."""

    def __init__(self, per_min: int = RATE_PER_MIN, clock=time.monotonic):
        self.per_min, self.clock, self.hits = per_min, clock, []

    def allow(self) -> bool:
        t = self.clock()
        self.hits = [h for h in self.hits if t - h < 60]
        if len(self.hits) >= self.per_min:
            return False
        self.hits.append(t)
        return True


async def run_check(url: str, expect_title: str | None = None, timeout_s: float = CHECK_TIMEOUT_S) -> dict:
    t0 = time.monotonic()
    proc = await asyncio.create_subprocess_exec(
        *check_cmd(url, timeout_s, expect_title), stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, cwd=str(HERE), start_new_session=True)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s + 8)
    except asyncio.TimeoutError:
        try:
            from four_ai_hub import reaper
            reaper.kill_tree(proc.pid, wait_s=1.0)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()
        return {"status": "error", "url": url, "http_code": None, "title": None,
                "elapsed_sec": round(time.monotonic() - t0, 2), "error": "timeout"}
    return parse_result(out.decode("utf-8", "replace"), proc.returncode, time.monotonic() - t0)


def create_app(environ=None, checker=run_check):
    from fastapi import FastAPI, Header, Query
    from fastapi.responses import JSONResponse

    app = FastAPI(title="oracle-webcheck", docs_url=None, redoc_url=None, openapi_url=None)
    lock = asyncio.Lock()
    limiter = Limiter()
    state = {"key": load_key(environ), "key_at": time.monotonic()}

    def current_key() -> str:
        # 키 파일을 바꿔도 서버를 다시 띄우지 않게 — 1분에 한 번 다시 읽는다
        if time.monotonic() - state["key_at"] > 60:
            state["key"], state["key_at"] = load_key(environ), time.monotonic()
        return state["key"]

    def deny(x_api_key: str | None):
        expected = current_key()
        if not expected:
            return JSONResponse({"status": "error", "error": "api_key_not_configured"}, status_code=503)
        if not key_ok(x_api_key, expected):
            return JSONResponse({"status": "error", "error": "unauthorized"}, status_code=401)
        return None

    @app.get("/health")
    async def health(x_api_key: str | None = Header(default=None)):
        bad = deny(x_api_key)
        if bad is not None:
            return bad
        return {"status": "ok", "busy": lock.locked()}

    @app.get("/health/browser")
    async def health_browser(url: str = Query(default=DEFAULT_URL, max_length=MAX_URL),
                             expect_title: str | None = Query(default=None, max_length=200),
                             x_api_key: str | None = Header(default=None)):
        bad = deny(x_api_key)
        if bad is not None:
            return bad
        if not limiter.allow():
            return JSONResponse({"status": "error", "error": "rate_limited"}, status_code=429)
        try:
            await asyncio.wait_for(lock.acquire(), timeout=BUSY_WAIT_S)
        except asyncio.TimeoutError:
            return JSONResponse({"status": "error", "error": "busy"}, status_code=429)
        try:
            res = await checker(url, expect_title)
        finally:
            lock.release()
        return JSONResponse(public_view(res), status_code=http_status(res))

    return app


def main() -> int:
    import uvicorn
    host = os.environ.get("ORACLE_WEBCHECK_HOST") or DEFAULT_HOST
    port = int(os.environ.get("ORACLE_WEBCHECK_PORT") or DEFAULT_PORT)
    uvicorn.run(create_app(), host=host, port=port, log_level="warning", access_log=False, workers=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
