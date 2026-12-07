# -*- coding: utf-8 -*-
"""Neon(Postgres) — 표준 라이브러리만으로 쓰는 SQL-over-HTTP 와, 그 위의 지휘봉(baton).

왜 HTTP 인가
  오라클 1GB 호기는 표준 라이브러리만 쓴다(psycopg 없음). Neon 은 Postgres 질의를 HTTPS 로 받는다.
  형식은 공식 드라이버 @neondatabase/serverless 1.2.2 의 소스에서 옮겼다:
    POST https://api.<엔드포인트 호스트의 첫 칸을 뺀 나머지>/sql
    헤더  Neon-Connection-String: <연결 문자열> · Neon-Raw-Text-Output: true · Neon-Array-Mode: true
    본문  {"query": "...", "params": [...]}  또는 묶음(한 거래) {"queries": [{...}, ...]}
    응답  {"fields": [{"name": ...}], "rows": [[문자열, ...]], "rowCount": n, "command": "..."}
          묶음은 {"results": [위 형식, ...]} · 오류는 HTTP 400 + {"message", "code"}

비용(무료 한도 월 100 CU-시간)
  질의 한 번에 연산 노드가 깨어나 약 5분 뒤에 잠든다. 10분마다 두 호기가 부르면 하루 종일 깨어 있어
  한도를 넘는다. 그래서 지휘봉은 길게(TTL 40분) 잡고 20분마다만 갱신한다 — 대기 호기는 1호기가
  조용할 때만 Neon 을 부른다(four_ai_hub/lease.py).

비밀
  연결 문자열(비밀번호 포함)은 헤더로만 보낸다. 오류 · 로그 · 예외 메시지에 절대 넣지 않는다.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .baton import Baton
from .store import clock

TIMEOUT = 15


class NeonError(Exception):
    """Neon 호출 실패 — 메시지에는 종류만(연결 문자열 · 질의 값 없음)."""


def endpoint_for(conn_str: str) -> str:
    host = urlsplit(conn_str).hostname or ""
    if not host:
        raise NeonError("bad_connection_string")
    return "https://" + re.sub(r"^[^.]+\.", "api.", host) + "/sql"


def _param(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _rows(result: dict) -> list[dict]:
    names = [f.get("name") for f in (result.get("fields") or [])]
    out = []
    for row in result.get("rows") or []:
        if isinstance(row, dict):
            out.append(row)
        else:
            out.append(dict(zip(names, row)))
    return out


class Neon:
    def __init__(self, conn_str: str, *, endpoint: str | None = None, timeout: float = TIMEOUT,
                 opener=None):
        self._conn = conn_str
        self.endpoint = endpoint or endpoint_for(conn_str)
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen

    def _post(self, body: dict, batch: bool) -> dict:
        headers = {"Content-Type": "application/json", "Neon-Connection-String": self._conn,
                   "Neon-Raw-Text-Output": "true", "Neon-Array-Mode": "true",
                   "User-Agent": "pickle-resilience/1.0"}
        if batch:
            headers["Neon-Batch-Isolation-Level"] = "Serializable"
        req = urllib.request.Request(self.endpoint, data=json.dumps(body).encode("utf-8"),
                                     headers=headers, method="POST")
        try:
            with self._open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = ""
            if exc.code == 400:
                try:
                    data = json.loads(exc.read(4000).decode("utf-8", "replace"))
                    detail = f":{data.get('code') or ''}:{str(data.get('message') or '')[:160]}"
                except (ValueError, OSError):
                    pass
            raise NeonError(f"http_{exc.code}{detail}") from None
        except (OSError, ValueError) as exc:
            raise NeonError(type(exc).__name__) from None

    def query(self, sql: str, params=()) -> list[dict]:
        data = self._post({"query": sql, "params": [_param(p) for p in params]}, batch=False)
        return _rows(data)

    def batch(self, items) -> list[list[dict]]:
        """여러 질의를 한 거래로(연산 노드를 한 번만 깨운다)."""
        body = {"queries": [{"query": sql, "params": [_param(p) for p in params]} for sql, params in items]}
        data = self._post(body, batch=True)
        results = data.get("results")
        if not isinstance(results, list):
            raise NeonError("bad_batch_result")
        return [_rows(r) for r in results]


# ---------------------------------------------------------------- 지휘봉(baton.py 와 같은 규칙)

BATON_SCHEMA = ("CREATE TABLE IF NOT EXISTS res_baton (name TEXT PRIMARY KEY, holder TEXT NOT NULL, "
                "term BIGINT NOT NULL, expires_at DOUBLE PRECISION NOT NULL, "
                "updated_at DOUBLE PRECISION NOT NULL)")

# 한 문장으로 원자적: 비었으면 term 1 · 내 것이 살아 있으면 같은 term 으로 연장 · 만료면 term+1.
# 남의 살아 있는 지휘봉이면 WHERE 가 막아 아무 줄도 돌려주지 않는다.
_ACQUIRE = ("INSERT INTO res_baton (name, holder, term, expires_at, updated_at) VALUES ($1, $2, 1, $3, $4) "
            "ON CONFLICT (name) DO UPDATE SET "
            "term = CASE WHEN res_baton.holder = excluded.holder AND res_baton.expires_at > excluded.updated_at "
            "THEN res_baton.term ELSE res_baton.term + 1 END, "
            "holder = excluded.holder, expires_at = excluded.expires_at, updated_at = excluded.updated_at "
            "WHERE res_baton.holder = excluded.holder OR res_baton.expires_at <= excluded.updated_at "
            "RETURNING holder, term, expires_at")
_CURRENT = "SELECT holder, term, expires_at FROM res_baton WHERE name = $1"
_RENEW = ("UPDATE res_baton SET expires_at = $1, updated_at = $2 "
          "WHERE name = $3 AND holder = $4 AND term = $5 AND expires_at > $2 RETURNING term")
_RELEASE = ("UPDATE res_baton SET expires_at = $1, updated_at = $1 "
            "WHERE name = $2 AND holder = $3 AND term = $4 RETURNING term")


def _baton(name: str, row: dict) -> Baton:
    return Baton(name, row["holder"], int(row["term"]), float(row["expires_at"]))


def acquire(db: Neon, agent: str, *, name: str, ttl_s: float, now: float | None = None) -> Baton | None:
    t = clock(now)
    _schema, rows = db.batch([(BATON_SCHEMA, ()), (_ACQUIRE, (name, agent, t + ttl_s, t))])
    return _baton(name, rows[0]) if rows else None


def current(db: Neon, *, name: str) -> Baton | None:
    rows = db.query(_CURRENT, (name,))
    return _baton(name, rows[0]) if rows else None


def renew(db: Neon, agent: str, term: int, *, name: str, ttl_s: float, now: float | None = None) -> bool:
    t = clock(now)
    return bool(db.query(_RENEW, (t + ttl_s, t, name, agent, int(term))))


def release(db: Neon, agent: str, term: int, *, name: str, now: float | None = None) -> bool:
    t = clock(now)
    return bool(db.query(_RELEASE, (t, name, agent, int(term))))
