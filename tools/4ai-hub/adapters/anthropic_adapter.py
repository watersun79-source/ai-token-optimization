# -*- coding: utf-8 -*-
"""Claude 슬롯 — `ANTHROPIC_API_KEY` 가 키 파일에 들어오면 켜진다.

  ANTHROPIC_API_KEY=...
  FOURAI_LIVE=1
  FOURAI_CLAUDE_MODEL=claude-3-5-haiku-latest   (선택)
"""
from __future__ import annotations

from . import base


class AnthropicAdapter:
    name = "claude"
    kind = "live"

    def __init__(self, keys_path=None):
        self.keys_path = keys_path

    def available(self) -> bool:
        return base.live_enabled(self.keys_path) and base.key_configured("ANTHROPIC_API_KEY", self.keys_path)

    def propose(self, question: str, canonical: str, snippets: list[dict],
                handoff=None) -> dict | None:
        keys = base.load_keys(self.keys_path)
        key = keys.get("ANTHROPIC_API_KEY", "")
        if not self.available() or not key:
            return None
        model = keys.get("FOURAI_CLAUDE_MODEL", "claude-3-5-haiku-latest")
        body = {
            "model": model,
            "max_tokens": 1200,
            "temperature": 0.2,
            "system": "너는 4-AI 협업 허브의 claude 슬롯이다. JSON 하나만 출력한다.",
            "messages": [{"role": "user",
                          "content": base.instruction(question, canonical, snippets, "claude",
                                                  handoff.get("_text", "") if handoff else "")}],
        }
        status, data, err = base.post_json(
            "https://api.anthropic.com/v1/messages", body,
            {"x-api-key": key, "anthropic-version": "2023-06-01",
             "User-Agent": "pickle-4ai-hub/1.0"})
        if status != 200 or not data:
            return {"agent": self.name, "mode": "live", "error": err or f"http_{status}"}
        try:
            text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        except (KeyError, TypeError):
            return {"agent": self.name, "mode": "live", "error": "shape"}
        obj = base.extract_json(text)
        if not obj:
            return {"agent": self.name, "mode": "live", "error": "no_json"}
        return {"agent": self.name, "mode": "live", "canonical_sha": canonical,
                "claims": obj.get("claims") or [], "next_actions": obj.get("next_actions") or []}


def mock_proposal(question: str, canonical: str, snippets: list[dict], handoff=None) -> dict:
    claims = []
    for idx, hit in enumerate(snippets[:2], 1):
        claims.append({
            "claim_id": f"claude-mock-{idx}",
            "key": f"mock.claude.{idx}",
            "text": f"[모의] {question} — {hit['text'][:160]}",
            "status": "미검증",
            "confidence": 0.4,
            "stance": "support",
            "evidence": [{"kind": "doc", "ref": hit["src"]}],
        })
    if handoff and handoff.get("unverified"):
        claims.append({"claim_id": "claude-mock-prev",
                       "key": handoff["unverified"][0]["key"],
                       "text": "[모의] 앞 단계 미검증 이어받음 — " + handoff["unverified"][0]["text"][:120],
                       "status": "미검증", "confidence": 0.4, "stance": "support",
                       "evidence": []})
    if not claims:
        claims.append({"claim_id": "claude-mock-1", "key": "mock.claude.empty",
                       "text": f"[모의] {question} — 발췌 없음", "status": "가설",
                       "confidence": 0.2, "stance": "support", "evidence": []})
    return {"agent": "claude", "mode": "mock", "canonical_sha": canonical,
            "claims": claims, "next_actions": []}
