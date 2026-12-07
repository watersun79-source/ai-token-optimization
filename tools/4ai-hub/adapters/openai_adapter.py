# -*- coding: utf-8 -*-
"""ChatGPT(OpenAI) 슬롯 — OpenAI 또는 OpenAI 호환 API 키가 키 파일에 들어오면 켜진다.

  OPENAI_API_KEY=...                         (OpenAI 키, 또는 아래 호환 서비스의 키)
  FOURAI_LIVE=1
  FOURAI_OPENAI_MODEL=gpt-4o-mini            (선택)
  FOURAI_OPENAI_BASE_URL=https://api.openai.com/v1   (선택 — OpenAI 호환 주소, https 만)
  FOURAI_OPENAI_JSON_MODE=1                  (선택 — 0 이면 response_format 을 보내지 않는다)
  FOURAI_OPENAI_MAX_TOKENS=                  (선택)
  FOURAI_OPENAI_REASONING_EFFORT=            (선택 — low · medium · high, 추론 모델용)

무료 플랜 예 — Groq 무료 등급의 OpenAI 공개 모델(gpt-oss-120b, 하루 1,000회 · 20만 토큰):
  FOURAI_OPENAI_BASE_URL=https://api.groq.com/openai/v1
  FOURAI_OPENAI_MODEL=openai/gpt-oss-120b
  FOURAI_OPENAI_REASONING_EFFORT=low
제출에는 `model`(예: openai/gpt-oss-120b via api.groq.com)이 남아, ChatGPT 제품이 아닌 다른 모델이
그 차례를 채웠는지 상태에서 보인다.

키가 없을 때(기본) — 허브 브리지(Cloudflare Worker)의 무료 모델 중계:
  FOURAI_BRIDGE_URL · FOURAI_ORACLE_TOKEN 이 있으면(오라클 설치 기본값) 추가 키 없이
  Worker `/4ai/v1/chat/completions` 로 Workers AI 의 OpenAI 공개 모델(gpt-oss-120b)을 부른다.
  Worker 가 하루 호출 상한(LLM_DAILY_CAP, 기본 30)으로 Workers AI 무료 사용량 안에 묶는다.
  FOURAI_BRIDGE_AI=0              (끄기)
  FOURAI_BRIDGE_AI_MODEL=         (선택 — @cf/openai/gpt-oss-120b · @cf/openai/gpt-oss-20b)
  FOURAI_LIVE 와 무관하다(유료 API 가 아니다). 제출의 model 은 "openai/gpt-oss-120b via workers-ai".
  상한을 다 쓰면 Worker 가 429 를 돌려주고, 이 어댑터는 그것을 error "daily_cap" 으로 낸다.
  상한은 00:00 UTC(09:00 KST)에야 풀리므로 허브는 그 차례를 시한(30분)까지 기다리지 않고 바로 건너뛴다
  (four_ai_hub/service.py SKIP_NOW_ERRORS).
"""
from __future__ import annotations

from urllib.parse import urlparse

from . import base

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"
BRIDGE_MODEL = "@cf/openai/gpt-oss-120b"
BRIDGE_MODELS = ("@cf/openai/gpt-oss-120b", "@cf/openai/gpt-oss-20b")
_OFF = ("0", "false", "no", "off")
DAILY_CAP_ERROR = "daily_cap"
BRIDGE_USED = "_bridge_used"  # 제안에 잠깐 붙는 (날짜, Worker 수) — 허브가 장부를 맞추고 떼어 낸다


def settings(keys: dict[str, str]) -> dict:
    base_url = (keys.get("FOURAI_OPENAI_BASE_URL") or DEFAULT_BASE_URL).strip().rstrip("/")
    model = (keys.get("FOURAI_OPENAI_MODEL") or DEFAULT_MODEL).strip()
    json_mode = str(keys.get("FOURAI_OPENAI_JSON_MODE", "1")).strip().lower() not in ("0", "false", "no", "off")
    try:
        max_tokens = int(keys.get("FOURAI_OPENAI_MAX_TOKENS") or 0)
    except ValueError:
        max_tokens = 0
    effort = (keys.get("FOURAI_OPENAI_REASONING_EFFORT") or "").strip().lower()
    return {"base_url": base_url, "model": model, "json_mode": json_mode,
            "max_tokens": max_tokens if max_tokens > 0 else None,
            "effort": effort if effort in ("low", "medium", "high") else None,
            "host": urlparse(base_url).hostname or ""}


def bridge_settings(keys: dict[str, str]) -> dict | None:
    """키 없이 쓰는 길 — 브리지 Worker 의 Workers AI 중계. 꺼져 있거나 브리지 설정이 없으면 None."""
    if str(keys.get("FOURAI_BRIDGE_AI", "1")).strip().lower() in _OFF:
        return None
    url = (keys.get("FOURAI_BRIDGE_URL") or "").strip().rstrip("/")
    token = (keys.get("FOURAI_ORACLE_TOKEN") or "").strip()
    if not url.startswith("https://") or not token:
        return None
    model = (keys.get("FOURAI_BRIDGE_AI_MODEL") or BRIDGE_MODEL).strip()
    if model not in BRIDGE_MODELS:
        model = BRIDGE_MODEL
    return {"base_url": url + "/4ai/v1", "model": model, "json_mode": True, "max_tokens": 2048,
            "effort": None, "host": "workers-ai", "token": token}


