# -*- coding: utf-8 -*-
"""오라클 로컬 HTTP 진입점 — 127.0.0.1 에만 열고 토큰으로 쓰기를 막는다.

GET  /health                 인증 없음
GET  /guide                  4ai-join-guide.md
GET  /state                  지금의 합의 상태
GET  /read?topic=…           요약 뷰
GET  /memory                 승격된 장기 기억
GET  /bridge.md              SHARED_MEMORY 용 4줄 블록
POST /submit                 제출 1건 (토큰)
POST /round                  회차 1회 실행 (토큰)

토큰: `~/.4ai-keys.env` 의 FOURAI_LOCAL_TOKEN, 없으면 `<root>/.local-token`(600) 을 만들어 쓴다.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import service
if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters.base import load_keys  # noqa: E402
from .schema import MAX_BODY, validate_submission
from .store import HubStore


def ensure_token(root: Path, keys_path=None) -> str:
    tok = load_keys(keys_path).get("FOURAI_LOCAL_TOKEN", "")
    if tok:
        return tok
    path = root / ".local-token"
    try:
        tok = path.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    except OSError:
        pass
    tok = secrets.token_hex(24)
    path.write_text(tok + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    return tok


class Handler(BaseHTTPRequestHandler):
    server_version = "4ai-hub/1.0"
    store: HubStore
    token: str
    guide_text: str

    def log_message(self, fmt, *args):  # 조용히 — cron 로그만 남긴다
        return

    # ── util ──────────────────────────────────────────────────────────────
    def _send(self, code: int, obj, ctype: str = "application/json; charset=utf-8"):
        body = obj.encode("utf-8") if isinstance(obj, str) else \
            json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", ctype)
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _auth(self) -> bool:
        given = (self.headers.get("x-4ai-token") or "").strip()
        if not given:
            given = (self.headers.get("authorization") or "").replace("Bearer", "").strip()
        return bool(given) and secrets.compare_digest(given, self.token)

    def _body(self):
        try:
            length = int(self.headers.get("content-length") or 0)
        except ValueError:
            return None
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8", "replace"))
        except (ValueError, OSError):
            return None

    # ── routes ────────────────────────────────────────────────────────────
    def do_GET(self):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        if path == "/health":
            st = self.store.state()
            return self._send(200, {"ok": True, "round": st.get("round_id"),
                                    "reward": st.get("rl_4ai_reward"),
                                    "quorum": st.get("quorum")})
        if path == "/guide":
            return self._send(200, self.guide_text, "text/markdown; charset=utf-8")
        if path == "/state":
            return self._send(200, self.store.state() or {"ok": False, "reason": "no_round"})
        if path == "/read":
            topic = (parse_qs(url.query).get("topic") or [""])[0]
            return self._send(200, service.read_view(self.store, topic))
        if path == "/memory":
            return self._send(200, {"items": self.store.memory()[-50:]})
        if path == "/bridge.md":
            try:
                text = (self.store.root / "bridge.md").read_text(encoding="utf-8")
            except OSError:
                text = ""
            return self._send(200, text, "text/markdown; charset=utf-8")
        return self._send(404, {"error": "not_found"})

    def do_POST(self):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        if not self._auth():
            return self._send(401, {"error": "unauthorized"})
        body = self._body()
        if body is None:
            return self._send(400, {"error": "bad_body"})
        if path == "/submit":
            sub, errors, blocked = validate_submission(body)
            if sub is None:
                return self._send(422, {"ok": False, "errors": errors, "pii_blocked": blocked})
            counts = self.store.add_submissions([sub])
            return self._send(200, {"ok": True, "submission_id": sub["submission_id"],
                                    "queued": bool(counts["added"]),
                                    "duplicate": counts["duplicate"], "pii_blocked": blocked})
        if path == "/round":
            question = (body or {}).get("question") if isinstance(body, dict) else None
            result = service.run_round(self.store, question=question, allow_mock=True,
                                       bridge_ok=None, source="http")
            return self._send(200, result["record"])
        return self._send(404, {"error": "not_found"})


def make_server(store: HubStore, host: str = "127.0.0.1", port: int = 8788,
                keys_path=None, guide_text: str = "") -> ThreadingHTTPServer:
    token = ensure_token(store.root, keys_path)
    handler = type("BoundHandler", (Handler,), {
        "store": store, "token": token, "guide_text": guide_text or "# 4-AI hub\n",
    })
    httpd = ThreadingHTTPServer((host, int(port)), handler)
    httpd.daemon_threads = True
    return httpd
