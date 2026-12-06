# -*- coding: utf-8 -*-
"""pickle 슬롯 — 오라클 분신이 자기 기억에서 직접 만드는 제출(항상 켜짐, 과금 0)."""
from __future__ import annotations

from four_ai_hub import memory
from four_ai_hub.schema import sha256_hex


class PickleAdapter:
    name = "pickle"
    kind = "local"

    def __init__(self, root):
        self.root = root

    def available(self) -> bool:
        return True

    def propose(self, question: str, canonical: str, handoff=None) -> dict:
        hits = memory.search(self.root, question, limit=3)
        claims = []
        for idx, hit in enumerate(hits, 1):
            in_rules = hit["doc"] in ("HOT.md", "RESTORE.md")
            claims.append({
                "claim_id": f"pickle-{idx}",
                "key": f"memory.{hit['doc'].split('.')[0].lower()}.{idx}",
                "text": f"{question} — {hit['text'][:220]}",
                "status": "확정" if in_rules else "미검증",
                "confidence": 0.8 if in_rules else 0.6,
                "stance": "support",
                "evidence": [{"kind": "doc", "ref": hit["src"],
                              "sha256": sha256_hex(hit["text"])[:16],
                              "excerpt": hit["text"][:200]}],
            })
        if handoff:
            for item in (handoff.get("unverified") or [])[:2]:
                hit = (memory.search(self.root, item.get("text", ""), limit=1) or [None])[0]
                if hit and hit["doc"] in ("HOT.md", "RESTORE.md"):
                    claims.append({
                        "claim_id": f"pickle-v-{len(claims) + 1}",
                        "key": item["key"],
                        "text": item["text"],
                        "status": "확정",
                        "confidence": 0.85,
                        "stance": "support",
                        "evidence": [{"kind": "doc", "ref": hit["src"],
                                      "sha256": sha256_hex(hit["text"])[:16]}]})
                else:
                    claims.append({
                        "claim_id": f"pickle-v-{len(claims) + 1}",
                        "key": item["key"],
                        "text": "기준본에서 확인하지 못했다 — " + item.get("text", "")[:160],
                        "status": "미검증",
                        "confidence": 0.5,
                        "stance": "support",
                        "evidence": []})
        if not claims:
            claims.append({
                "claim_id": "pickle-1",
                "key": "hub.no_local_evidence",
                "text": f"{question} — 로컬 기준본에서 직접 근거를 찾지 못했다",
                "status": "가설",
                "confidence": 0.3,
                "stance": "support",
                "evidence": [],
            })
        return {
            "agent": self.name,
            "mode": "local",
            "canonical_sha": canonical,
            "claims": claims,
            "next_actions": ["다른 AI 제출을 기다린다" if len(claims) < 2 else
                             "합의된 항목을 공용 기억 후보로 올린다"],
        }
