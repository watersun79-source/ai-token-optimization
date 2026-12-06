#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pickle_turn.py — 4-AI 파이프라인의 4번(피클) 턴을 '차례가 열린 즉시' 이어서 완주한다.

왜
  파이프라인은 1 ChatGPT → 2 Claude → 3 Gemini → 4 피클 순서다. gemini_worker 가 3번을 무료
  API 로 수 초 만에 채워도 4번 피클 턴은 10분 크론(`4ai.py round --pipeline`)이 돌 때까지
  기다려서, 3/4 에서 최대 10분 멈춰 있었다. 이 모듈은 gemini 제출 직후 그 자리에서 4번을
  채워 4/4 완주를 수 초 안에 끝낸다.

무엇을 하나
  · `pipeline.json` 의 현재 차례가 `pickle` 이고 그 턴이 `waiting` 일 때만 움직인다.
    그 밖(턴 없음·완료·다른 AI 차례)이면 아무 것도 하지 않고 그대로 둔다.
  · 사람/다른 AI 가 허브 `/submit` 으로 올려 둔 pickle 제출(inbox, 이 파이프라인이 시작된 뒤
    것)이 아직 안 쓰였으면 그것을 먼저 쓴다 — 사람 제출을 덮지 않는다.
  · 없으면 PickleAdapter(로컬 분신, mode=local, 과금 0)가 기준본에서 근거를 골라 제출한다.
  · 제출은 `service.submit_pipeline_turn` 을 그대로 쓴다: 차례 검사·개인정보 치환·턴 기록·
    4/4 회차 계산(rl_4ai_reward)·기억 승격·브리지 게시가 모두 기존 코드 그대로 돈다.

경계
  · 파이프라인이 없거나 이미 completed 면 **새 파이프라인을 만들지 않는다**(반복 재계상 금지).
  · 자기 락(`pickle-turn.lock`, flock)으로 동시 실행을 막는다. worker.py·pickle-clone·
    gemini_worker·10분 크론과 파일·프로세스가 겹치지 않는다(자기 로그만 쓴다).
  · 실패해도 mock 으로 채우거나 파이프라인을 되돌리지 않는다 — 다음 폴링·크론이 이어받는다.
  · 전화·문자·메일·결제·광고 동의·공개 게시는 하지 않는다. 표준 라이브러리만 쓴다.

쓰는 법
  python3 pickle_turn.py                 # 한 번 점검·진행(차례가 아니면 idle)
  python3 pickle_turn.py --check         # 쓰지 않고 '지금 하면 무엇을 할지'만 본다
  python3 pickle_turn.py --json          # 결과를 JSON 한 줄로
  FOURAI_ROOT=/tmp/sandbox python3 pickle_turn.py    # 모래상자
환경변수
  FOURAI_ROOT(기본 ~/4ai-hub) · PICKLE_TURN_INBOX(기본 1: 사람 제출 먼저) ·
  PICKLE_TURN_LOCK(기본 <ROOT>/pickle-turn.lock)
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from adapters import pickle_adapter  # noqa: E402
from four_ai_hub import consensus as C  # noqa: E402
from four_ai_hub import memory  # noqa: E402
from four_ai_hub import pipeline as P  # noqa: E402
from four_ai_hub import service  # noqa: E402
from four_ai_hub.schema import now_iso  # noqa: E402
from four_ai_hub.store import HubStore  # noqa: E402

DEFAULT_ROOT = Path(os.environ.get("FOURAI_ROOT") or "~/4ai-hub").expanduser().resolve()
INBOX_MAX_AGE_H = 24
INBOX_LIMIT = 60
MAX_LOG = 256 * 1024


def _root(root: str | Path | None = None) -> Path:
    return Path(root).expanduser().resolve() if root else DEFAULT_ROOT


def _store(root: "HubStore | str | Path | None" = None) -> HubStore:
    """경로·HubStore 어느 쪽을 받아도 같은 store 로 — gemini_worker 는 이미 만든 store 를 넘긴다."""
    if isinstance(root, HubStore):
        return root
    return HubStore(_root(root))


