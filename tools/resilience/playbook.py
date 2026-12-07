# -*- coding: utf-8 -*-
"""해결책 기록과 해결 사다리 — 한 번 고친 문제는 다음부터 AI 없이(토큰 0) 고친다.

사다리(아래부터): playbook(기록된 해결책) → 작은 무료 모델 → 다른 AI → Claude → 사람.
각 칸은 한도 장부에 자리가 있을 때만 오른다. 같은 칸은 한 문제에 한 번만 시도한다.

안전 등급
  auto            바로 실행(재시작·재시도·AI 교체·잠금 풀기 등 되돌리기 쉬운 것)
  test_then_auto  2호기에서 시험 통과 뒤 적용, 나빠지면 자동 되돌림(설정·프롬프트·작은 코드)
  human           사람 승인(그 밖의 모든 것 — 데이터 삭제, 비밀값, 결제, 외부 발송, 병합 등)
목록에 없는 행동은 human 이다.
"""
from __future__ import annotations

import hashlib
import re

from . import quota as Q
from .store import clock, tx

DEFAULT_LADDER = ("playbook", "gemini_flash_lite", "workers_ai_gpt_oss", "copilot_claude", "human")

AUTO = frozenset({"restart_service", "retry", "rotate_logs", "clear_cache", "switch_provider",
                  "adjust_routing", "skip_turn", "release_lock"})
TEST_THEN_AUTO = frozenset({"edit_config", "edit_prompt", "small_code_change", "update_rule"})

_NORMALIZE = [
    (re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"), "<uuid>"),
    (re.compile(r"\d{4}-\d{2}-\d{2}[t ]\d{2}:\d{2}(:\d{2})?(\.\d+)?(z|[+-]\d{2}:?\d{2})?"), "<time>"),
    (re.compile(r"\b[0-9a-f]{7,64}\b"), "<hex>"),
    (re.compile(r"\d+(\.\d+)?"), "<n>"),
    (re.compile(r"\s+"), " "),
]


def signature(text: str, kind: str = "") -> str:
    """오류 문장에서 시각·번호·해시를 지운 '증상 지문'. 같은 증상이면 같은 지문."""
    s = text.lower()
    for pattern, repl in _NORMALIZE:
        s = pattern.sub(repl, s)
    s = s.strip()[:400]
    return hashlib.sha256(f"{kind}|{s}".encode("utf-8")).hexdigest()[:16]


def lookup(conn, sig: str) -> str | None:
    """믿을 만한 해결책만 돌려준다: 성공 1번 이상, 실패보다 성공이 많고, 실패 2번 미만."""
    row = conn.execute("SELECT fix, success, failure FROM playbook WHERE signature=?", (sig,)).fetchone()
    if row and row["success"] >= 1 and row["success"] > row["failure"] and row["failure"] < 2:
        return row["fix"]
    return None


def record(conn, sig: str, fix: str, ok: bool, *, now: float | None = None) -> None:
    """결과를 적는다. 다른 해결책이 성공하면 그것으로 바꾸고 점수를 새로 시작한다."""
    t = clock(now)
    with tx(conn):
        row = conn.execute("SELECT fix FROM playbook WHERE signature=?", (sig,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO playbook (signature, fix, success, failure, last_used) VALUES (?,?,?,?,?)",
                         (sig, fix, 1 if ok else 0, 0 if ok else 1, t))
        elif row["fix"] == fix:
            col = "success" if ok else "failure"
            conn.execute(f"UPDATE playbook SET {col}={col}+1, last_used=? WHERE signature=?", (t, sig))
        elif ok:
            conn.execute("UPDATE playbook SET fix=?, success=1, failure=0, last_used=? WHERE signature=?",
                         (fix, t, sig))


def next_rung(conn, limits: dict, sig: str, tried=(), ladder=DEFAULT_LADDER, *, now: float | None = None) -> str:
    """다음에 오를 칸. 기록된 해결책 → 한도 남은 AI → 사람."""
    tried = set(tried)
    for rung in ladder:
        if rung in tried:
            continue
        if rung == "playbook":
            if lookup(conn, sig):
                return rung
            continue
        if rung == "human":
            return rung
        if Q.room(conn, limits, rung, now=now):
            return rung
    return "human"


def safety_class(action: str) -> str:
    if action in AUTO:
        return "auto"
    if action in TEST_THEN_AUTO:
        return "test_then_auto"
    return "human"
