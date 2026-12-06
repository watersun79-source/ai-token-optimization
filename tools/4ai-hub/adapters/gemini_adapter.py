# -*- coding: utf-8 -*-
"""Gemini 슬롯 — Google AI Studio 무료 키가 `~/.4ai-keys.env` 에 한 줄 들어오면 켜진다.

  GEMINI_API_KEY=...
  FOURAI_LIVE=1
  FOURAI_GEMINI_MODEL=gemini-2.0-flash   (선택)

키가 없으면 mock(파이프라인 시험용, mode=mock)으로 남고 합의·보상에는 세지 않는다.
"""
from __future__ import annotations

import os

from . import base


class GeminiAdapter:
    name = "gemini"
    kind = "live"

    def __init__(self, keys_path=None):
        self.keys_path = keys_path

    def available(self) -> bool:
        return base.live_enabled(self.keys_path) and base.key_configured("GEMINI_API_KEY", self.keys_path)

    def propose(self, question: str, canonical: str, snippets: list[dict],
                handoff=None) -> dict | None:
        key = base.load_keys(self.keys_path).get("GEMINI_API_KEY", "")
        if not self.available() or not key:
            return None
        model = base.load_keys(self.keys_path).get("FOURAI_GEMINI_MODEL", "gemini-2.0-flash")
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
               f":generateContent?key={key}")
        body = {
            "contents": [{"parts": [{"text": base.instruction(question, canonical, snippets, "gemini",
                                                  handoff.get("_text", "") if handoff else "")}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json",
                                 "maxOutputTokens": 1200},
        }
        status, data, err = base.post_json(url, body, {"User-Agent": "pickle-4ai-hub/1.0"})
        if status != 200 or not data:
            return {"agent": self.name, "mode": "live", "error": err or f"http_{status}"}
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError, TypeError):
            return {"agent": self.name, "mode": "live", "error": "shape"}
        obj = base.extract_json(text)
        if not obj:
            return {"agent": self.name, "mode": "live", "error": "no_json"}
        return {"agent": self.name, "mode": "live", "canonical_sha": canonical,
                "claims": obj.get("claims") or [], "next_actions": obj.get("next_actions") or []}


def mock_proposal(question: str, canonical: str, snippets: list[dict], handoff=None) -> dict:
    """무키 상태의 파이프라인 시험용 — 사실 주장을 하지 않고 발췌를 '미검증'으로 되비춘다."""
    claims = []
    for idx, hit in enumerate(snippets[:2], 1):
        claims.append({
            "claim_id": f"gemini-mock-{idx}",
            "key": f"mock.gemini.{idx}",
            "text": f"[모의] {question} — {hit['text'][:160]}",
            "status": "미검증",
            "confidence": 0.4,
            "stance": "support",
            "evidence": [{"kind": "doc", "ref": hit["src"]}],
        })
    if handoff and handoff.get("unverified"):
        claims.append({"claim_id": "gemini-mock-prev",
                       "key": handoff["unverified"][0]["key"],
                       "text": "[모의] 앞 단계 미검증 이어받음 — " + handoff["unverified"][0]["text"][:120],
                       "status": "미검증", "confidence": 0.4, "stance": "support",
                       "evidence": []})
    if not claims:
        claims.append({"claim_id": "gemini-mock-1", "key": "mock.gemini.empty",
                       "text": f"[모의] {question} — 발췌 없음", "status": "가설",
                       "confidence": 0.2, "stance": "support", "evidence": []})
    return {"agent": "gemini", "mode": "mock", "canonical_sha": canonical,
            "claims": claims, "next_actions": []}
