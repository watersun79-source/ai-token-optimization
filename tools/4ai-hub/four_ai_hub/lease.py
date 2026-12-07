# -*- coding: utf-8 -*-
"""지휘 임대(lease) — 1호기가 조용하면 2호기가 회차를 이어받고, 1호기가 돌아오면 돌려준다.

왜
  회차(run_pipeline · 게시)는 1호기만 돌린다. 1호기가 죽으면 2호기는 Worker 의 옛 상태만 베껴 적어
  허브 전체가 멈췄다. 두 호기가 함께 돌면 게시가 엇갈린다(AI 끼리 꼬임). 그래서 '한 번에 한 곳만'을
  Neon 의 원자적 지휘봉(resilience.neon)으로 정한다.

규칙
  1호기(round 크론, primary_turn)
    · Neon 이 없으면 → 예전처럼 돈다.
    · 내 임대가 넉넉히 남았으면 → Neon 을 부르지 않고 돈다(연산 노드를 깨우지 않는다).
    · 갱신 때가 되면 acquire("h1") — 받으면 돈다 / 남(2호기)이 쥐고 있으면 대기 / Neon 오류면 그냥 돈다.
  2호기(mirror 크론, standby_turn)
    · 1호기가 Worker /status 에서 SILENT_S(20분) 넘게 조용할 때만 Neon 을 부른다 → acquire("h2").
    · 쥐고 있는 동안 회차를 돌리고(백그라운드, 겹침 잠금) 갱신한다.
    · 1호기 소식이 BACK_S(10분) 안으로 들어오면 release — 1호기가 다음 회차에 다시 잡는다.
    · Neon 이 없거나 죽었으면: 1호기가 20분 넘게 조용하고 Worker 상태도 50분 넘게 묵었을 때만
      혼자(solo) 돈다. 1호기 소식이 다시 오면 바로 멈춘다.

비용(Neon Free 월 100 CU-시간)
  질의 한 번 ≈ 0.25 CU × 5분 ≈ 0.021 CU-시간. 1호기는 TTL 60분 · 남은 시간 30분 미만일 때만 갱신 →
  하루 약 48번 ≈ 월 30 CU-시간. 한도 장부(neon_cu_hours)에 적고, 장부가 빨강이면 Neon 을 부르지 않는다.

비밀
  NEON_DATABASE_URL 은 키 파일(~/.4ai-keys.env)에서만 읽는다. 표시 · 로그 · 상태 파일에 넣지 않는다.

끄기: FOURAI_LEASE=0 (그러면 1호기는 늘 돌고 2호기는 늘 베끼기만 한다 — 예전 동작).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import ledger as L

LEASE_NAME = "hub-master"
TTL_S = 3600
RENEW_LEFT_S = 1800  # 남은 임대가 이보다 짧으면 갱신(= 30분마다 Neon 한 번)
SILENT_S = 1200  # Worker 의 침묵 기준(STALE_SEC)과 같다
BACK_S = 600  # 1호기 소식이 이만큼 안이면 '돌아왔다'
STATE_STALE_S = 3000  # Neon 없이 혼자 돌 때: Worker 상태가 이만큼 묵어야
NEON_WAKE_CU_H = 0.25 * 5 / 60
NEON_RESOURCE = "neon_cu_hours"
MARK = "lease.json"
_OFF = ("0", "false", "no", "off")


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_LEASE", "1")).strip().lower() not in _OFF


def _clock(now) -> float:
    return time.time() if now is None else float(now)


def read_mark(root) -> dict:
    try:
        data = json.loads((Path(root) / MARK).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_mark(root, mark: dict) -> None:
    path = Path(root) / MARK
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(mark, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def clear_mark(root, why: str, now: float) -> None:
    write_mark(root, {"holder": "", "term": 0, "expires_at": 0, "mode": "", "why": why, "at": now})


class NeonGate:
    """Neon 지휘봉에 닿는 얇은 문 — 연결 · 비용 기록 · 예산 확인. 없으면 configured() 가 False."""

    def __init__(self, store, keys_path=None, db=None, neon_mod=None, ledger=None):
        self.store = store
        self.db, self.N = db, neon_mod
        self.ledger = ledger if ledger is not None else L.open_ledger(store.root, store.repo())
        if self.db is None:
            url = _neon_url(keys_path)
            mod = neon_mod or _neon_module(store.repo())
            if url and mod is not None:
                try:
                    self.db, self.N = mod.Neon(url), mod
                except Exception:  # noqa: BLE001 - 연결 문자열이 이상하면 Neon 없음으로
                    self.db = None

    def configured(self) -> bool:
        return self.db is not None and self.N is not None

    def over_budget(self, now: float) -> bool:
        """한도 장부가 이번 달 Neon 몫을 다 썼다고 하면 True — 부르지 않는다."""
        lg = self.ledger
        if not lg or NEON_RESOURCE not in getattr(lg, "limits", {}):
            return False
        try:
            return not lg.Q.room(lg.conn, lg.limits, NEON_RESOURCE, NEON_WAKE_CU_H, now=now)
        except Exception:  # noqa: BLE001 - fail-open
            return False

    def _spent(self, now: float) -> None:
        lg = self.ledger
        if not lg or NEON_RESOURCE not in getattr(lg, "limits", {}):
            return
        try:
            lg.Q.record(lg.conn, lg.limits, NEON_RESOURCE, NEON_WAKE_CU_H, now=now)
        except Exception:  # noqa: BLE001 - fail-open
            pass

    def call(self, fn, *args, now: float, **kw):
        self._spent(now)
        return fn(self.db, *args, now=now, **kw)


def _neon_url(keys_path=None) -> str:
    try:
        from adapters.base import load_keys
        url = load_keys(keys_path).get("NEON_DATABASE_URL", "")
    except Exception:  # noqa: BLE001
        url = ""
    url = (url or "").strip()
    return url if url.startswith(("postgres://", "postgresql://")) else ""


def _neon_module(repo):
    """기준본 저장소의 tools/resilience/neon.py — 없으면 None(Neon 없음으로 돈다)."""
    try:
        tools = L._find_tools(repo)
        if tools is None or not (tools / "resilience" / "neon.py").is_file():
            return None
        import sys
        if str(tools) not in sys.path:
            sys.path.append(str(tools))
        from resilience import neon
        return neon
    except Exception:  # noqa: BLE001
        return None


def _neon_error(gate) -> type:
    return getattr(gate.N, "NeonError", Exception) if gate.N is not None else Exception


def _ttl(environ=None) -> float:
    env = os.environ if environ is None else environ
    try:
        return max(900.0, float(env.get("FOURAI_LEASE_TTL_S", TTL_S)))
    except (TypeError, ValueError):
        return float(TTL_S)


def _held(mark: dict, agent: str, t: float) -> bool:
    return mark.get("holder") == agent and float(mark.get("expires_at") or 0) > t


def primary_turn(store, *, keys_path=None, now=None, gate=None) -> dict:
    """1호기 — 이번 회차를 돌릴지. {"run": bool, "why": str, "term"?: int}"""
    t = _clock(now)
    if not enabled():
        return {"run": True, "why": "lease_off"}
    gate = gate or NeonGate(store, keys_path)
    if not gate.configured():
        return {"run": True, "why": "no_neon"}
    mark = read_mark(store.root)
    ttl = _ttl()
    if _held(mark, "h1", t) and float(mark["expires_at"]) - t > min(RENEW_LEFT_S, ttl / 2):
        return {"run": True, "why": "lease_fresh", "term": mark.get("term")}
    if gate.over_budget(t):
        return {"run": True, "why": "neon_budget"}
    try:
        b = gate.call(gate.N.acquire, "h1", name=LEASE_NAME, ttl_s=ttl, now=t)
    except _neon_error(gate):
        return {"run": True, "why": "neon_down"}  # 1호기는 기본 지휘자 — Neon 이 죽어도 멈추지 않는다
    if b is None:
        write_mark(store.root, {"holder": "other", "term": 0, "expires_at": 0, "mode": "standby",
                                "why": "other_holds", "at": t})
        return {"run": False, "why": "other_holds"}
    write_mark(store.root, {"holder": "h1", "term": b.term, "expires_at": b.expires_at, "mode": "neon",
                            "why": "acquired", "at": t})
    return {"run": True, "why": "lease_acquired", "term": b.term}


def standby_turn(store, *, h1_age_s, state_age_s=None, bridge_ok=True, keys_path=None,
                 now=None, gate=None) -> dict:
    """2호기 — 회차를 대신 돌릴지. h1_age_s: Worker /status 의 1호기 경과 초(모르면 None).

    state_age_s: Worker 에 게시된 상태(pipeline_at)의 경과 초(모르면 None).
    돌려주는 값 {"run": bool, "why": str, "mode"?: "neon"|"solo"}
    """
    t = _clock(now)
    if not enabled():
        return {"run": False, "why": "lease_off"}
    mark = read_mark(store.root)
    back = h1_age_s is not None and h1_age_s < BACK_S
    silent = h1_age_s is not None and h1_age_s > SILENT_S
    gate = gate or NeonGate(store, keys_path)

    if gate.configured() and not gate.over_budget(t):
        err = _neon_error(gate)
        ttl = _ttl()
        try:
            if _held(mark, "h2", t):
                if back:
                    gate.call(gate.N.release, "h2", int(mark.get("term") or 0), name=LEASE_NAME, now=t)
                    clear_mark(store.root, "handback", t)
                    return {"run": False, "why": "handback"}
                if float(mark["expires_at"]) - t <= min(RENEW_LEFT_S, ttl / 2):
                    if not gate.call(gate.N.renew, "h2", int(mark.get("term") or 0),
                                     name=LEASE_NAME, ttl_s=ttl, now=t):
                        clear_mark(store.root, "lease_lost", t)
                        return {"run": False, "why": "lease_lost"}
                    mark.update(expires_at=t + ttl, at=t, why="renewed")
                    write_mark(store.root, mark)
                return {"run": bridge_ok, "why": "holding" if bridge_ok else "bridge_unconfigured",
                        "mode": "neon", "term": mark.get("term")}
            if not silent:
                if mark.get("holder"):
                    clear_mark(store.root, "h1_alive", t)
                return {"run": False, "why": "h1_alive" if h1_age_s is not None else "h1_unknown"}
            if not bridge_ok:
                return {"run": False, "why": "bridge_unconfigured"}
            b = gate.call(gate.N.acquire, "h2", name=LEASE_NAME, ttl_s=ttl, now=t)
            if b is None:
                return {"run": False, "why": "h1_lease_live"}  # 1호기가 아직 임대를 갱신하고 있다
            write_mark(store.root, {"holder": "h2", "term": b.term, "expires_at": b.expires_at,
                                    "mode": "neon", "why": "takeover", "at": t})
            return {"run": True, "why": "takeover", "mode": "neon", "term": b.term}
        except err:
            pass  # 아래의 Neon 없는 규칙으로

    # Neon 없음 · 죽음 · 예산 끝 — 보수적으로: 1호기도 Worker 상태도 오래 조용할 때만 혼자 돈다.
    solo = mark.get("holder") == "h2" and mark.get("mode") == "solo"
    if solo and not back and h1_age_s is not None and bridge_ok:
        return {"run": True, "why": "solo_holding", "mode": "solo"}
    if solo:
        clear_mark(store.root, "solo_end", t)
        return {"run": False, "why": "solo_end"}
    stale = state_age_s is None or state_age_s > STATE_STALE_S
    if silent and stale and bridge_ok:
        write_mark(store.root, {"holder": "h2", "term": 0, "expires_at": 0, "mode": "solo",
                                "why": "takeover_solo", "at": t})
        return {"run": True, "why": "takeover_solo", "mode": "solo"}
    if mark.get("holder") == "h2":
        clear_mark(store.root, "neon_down", t)
    return {"run": False, "why": "h1_alive" if not silent else ("state_fresh" if not stale else
                                                                 "bridge_unconfigured")}


def public(store, now=None) -> dict:
    """공개 상태용 짧은 요약 — 바뀔 때만 바뀌는 값(분 단위)만."""
    mark = read_mark(store.root)
    if not mark.get("holder"):
        return {}
    out = {"holder": mark.get("holder"), "mode": mark.get("mode") or ""}
    if mark.get("term"):
        out["term"] = int(mark["term"])
    return out
