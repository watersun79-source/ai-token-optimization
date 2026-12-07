# -*- coding: utf-8 -*-
"""작업 대기열 — 일은 잠그고 가져간다. 잠금에는 만료가 있어 멈춘 AI 의 일은 다른 AI 가 이어받는다.

꼬임 방지
  · 같은 id 는 한 번만 들어간다(enqueue 가 두 번 불려도 하나).
  · claim 은 쓰기 잠금 안에서 한 건을 골라 주인을 적는다 → 두 AI 가 같은 일을 동시에 못 가져간다.
  · complete·fail 은 '지금 주인'만 할 수 있다. 잠금이 만료돼 다른 AI 가 가져간 뒤
    늦게 끝난 옛 주인의 결과는 거절된다(결과 덮어쓰기 방지).
  · max_attempts 를 넘기면 dead 로 빼 둔다 — 같은 실패를 끝없이 반복하지 않는다.
"""
from __future__ import annotations

from .store import clock, tx

STATES = ("queued", "running", "done", "dead")


def enqueue(conn, task_id: str, kind: str, payload: str = "", *, max_attempts: int = 3,
            now: float | None = None) -> bool:
    """새 일을 넣는다. 이미 있는 id 면 아무것도 안 하고 False."""
    t = clock(now)
    with tx(conn):
        cur = conn.execute(
            "INSERT OR IGNORE INTO tasks (id, kind, payload, state, max_attempts, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)", (task_id, kind, payload, "queued", int(max_attempts), t, t))
        return cur.rowcount == 1


def claim(conn, agent: str, *, lock_s: float = 600, kinds: list[str] | None = None, term: int = 0,
          now: float | None = None) -> dict | None:
    """가장 오래된 일 한 건을 잠그고 가져간다. 잠금이 만료된 running 도 다시 가져갈 수 있다."""
    t = clock(now)
    with tx(conn):
        # 잠금이 만료됐는데 더 시도할 수 없는 일은 dead 로 뺀다.
        conn.execute("UPDATE tasks SET state='dead', error=COALESCE(error, 'lock_expired'), updated_at=? "
                     "WHERE state='running' AND lock_until<=? AND attempts>=max_attempts", (t, t))
        sql = ("SELECT id FROM tasks WHERE (state='queued' OR (state='running' AND lock_until<=?)) "
               "AND attempts<max_attempts")
        args: list = [t]
        if kinds:
            sql += " AND kind IN (%s)" % ",".join("?" * len(kinds))
            args.extend(kinds)
        sql += " ORDER BY created_at, id LIMIT 1"
        row = conn.execute(sql, args).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE tasks SET state='running', owner=?, lock_until=?, attempts=attempts+1, term=?, "
                     "updated_at=? WHERE id=?", (agent, t + lock_s, int(term), t, row["id"]))
        return dict(conn.execute("SELECT * FROM tasks WHERE id=?", (row["id"],)).fetchone())


def heartbeat(conn, task_id: str, agent: str, *, lock_s: float = 600, now: float | None = None) -> bool:
    """긴 일을 하는 동안 잠금을 늘린다. 이미 주인이 바뀌었으면 False — 하던 일을 멈춰야 한다."""
    t = clock(now)
    with tx(conn):
        cur = conn.execute("UPDATE tasks SET lock_until=?, updated_at=? WHERE id=? AND owner=? AND state='running'",
                           (t + lock_s, t, task_id, agent))
        return cur.rowcount == 1


def complete(conn, task_id: str, agent: str, result: str = "", *, now: float | None = None) -> bool:
    """지금 주인만 끝낼 수 있다."""
    t = clock(now)
    with tx(conn):
        cur = conn.execute("UPDATE tasks SET state='done', result=?, lock_until=0, updated_at=? "
                           "WHERE id=? AND owner=? AND state='running'", (result, t, task_id, agent))
        return cur.rowcount == 1


def fail(conn, task_id: str, agent: str, error: str, *, now: float | None = None) -> str | None:
    """실패를 적는다. 더 시도할 수 있으면 queued 로 돌리고, 아니면 dead. 주인이 아니면 None."""
    t = clock(now)
    with tx(conn):
        row = conn.execute("SELECT attempts, max_attempts FROM tasks WHERE id=? AND owner=? AND state='running'",
                           (task_id, agent)).fetchone()
        if row is None:
            return None
        state = "dead" if row["attempts"] >= row["max_attempts"] else "queued"
        conn.execute("UPDATE tasks SET state=?, owner=NULL, lock_until=0, error=?, updated_at=? WHERE id=?",
                     (state, error[:500], t, task_id))
        return state


def get(conn, task_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return dict(row) if row else None


def counts(conn) -> dict[str, int]:
    out = {s: 0 for s in STATES}
    for row in conn.execute("SELECT state, COUNT(*) AS n FROM tasks GROUP BY state"):
        out[row["state"]] = int(row["n"])
    return out
