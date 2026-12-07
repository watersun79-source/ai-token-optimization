# -*- coding: utf-8 -*-
"""작업 대기열 — 일은 잠그고 가져간다. 잠금에는 만료가 있어 멈춘 AI 의 일은 다른 AI 가 이어받는다.

꼬임 방지
  · 같은 id 는 한 번만 들어간다(enqueue 가 두 번 불려도 하나).
  · claim 은 쓰기 잠금 안에서 한 건을 골라 주인을 적는다 → 두 AI 가 같은 일을 동시에 못 가져간다.
  · complete·fail 은 '지금 주인'만 할 수 있다. 잠금이 만료돼 다른 AI 가 가져간 뒤
    늦게 끝난 옛 주인의 결과는 거절된다(결과 덮어쓰기 방지).
  · max_attempts 를 넘기면 dead 로 빼 둔다 — 같은 실패를 끝없이 반복하지 않는다.

서로 돕기(상호 보완)
  · 막힌 AI 는 ask_help() 로 도움 요청을 올린다. 같은 증상이면 요청은 하나만 생긴다
    (여러 AI 가 같은 문제에 부딪혀도 도움 요청이 겹치지 않는다).
  · 이미 기록된 해결책이 있으면 요청을 올리지 않고 그 해결책을 바로 돌려준다(토큰 0).
  · help·verify 일은 올린 AI 가 직접 가져갈 수 없다 — 다른 AI 가 돕고, 다른 AI 가 검증한다.
"""
from __future__ import annotations

import json

from . import playbook as P
from .store import clock, tx

STATES = ("queued", "running", "done", "dead")
CROSS_KINDS = ("help", "verify")  # 올린 AI 말고 다른 AI 만 가져갈 수 있는 일


def enqueue(conn, task_id: str, kind: str, payload: str = "", *, max_attempts: int = 3, origin: str = "",
            now: float | None = None) -> bool:
    """새 일을 넣는다. 이미 있는 id 면 아무것도 안 하고 False."""
    t = clock(now)
    with tx(conn):
        cur = conn.execute(
            "INSERT OR IGNORE INTO tasks (id, kind, payload, state, max_attempts, origin, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)", (task_id, kind, payload, "queued", int(max_attempts), origin, t, t))
        return cur.rowcount == 1


def ask_help(conn, from_agent: str, problem: str, *, area: str = "", now: float | None = None) -> dict:
    """도움 요청. 기록된 해결책이 있으면 그것을, 없으면 증상당 하나뿐인 help 일을 만든다."""
    sig = P.signature(problem, area)
    known = P.lookup(conn, sig)
    if known:
        return {"signature": sig, "known_fix": known, "task_id": None, "created": False}
    task_id = f"help-{sig}"
    body = json.dumps({"from": from_agent, "area": area, "signature": sig, "excerpt": problem[:500]},
                      ensure_ascii=False, sort_keys=True)
    created = enqueue(conn, task_id, "help", body, origin=from_agent, now=now)
    return {"signature": sig, "known_fix": None, "task_id": task_id, "created": created}


def ask_verify(conn, task_id: str, producer: str, digest: str, *, now: float | None = None) -> str:
    """끝낸 일의 검증 요청. 만든 AI 는 가져갈 수 없다."""
    verify_id = f"verify-{task_id}"
    enqueue(conn, verify_id, "verify", json.dumps({"task": task_id, "producer": producer, "digest": digest[:500]},
                                                   ensure_ascii=False, sort_keys=True), origin=producer, now=now)
    return verify_id


def claim(conn, agent: str, *, lock_s: float = 600, kinds: list[str] | None = None, term: int = 0,
          now: float | None = None) -> dict | None:
    """가장 오래된 일 한 건을 잠그고 가져간다. 잠금이 만료된 running 도 다시 가져갈 수 있다."""
    t = clock(now)
    with tx(conn):
        # 잠금이 만료됐는데 더 시도할 수 없는 일은 dead 로 뺀다.
        conn.execute("UPDATE tasks SET state='dead', error=COALESCE(error, 'lock_expired'), updated_at=? "
                     "WHERE state='running' AND lock_until<=? AND attempts>=max_attempts", (t, t))
        sql = ("SELECT id FROM tasks WHERE (state='queued' OR (state='running' AND lock_until<=?)) "
               "AND attempts<max_attempts AND NOT (kind IN (%s) AND origin=?)" % ",".join("?" * len(CROSS_KINDS)))
        args: list = [t, *CROSS_KINDS, agent]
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
