# -*- coding: utf-8 -*-
"""지휘봉 — 지휘자는 한 번에 하나, 지휘봉에는 만료 시각과 번호(term)가 붙는다.

규칙
  1. 지휘봉이 비었거나 만료됐을 때만 잡는다. 남의 지휘봉이 살아 있으면 못 잡는다.
  2. 주인이 바뀔 때마다 번호가 하나 오른다.
  3. 모든 지시에는 그때의 번호를 붙인다. fence_ok() 가 지금 번호와 다르거나 만료된 지시를 거절한다
     → 물러난 지휘자가 늦게 보낸 지시가 새 지휘자의 일을 덮지 못한다.
  4. 지휘자는 특정 AI 가 아니라 역할이다. choose() 가 순서표에서 지금 쓸 수 있는 첫 AI 를 고른다.

지휘봉은 반드시 '한 곳에서 원자적으로 바뀌는' 저장소에 둔다(Neon 또는 한 호기의 SQLite).
Cloudflare KV 처럼 퍼지는 데 수십 초 걸리는 곳에 두면 두 AI 가 동시에 잡을 수 있다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from .store import clock, tx

DEFAULT_NAME = "conductor"
DEFAULT_ORDER = ("pickle", "claude", "chatgpt", "gemini")


@dataclass(frozen=True)
class Baton:
    name: str
    holder: str
    term: int
    expires_at: float


def current(conn, name: str = DEFAULT_NAME) -> Baton | None:
    row = conn.execute("SELECT holder, term, expires_at FROM baton WHERE name=?", (name,)).fetchone()
    if row is None:
        return None
    return Baton(name, row["holder"], int(row["term"]), float(row["expires_at"]))


def acquire(conn, agent: str, *, name: str = DEFAULT_NAME, ttl_s: float = 3600,
            now: float | None = None) -> Baton | None:
    """지휘봉을 잡거나(빈/만료) 이어 잡는다(내 것). 남의 것이 살아 있으면 None."""
    t = clock(now)
    with tx(conn):
        row = conn.execute("SELECT holder, term, expires_at FROM baton WHERE name=?", (name,)).fetchone()
        if row is None:
            term = 1
            conn.execute("INSERT INTO baton (name, holder, term, expires_at, updated_at) VALUES (?,?,?,?,?)",
                         (name, agent, term, t + ttl_s, t))
        elif row["holder"] == agent and row["expires_at"] > t:
            term = int(row["term"])
            conn.execute("UPDATE baton SET expires_at=?, updated_at=? WHERE name=?", (t + ttl_s, t, name))
        elif row["expires_at"] <= t:
            term = int(row["term"]) + 1  # 만료 뒤에는 같은 AI 라도 새 번호 — 옛 지시를 끊는다
            conn.execute("UPDATE baton SET holder=?, term=?, expires_at=?, updated_at=? WHERE name=?",
                         (agent, term, t + ttl_s, t, name))
        else:
            return None
    return Baton(name, agent, term, t + ttl_s)


def renew(conn, agent: str, term: int, *, name: str = DEFAULT_NAME, ttl_s: float = 3600,
          now: float | None = None) -> bool:
    """살아 있는 내 지휘봉만 늘린다. 이미 만료됐으면 False — acquire() 로 새 번호를 받아야 한다."""
    t = clock(now)
    with tx(conn):
        cur = conn.execute(
            "UPDATE baton SET expires_at=?, updated_at=? WHERE name=? AND holder=? AND term=? AND expires_at>?",
            (t + ttl_s, t, name, agent, term, t))
        return cur.rowcount == 1


def release(conn, agent: str, term: int, *, name: str = DEFAULT_NAME, now: float | None = None) -> bool:
    """스스로 내려놓는다(한도 바닥·점검). 다음 AI 가 바로 잡을 수 있게 만료시킨다."""
    t = clock(now)
    with tx(conn):
        cur = conn.execute("UPDATE baton SET expires_at=?, updated_at=? WHERE name=? AND holder=? AND term=?",
                           (t, t, name, agent, term))
        return cur.rowcount == 1


def fence_ok(conn, term: int, *, name: str = DEFAULT_NAME, now: float | None = None) -> bool:
    """이 번호로 온 지시를 받아도 되나 — 지금 번호이고 아직 살아 있을 때만."""
    b = current(conn, name)
    return b is not None and b.term == int(term) and b.expires_at > clock(now)


def choose(order: Iterable[str] = DEFAULT_ORDER, available: Callable[[str], bool] = lambda _a: True) -> str | None:
    """순서표에서 지금 쓸 수 있는(한도·상태 정상) 첫 AI. 없으면 None — 사람이 깨운다."""
    for agent in order:
        if available(agent):
            return agent
    return None
