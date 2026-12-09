# -*- coding: utf-8 -*-
"""claude 차례의 예약 작업 경로가 꺼졌거나 잠들었으면 그 차례를 바로 넘긴다.

왜
  허브 안에 Claude 경로(API 키 · Copilot · 중계)가 없으면 claude 차례는 오라클 claude_fire_watcher 가
  Claude 예약 작업을 Fire 로 깨워 채운다. Claude Pro 가 2027-01-05 에 끝나면 Fire 가 더는 세션을 띄우지 못한다.
  그러면 파이프라인마다 claude 차례가 9분(no_fire) 또는 감시가 멈춘 경우 30분(시한)씩 선다.
  2026-12-08 에는 감시가 6시간 반 침묵해 같은 일이 실제로 있었다.

어떻게
  · 꺼짐(off) — 키 파일(또는 환경 변수) FOURAI_CLAUDE_ROUTINE=0, 또는 FOURAI_CLAUDE_ROUTINE_END=YYYY-MM-DD
    (그날 00:00 KST 부터 꺼짐). claude 차례를 열지 않고 `routine_off;skip_now` 로 바로 넘긴다.
  · 잠듦(dormant) — 끝난 파이프라인의 claude 차례가 Fire · 제출 없이(no_fire · overdue) 3번 넘게 연달아
    넘어갔고, 그중 가장 오래된 것이 6시간 넘게 지났다. 그 뒤로는 `routine_dormant;skip_now` 로 바로 넘긴다.
    6시간에 한 번은 예전처럼 차례를 연다(시험) — 예약 작업이 되살아나 한 번 내면 잠듦이 저절로 풀린다.
  · 허브 안에 Claude 경로가 켜져 있으면(adapters['claude'].available()) 여기는 보지 않는다.

  끝난 파이프라인 기록(pipelines.jsonl, four_ai_hub.digest)만 읽는다 — 토큰 · 호출 0. 실패해도 막지 않는다(None).
"""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from .schema import KST

DORMANT_MIN_FAILS = 3
DORMANT_AFTER_S = 6 * 3600
PROBE_EVERY_S = 6 * 3600
LOOKBACK_S = 48 * 3600
FAIL_KINDS = ("no_fire", "overdue")
IGNORED_KINDS = ("quota_paced", "quota_exhausted", "routine_dormant", "routine_off")
_OFF = ("0", "false", "no", "off")


def _setting(name: str, keys: dict | None) -> str:
    raw = os.environ.get(name)
    if raw is None and keys:
        raw = keys.get(name)
    return str(raw or "").strip()


def retired(keys: dict | None, now: float) -> bool:
    """사람이 끈 것 — FOURAI_CLAUDE_ROUTINE=0 또는 FOURAI_CLAUDE_ROUTINE_END 날(KST)부터."""
    if _setting("FOURAI_CLAUDE_ROUTINE", keys).lower() in _OFF:
        return True
    end = _setting("FOURAI_CLAUDE_ROUTINE_END", keys)
    if not end:
        return False
    try:
        return datetime.fromtimestamp(now, KST).date().isoformat() >= datetime.fromisoformat(end).date().isoformat()
    except ValueError:
        return False


def attempts(root, now: float) -> list[dict]:
    """최근 LOOKBACK_S 안에 끝난 파이프라인의 claude 차례 중 '예약 작업을 실제로 기다린' 것들, 새것부터.

    {"ok": bool, "at": 끝난 시각(초)} — 쉼 · 고르게 쓰기 · 여기서 넘긴 차례는 뺀다.
    """
    from . import digest as DG
    out = []
    for row in reversed(DG._rows(Path(root) / DG.PIPELINES)):
        end = DG._kst(row.get("completed_at"))
        if end is None:
            continue
        age = now - end.timestamp()
        if age > LOOKBACK_S:
            break
        if age < 0:
            continue
        turn = next((t for t in row.get("turns") or [] if t.get("agent") == "claude"), None)
        if turn is None:
            continue
        reason = str(turn.get("reason") or "")
        if turn.get("status") != "skipped":
            out.append({"ok": True, "at": end.timestamp()})
        elif reason.startswith(FAIL_KINDS):
            out.append({"ok": False, "at": end.timestamp()})
        # IGNORED_KINDS 와 그 밖의 이유(오류 등)는 판단에 넣지 않는다
    return out


def dormant(root, now: float) -> dict | None:
    """잠들었으면 {"fails", "since", "probe_due"} — 아니면 None."""
    fails = []
    for a in attempts(root, now):
        if a["ok"]:
            break
        fails.append(a["at"])
    if len(fails) < DORMANT_MIN_FAILS or now - min(fails) < DORMANT_AFTER_S:
        return None
    return {"fails": len(fails), "since": datetime.fromtimestamp(min(fails), KST).isoformat(timespec="minutes"),
            "probe_due": now - max(fails) >= PROBE_EVERY_S}


def decide(root, now: float, keys: dict | None = None) -> str | None:
    """claude 차례를 지금 바로 넘길 이유 — routine_off · routine_dormant, 아니면 None(예전처럼 연다)."""
    try:
        if retired(keys, now):
            return "routine_off"
        d = dormant(root, now)
        if d and not d["probe_due"]:
            return "routine_dormant"
    except Exception:  # noqa: BLE001 - fail-open: 판단을 못 하면 예전처럼 연다
        return None
    return None


def public(root, now: float, keys: dict | None = None) -> dict | None:
    """허브 상태용 — 평소(on)에는 None 이라 상태 지문이 그대로다."""
    try:
        if retired(keys, now):
            return {"state": "off"}
        d = dormant(root, now)
    except Exception:  # noqa: BLE001
        return None
    return {"state": "dormant"} if d else None  # since 는 48시간 창이 밀리며 바뀌어 싣지 않는다
