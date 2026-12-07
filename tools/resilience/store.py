# -*- coding: utf-8 -*-
"""공용 저장소 — 지휘봉·작업 대기열·한도 장부·해결책 기록·보낼 기록을 한 SQLite 파일에 둔다.

꼬임 방지의 바닥: 모든 '읽고 → 고치고 → 쓰기'는 tx() 안에서 BEGIN IMMEDIATE 로 쓰기 잠금을
먼저 잡는다. 그래서 두 프로세스(두 AI)가 동시에 지휘봉을 잡거나 같은 일을 가져가는 일이 없다.

Neon(Postgres)으로 옮길 때는 connect()·tx() 만 바꾼다(BEGIN + SELECT … FOR UPDATE).
나머지 SQL 은 표준 문법만 쓴다.
"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS baton (
  name TEXT PRIMARY KEY,
  holder TEXT NOT NULL,
  term INTEGER NOT NULL,
  expires_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL,
  owner TEXT,
  lock_until REAL NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  term INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT '',
  result TEXT,
  error TEXT,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tasks_state ON tasks(state, created_at);
CREATE TABLE IF NOT EXISTS quota (
  resource TEXT NOT NULL,
  window_key TEXT NOT NULL,
  used REAL NOT NULL,
  PRIMARY KEY (resource, window_key)
);
CREATE TABLE IF NOT EXISTS cooldown (
  resource TEXT PRIMARY KEY,
  window_key TEXT NOT NULL,
  until REAL NOT NULL,
  strikes INTEGER NOT NULL DEFAULT 0,
  reason TEXT NOT NULL DEFAULT '',
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS playbook (
  signature TEXT PRIMARY KEY,
  fix TEXT NOT NULL,
  success INTEGER NOT NULL DEFAULT 0,
  failure INTEGER NOT NULL DEFAULT 0,
  last_used REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS answer_cache (
  key TEXT PRIMARY KEY,
  model TEXT NOT NULL,
  value TEXT NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  hits INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS outbox (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  body TEXT NOT NULL,
  created_at REAL NOT NULL,
  synced_at REAL
);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    """저장소를 연다. 파일이면 WAL 로 — 읽기는 쓰기를 기다리지 않는다."""
    conn = sqlite3.connect(str(path), timeout=15, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    if str(path) != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def tx(conn: sqlite3.Connection):
    """쓰기 잠금을 먼저 잡는 거래. 안에서 예외가 나면 통째로 되돌린다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def clock(now: float | None) -> float:
    return time.time() if now is None else float(now)
