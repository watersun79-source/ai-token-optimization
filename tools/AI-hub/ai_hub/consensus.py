# -*- coding: utf-8 -*-
"""교차 합의 점수·충돌 감지 — 오라클이 4-AI 의견을 한 장으로 접는 계산기.

규칙(고정)
  1. 같은 key(없으면 유사도 ≥ 0.55)의 주장을 한 묶음(cluster)으로 모은다.
  2. 지지(support)·반박(refute) 무게 = confidence × 증거계수.
     증거계수: ref+sha256 있는 확정=1.0 / 증거만=0.7 / 증거 없음=0.5.
  3. 묶음 합의 = 0.55×지지비율 + 0.25×참여도(에이전트/4) + 0.20×기준본 일치도.
  4. 같은 묶음에 양쪽 무게가 각각 0.5 이상이면 충돌(open conflict).
  5. 전체 consensus_score = 참여 2명 이상 묶음들의 평균.
"""
from __future__ import annotations

import re
from collections import defaultdict

AGENTS = ("pickle", "chatgpt", "gemini", "claude")
SIM_THRESHOLD = 0.55


def tokens(text: str) -> set[str]:
    parts = re.split(r"[^0-9A-Za-z가-힣]+", str(text).lower())
    return {p for p in parts if len(p) >= 2}


def similarity(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def evidence_factor(claim: dict) -> float:
    ev = claim.get("evidence") or []
    if not ev:
        return 0.5
    if any(e.get("sha256") for e in ev) and claim.get("status") == "확정":
        return 1.0
    return 0.7


def claim_weight(claim: dict) -> float:
    return round(float(claim.get("confidence", 0.5)) * evidence_factor(claim), 4)


def _cluster(subs: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for sub in subs:
        for claim in sub.get("claims") or []:
            key = claim.get("key") or ""
            target = None
            for g in groups:
                if g["key"] == key or similarity(g["text"], claim.get("text", "")) >= SIM_THRESHOLD:
                    target = g
                    break
            if target is None:
                target = {"key": key, "text": claim.get("text", ""), "items": []}
                groups.append(target)
            target["items"].append({"agent": sub["agent"], "claim": claim,
                                     "mode": sub.get("mode", "live")})
    return groups


def canonical_majority(subs: list[dict]) -> tuple[str, float]:
    seen = [s.get("canonical_sha") or "" for s in subs]
    valid = [s for s in seen if len(s) == 64]
    if not valid:
        return "", 0.0
    top = max(set(valid), key=valid.count)
    return top, round(valid.count(top) / len(subs), 3) if subs else 0.0


def build_consensus(subs: list[dict]) -> dict:
    groups = _cluster(subs)
    majority_sha, alignment = canonical_majority(subs)
    clusters: list[dict] = []
    conflicts: list[dict] = []

    for g in groups:
        support_w = sum(claim_weight(i["claim"]) for i in g["items"] if i["claim"]["stance"] == "support")
        refute_w = sum(claim_weight(i["claim"]) for i in g["items"] if i["claim"]["stance"] == "refute")
        agents = sorted({i["agent"] for i in g["items"]})
        support_agents = sorted({i["agent"] for i in g["items"] if i["claim"]["stance"] == "support"})
        refute_agents = sorted({i["agent"] for i in g["items"] if i["claim"]["stance"] == "refute"})
        total = support_w + refute_w
        support_ratio = (support_w / total) if total else 0.0
        quorum = len(agents) / len(AGENTS)
        sha_hits = [i for i in g["items"] if i["claim"].get("evidence")]
        ev_ratio = len(sha_hits) / len(g["items"]) if g["items"] else 0.0
        consensus = round(0.55 * support_ratio + 0.25 * quorum + 0.20 * alignment, 3)
        confirmed = any(i["claim"]["status"] == "확정" and i["claim"]["stance"] == "support"
                        for i in g["items"])
        conflict = support_w >= 0.5 and refute_w >= 0.5
        if conflict:
            conflicts.append({
                "key": g["key"],
                "text": g["text"][:200],
                "supporting": support_agents,
                "refuting": refute_agents,
                "support_w": round(support_w, 3),
                "refute_w": round(refute_w, 3),
            })
        best = max(g["items"], key=lambda i: claim_weight(i["claim"]))
        clusters.append({
            "key": g["key"],
            "text": best["claim"]["text"][:300],
            "agents": agents,
            "modes": sorted({i["mode"] for i in g["items"]}),
            "support_w": round(support_w, 3),
            "refute_w": round(refute_w, 3),
            "consensus": consensus,
            "evidence_ratio": round(ev_ratio, 3),
            "confirmed": confirmed,
            "conflict": conflict,
            "status": "확정" if consensus >= 0.75 and confirmed and not conflict
                      else ("충돌" if conflict else ("미검증" if consensus >= 0.45 else "가설")),
            "claims": [{
                "agent": i["agent"], "claim_id": i["claim"]["claim_id"],
                "status": i["claim"]["status"], "stance": i["claim"]["stance"],
                "confidence": i["claim"]["confidence"], "weight": claim_weight(i["claim"]),
                "mode": i["mode"],
            } for i in g["items"]],
        })

    clusters.sort(key=lambda c: (-len(c["agents"]), -c["consensus"]))
    scored = [c["consensus"] for c in clusters if len(c["agents"]) >= 2]
    overall = round(sum(scored) / len(scored), 3) if scored else 0.0
    return {
        "consensus_score": overall,
        "quorum": len({s["agent"] for s in subs}),
        "agents": sorted({s["agent"] for s in subs}),
        "canonical_sha": majority_sha,
        "canonical_alignment": alignment,
        "clusters": clusters,
        "conflicts": conflicts,
        "claim_count": sum(len(s.get("claims") or []) for s in subs),
    }


def corroborated(consensus: dict, min_agents: int = 2, min_score: float = 0.75) -> list[dict]:
    """장기 기억으로 승격할 후보 — 실제(live/local) AI 여러 명이 같은 확정 결론을 지지하고 충돌이 없다."""
    out = []
    for c in consensus.get("clusters", []):
        if c["conflict"] or c["consensus"] < min_score:
            continue
        supporters = {x["agent"] for x in c["claims"]
                      if x["stance"] == "support" and x["status"] == "확정"
                      and x.get("mode") in ("live", "local")}
        if len(supporters) >= min_agents:
            out.append(c)
    return out
