# -*- coding: utf-8 -*-
"""강화학습 보상 rl_4ai_reward — 9항목, 최대 9.0.

기존 오라클 강화학습(reward 9/9)과 같은 눈금을 쓴다. 9개 항목이 모두 1이면 9.0.

  1 quorum      4개 슬롯 중 몇이 이번 회차에 냈는가
  2 format      스키마를 온전히 통과한 제출 비율
  3 evidence    증거가 붙은 주장 비율
  4 consensus   참여 2명 이상 묶음의 평균 합의 점수
  5 canonical   기준본 지문(canonical_sha) 일치 비율
  6 conflict    열린 충돌이 없을수록 1
  7 freshness   24시간 안에 낸 제출 비율
  8 bridge      공용 브리지 동기화 성공(로컬 전용이면 0.5)
  9 selfcheck   개인정보 0건·단위 테스트 통과
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .schema import AGENTS

COMPONENTS = ("quorum", "format", "evidence", "consensus", "canonical",
              "conflict", "freshness", "bridge", "selfcheck")


def _ratio(n: float, d: float, default: float = 0.0) -> float:
    if d <= 0:
        return default
    return max(0.0, min(1.0, n / d))


def compute_reward(consensus: dict, submissions: list[dict], errors: int = 0,
                   bridge_ok: bool | None = None, selfcheck_ok: bool = True,
                   now: datetime | None = None) -> dict:
    stamp = now or datetime.now(timezone.utc)
    real = [s for s in submissions if s.get("mode") != "mock"]
    agents = {s["agent"] for s in real if s.get("agent") in AGENTS}
    quorum = len(agents) / len(AGENTS)

    accepted = len(submissions)
    format_score = _ratio(accepted, accepted + errors, 0.0)

    claims = [c for s in submissions for c in (s.get("claims") or [])]
    evidence = _ratio(sum(1 for c in claims if c.get("evidence")), len(claims), 0.0)

    cons = float(consensus.get("consensus_score") or 0.0)
    canon = float(consensus.get("canonical_alignment") or 0.0)
    clusters = max(1, len(consensus.get("clusters") or []))
    conflict = 1.0 - _ratio(len(consensus.get("conflicts") or []), clusters, 0.0)

    fresh = 0
    for s in submissions:
        try:
            dt = datetime.fromisoformat(str(s.get("created_at")))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            if (stamp - dt.astimezone(timezone.utc)) <= timedelta(hours=24):
                fresh += 1
        except (TypeError, ValueError):
            continue
    freshness = _ratio(fresh, accepted, 0.0)

    bridge = 0.5 if bridge_ok is None else (1.0 if bridge_ok else 0.25)
    selfchk = 1.0 if selfcheck_ok else 0.0

    comps = {
        "quorum": round(quorum, 3),
        "format": round(format_score, 3),
        "evidence": round(evidence, 3),
        "consensus": round(cons, 3),
        "canonical": round(canon, 3),
        "conflict": round(conflict, 3),
        "freshness": round(freshness, 3),
        "bridge": round(bridge, 3),
        "selfcheck": round(selfchk, 3),
    }
    score = round(sum(comps.values()), 3)
    return {
        "rl_4ai_reward": score,
        "max": float(len(COMPONENTS)),
        "components": comps,
        "live_agents": sorted({s["agent"] for s in submissions if s.get("mode") == "live"}),
        "mock_agents": sorted({s["agent"] for s in submissions if s.get("mode") == "mock"}),
        "local_agents": sorted({s["agent"] for s in submissions if s.get("mode") == "local"}),
    }