def _lock_path(store: HubStore) -> Path:
    env = os.environ.get("PICKLE_TURN_LOCK")
    return Path(env).expanduser() if env else store.root / "pickle-turn.lock"


def _use_inbox() -> bool:
    return str(os.environ.get("PICKLE_TURN_INBOX", "1")).strip().lower() not in ("0", "false", "no", "off")


def log(store: HubStore, event: dict) -> None:
    row = dict(event)
    row.setdefault("at", now_iso())
    path = store.root / "pickle-turn.log"
    try:
        if path.exists() and path.stat().st_size > MAX_LOG:
            os.replace(path, path.with_suffix(".log.1"))
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- 락
class _Lock:
    """pickle 턴 전용 flock — 동시에 두 프로세스가 4번을 채우지 않게 한다."""

    def __init__(self, path: Path):
        self.path = path
        self.fh = None

    def acquire(self) -> bool:
        fh = open(self.path, "a+", encoding="utf-8")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self.fh = fh
        return True

    def release(self) -> None:
        if self.fh is None:
            return
        try:
            fcntl.flock(self.fh, fcntl.LOCK_UN)
        finally:
            self.fh.close()
            self.fh = None


# ---------------------------------------------------------------- 상태 판정
def _why_wait(p: dict | None) -> str:
    if not p:
        return "no_pipeline"
    if p.get("status") == "completed":
        return "pipeline_completed"
    agent = P.expected_agent(p)
    if agent != "pickle":
        return f"turn={agent}"
    turn = P.turn_for(p, "pickle")
    if not turn or turn.get("status") != "waiting":
        return f"pickle_status={turn and turn.get('status')}"
    return "ready"


def inspect(root: "HubStore | str | Path | None" = None) -> dict:
    """지금 상태만 읽는다(쓰기 없음)."""
    store = _store(root)
    p = P.PipelineStore(store.root).load()
    out = {"action": "idle", "why": _why_wait(p), "root": str(store.root)}
    if p:
        out["pipeline"] = {"id": p.get("id"), "status": p.get("status"),
                           "progress": (P.progress(p) if p.get("turns") else "0/4"),
                           "current": P.expected_agent(p)}
        queued = queued_pickle(store, p)
        out["queued_human_pickle"] = (queued or {}).get("submission_id")
    return out


# ---------------------------------------------------------------- 제안 만들기
def _handoff(store: HubStore, p: dict) -> dict:
    canonical = p.get("canonical_sha") or memory.canonical_sha(store.repo())
    subs = p.get("submissions") or []
    real = [s for s in subs if s.get("mode") in ("live", "local")]
    prev = subs[-1]["agent"] if subs else "gemini"
    return P.build_handoff(C.build_consensus(real), subs, prev, canonical, p.get("question", ""))


def queued_pickle(store: HubStore, p: dict) -> dict | None:
    """허브 `/submit` 으로 들어와 아직 안 쓴 '사람' pickle 제출(24시간) — 크론 run_pipeline 과 같은 규칙.

    이미 이 파이프라인에 기록된 제출(used·submissions)은 제외해 같은 제출을 두 번 세지 않는다.
    """
    used = {s.get("submission_id") for s in (p.get("submissions") or [])}
    used |= set(p.get("used") or [])
    rows = [sub for sub in store.latest_round_submissions(max_age_h=INBOX_MAX_AGE_H, limit=INBOX_LIMIT)
            if sub.get("agent") == "pickle" and sub.get("submission_id") not in used
            and sub.get("mode") != "mock"]  # mock 은 합의·보상에 안 세지므로 사람 제출로 치지 않는다
    return rows[-1] if rows else None


def propose(store: HubStore, p: dict) -> dict:
    """로컬 분신(과금 0) 제안 — 기준본 발췌를 근거로 붙인다."""
    canonical = p.get("canonical_sha") or memory.canonical_sha(store.repo())
    handoff = _handoff(store, p)
    payload = dict(handoff)
    payload["_text"] = P.handoff_text(handoff)
    adapter = pickle_adapter.PickleAdapter(store.repo())
    return adapter.propose(p.get("question", ""), canonical, handoff=payload)