def route(keys: dict[str, str]) -> tuple[dict, str] | None:
    """(설정, 인증 값) — 직접 키(FOURAI_LIVE=1 + OPENAI_API_KEY)가 먼저, 없으면 브리지 중계."""
    key = (keys.get("OPENAI_API_KEY") or "").strip()
    live = str(keys.get("FOURAI_LIVE", "0")).strip().lower() in ("1", "true", "yes", "on")
    if live and key:
        cfg = settings(keys)
        if cfg["base_url"].startswith("https://"):
            return cfg, key
    cfg = bridge_settings(keys)
    if cfg:
        return cfg, cfg["token"]
    return None


def _label(cfg: dict) -> str:
    if cfg["host"] == "api.openai.com":
        return cfg["model"]
    model = cfg["model"][4:] if cfg["model"].startswith("@cf/") else cfg["model"]
    return f"{model} via {cfg['host']}"


class OpenAIAdapter:
    name = "chatgpt"
    kind = "live"

    def __init__(self, keys_path=None):
        self.keys_path = keys_path

    def available(self) -> bool:
        return route(base.load_keys(self.keys_path)) is not None

    def propose(self, question: str, canonical: str, snippets: list[dict],
                handoff=None) -> dict | None:
        picked = route(base.load_keys(self.keys_path))
        if not picked:
            return None
        cfg, key = picked
        body = {
            "model": cfg["model"],
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": "너는 4-AI 협업 허브의 chatgpt 슬롯이다. JSON 하나만 출력한다."},
                {"role": "user", "content": base.instruction(question, canonical, snippets, "chatgpt",
                                                  handoff.get("_text", "") if handoff else "")},
            ],
        }
        if cfg["json_mode"]:
            body["response_format"] = {"type": "json_object"}
        if cfg["max_tokens"]:
            body["max_tokens"] = cfg["max_tokens"]
        if cfg["effort"]:
            body["reasoning_effort"] = cfg["effort"]
        bridge = cfg["host"] == "workers-ai"
        status, data, err = base.post_json(
            cfg["base_url"] + "/chat/completions", body,
            {"Authorization": f"Bearer {key}", "User-Agent": "pickle-4ai-hub/1.0"}, error_kind=bridge)
        if status != 200 or not data:
            if status == 429 and cfg["host"] == "workers-ai":
                # 브리지 Worker 의 하루 상한 — 직접 API 의 429(분당 제한)와 달리 오늘은 다시 불러도 안 풀린다.
                return {"agent": self.name, "mode": "live", "error": DAILY_CAP_ERROR}
            return {"agent": self.name, "mode": "live", "error": err or f"http_{status}"}
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return {"agent": self.name, "mode": "live", "error": "shape"}
        obj = base.extract_json(text)
        used = _bridge_used(data) if bridge else None
        if not obj:
            out = {"agent": self.name, "mode": "live", "error": "no_json" + _cut(data, cfg)}
        else:
            out = {"agent": self.name, "mode": "live", "canonical_sha": canonical, "model": _label(cfg)[:60],
                   "claims": obj.get("claims") or [], "next_actions": obj.get("next_actions") or []}
        if used:
            out[BRIDGE_USED] = used
        return out


def _cut(data: dict, cfg: dict) -> str:
    """답이 max_tokens 에서 잘렸으면 ':cut' — gpt-oss 는 추론에 토큰을 먼저 쓴다."""
    try:
        done = int(((data.get("usage") or {}).get("completion_tokens")) or 0)
    except (TypeError, ValueError):
        return ""
    return ":cut" if cfg.get("max_tokens") and done >= int(cfg["max_tokens"] * 0.95) else ""


def _bridge_used(data: dict) -> tuple[str, int] | None:
    """Worker 가 센 오늘(UTC) 수 — (날짜, 수). 허브 장부를 Worker 에 맞춘다(2호기 · 다른 호출자 포함)."""
    q = data.get("quota") if isinstance(data, dict) else None
    if isinstance(q, dict) and isinstance(q.get("day"), str) and isinstance(q.get("used"), int):
        return q["day"], q["used"]
    return None


def mock_proposal(question: str, canonical: str, snippets: list[dict], handoff=None) -> dict:
    claims = []
    for idx, hit in enumerate(snippets[:2], 1):
        claims.append({
            "claim_id": f"chatgpt-mock-{idx}",
            "key": f"mock.chatgpt.{idx}",
            "text": f"[모의] {question} — {hit['text'][:160]}",
            "status": "미검증",
            "confidence": 0.4,
            "stance": "support",
            "evidence": [{"kind": "doc", "ref": hit["src"]}],
        })
    if handoff and handoff.get("unverified"):
        claims.append({"claim_id": "chatgpt-mock-prev",
                       "key": handoff["unverified"][0]["key"],
                       "text": "[모의] 앞 단계 미검증 이어받음 — " + handoff["unverified"][0]["text"][:120],
                       "status": "미검증", "confidence": 0.4, "stance": "support",
                       "evidence": []})
    if not claims:
        claims.append({"claim_id": "chatgpt-mock-1", "key": "mock.chatgpt.empty",
                       "text": f"[모의] {question} — 발췌 없음", "status": "가설",
                       "confidence": 0.2, "stance": "support", "evidence": []})
    return {"agent": "chatgpt", "mode": "mock", "canonical_sha": canonical,
            "claims": claims, "next_actions": []}
