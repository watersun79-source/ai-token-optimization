# -*- coding: utf-8 -*-
"""답 저장소 — 같은 질문은 다시 묻지 않는다. 모든 AI 가 같은 저장소를 쓰므로
한 AI 가 받은 답을 다른 AI 도 토큰 없이 쓴다.

  · 열쇠 = 모델 + 공백을 정리한 질문의 sha256. 질문 원문은 저장하지 않는다.
  · 기한(ttl)이 지난 답은 쓰지 않는다 — 최신 정보가 필요한 질문은 ttl 을 짧게.
  · hits 로 얼마나 아꼈는지 센다(saved_calls).
"""
from __future__ import annotations

import hashlib
import re

from .store import clock, tx

_SPACES = re.compile(r"\s+")


def key_for(model: str, prompt: str) -> str:
    norm = _SPACES.sub(" ", prompt).strip()
    return hashlib.sha256(f"{model}\n{norm}".encode("utf-8")).hexdigest()


def get(conn, model: str, prompt: str, *, now: float | None = None) -> str | None:
    t = clock(now)
    key = key_for(model, prompt)
    with tx(conn):
        row = conn.execute("SELECT value FROM answer_cache WHERE key=? AND expires_at>?", (key, t)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE answer_cache SET hits=hits+1 WHERE key=?", (key,))
        return row["value"]


def put(conn, model: str, prompt: str, value: str, *, ttl_s: float = 7 * 86400, now: float | None = None) -> None:
    t = clock(now)
    with tx(conn):
        conn.execute("INSERT INTO answer_cache (key, model, value, created_at, expires_at) VALUES (?,?,?,?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value, created_at=excluded.created_at, "
                     "expires_at=excluded.expires_at", (key_for(model, prompt), model, value, t, t + ttl_s))


def prune(conn, *, now: float | None = None) -> int:
    with tx(conn):
        return conn.execute("DELETE FROM answer_cache WHERE expires_at<=?", (clock(now),)).rowcount


def saved_calls(conn) -> dict[str, int]:
    """모델별로 저장된 답 덕에 아낀 호출 수."""
    return {r["model"]: int(r["n"]) for r in
            conn.execute("SELECT model, SUM(hits) AS n FROM answer_cache GROUP BY model")}