# ---------------------------------------------------------------- 본체
def advance(root: "HubStore | str | Path | None" = None, use_inbox: bool | None = None,
            reason: str = "", write: bool = True) -> dict:
    """차례가 pickle 이면 지금 채워 3/4 → 4/4 를 끝낸다. 아니면 idle."""
    started = time.time()
    store = _store(root)
    ps = P.PipelineStore(store.root)
    p = ps.load()
    why = _why_wait(p)
    if why != "ready":
        return {"action": "idle", "why": why, "root": str(store.root),
                "sec": round(time.time() - started, 3)}

    lock = _Lock(_lock_path(store))
    if not lock.acquire():
        return {"action": "busy", "why": "another_pickle_turn_in_progress", "root": str(store.root),
                "sec": round(time.time() - started, 3)}
    try:
        # 락을 잡은 사이 다른 경로(크론·사람 제출)가 이 턴을 가져갔을 수 있다 — 다시 확인한다.
        fresh = ps.load()
        why = _why_wait(fresh)
        if why != "ready":
            return {"action": "idle", "why": f"under_lock:{why}", "root": str(store.root),
                    "sec": round(time.time() - started, 3)}

        want_inbox = _use_inbox() if use_inbox is None else use_inbox
        raw = queued_pickle(store, fresh) if want_inbox else None
        via = "inbox" if raw else "local"
        if raw is None:
            raw = propose(store, fresh)
        if not write:
            return {"action": "would_submit", "via": via, "claims": len(raw.get("claims") or []),
                    "question": fresh.get("question"), "root": str(store.root),
                    "sec": round(time.time() - started, 3)}

        try:
            result = service.submit_pipeline_turn(store, "pickle", raw)
        except ValueError as exc:  # 차례가 이미 바뀌었다(사람 제출·크론) — 덮지 않는다
            return {"action": "idle", "why": f"turn_taken:{str(exc)[:120]}", "root": str(store.root),
                    "sec": round(time.time() - started, 3)}

        if not result.get("ok"):
            out = {"action": "error", "error": "rejected", "detail": result.get("errors"),
                   "pii_blocked": result.get("pii_blocked"), "root": str(store.root),
                   "sec": round(time.time() - started, 3)}
            log(store, {"event": "submit_rejected", "via": via, "reason": reason, **out})
            return out

        final = result.get("state") or {}
        out = {
            "action": "completed" if final else "advanced",
            "via": via,
            "reason": reason,
            "progress": result.get("progress"),
            "submission_id": (result.get("turn") or {}).get("submission_id"),
            "claims": len(raw.get("claims") or []),
            "pii_blocked": result.get("pii_blocked"),
            "root": str(store.root),
            "sec": round(time.time() - started, 3),
        }
        if final:
            out.update({"round": final.get("round_id"), "reward": final.get("rl_4ai_reward"),
                        "quorum": final.get("quorum"), "consensus": final.get("consensus_score"),
                        "conflicts": len(final.get("conflicts") or [])})
        log(store, {"event": "pickle_turn", **out})
        return out
    finally:
        lock.release()


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="파이프라인 4번(피클) 턴 즉시 이어 완주")
    ap.add_argument("--root", default="", help="허브 루트(기본 $FOURAI_ROOT 또는 ~/4ai-hub)")
    ap.add_argument("--check", action="store_true", help="쓰지 않고 판정만")
    ap.add_argument("--inspect", action="store_true", help="파이프라인 상태만 읽기")
    ap.add_argument("--no-inbox", action="store_true", help="사람이 올린 제출을 쓰지 않고 로컬 분신으로")
    ap.add_argument("--json", action="store_true", help="JSON 한 줄로 출력")
    args = ap.parse_args(argv)

    if args.inspect:
        out = inspect(args.root or None)
    elif args.check:
        out = advance(args.root or None, use_inbox=not args.no_inbox, reason="cli-check", write=False)
    else:
        out = advance(args.root or None, use_inbox=not args.no_inbox, reason="cli")
    if args.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(f"{out.get('action')} · {out.get('why') or out.get('via')}"
              f" · {out.get('progress') or ''} · {out.get('sec')}s")
    return 0 if out.get("action") not in ("error",) else 1


if __name__ == "__main__":
    sys.exit(main())
