# -*- coding: utf-8 -*-
"""보낼 기록(outbox) — 공용 저장소가 멈춘 동안 로컬에 쌓았다가, 살아나면 번호 순서대로 옮긴다.

  · 모든 기록에 고유 event_id. 같은 id 는 한 번만 들어간다 → 다시 옮겨도 두 번 반영되지 않는다.
  · sync() 는 옮긴 것만 synced 로 표시한다. 중간에 끊겨도 다음 sync() 가 남은 것부터 이어 간다.
"""
from __future__ import annotations

import json

from .store import clock, tx


def append(conn, event_id: str, kind: str, body, *, now: float | None = None) -> bool:
    text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False, sort_keys=True)
    with tx(conn):
        cur = conn.execute("INSERT OR IGNORE INTO outbox (event_id, kind, body, created_at) VALUES (?,?,?,?)",
                           (event_id, kind, text, clock(now)))
        return cur.rowcount == 1


def pending(conn, limit: int = 500) -> list[dict]:
    rows = conn.execute("SELECT * FROM outbox WHERE synced_at IS NULL ORDER BY seq LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def sync(src, dst, *, limit: int = 500, now: float | None = None) -> int:
    """src 의 안 옮긴 기록을 dst 로 옮긴다. 새로 들어간 건수를 돌려준다(이미 있던 것은 0으로 센다)."""
    t = clock(now)
    moved = 0
    for ev in pending(src, limit):
        with tx(dst):
            cur = dst.execute("INSERT OR IGNORE INTO outbox (event_id, kind, body, created_at, synced_at) "
                              "VALUES (?,?,?,?,?)", (ev["event_id"], ev["kind"], ev["body"], ev["created_at"], t))
            moved += cur.rowcount
        with tx(src):
            src.execute("UPDATE outbox SET synced_at=? WHERE event_id=?", (t, ev["event_id"]))
    return moved
