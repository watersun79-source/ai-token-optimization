# -*- coding: utf-8 -*-
"""4-AI 통합 협업 허브 — 제출(submission) 스키마·정규화·개인정보 치환.

한 제출은 한 AI가 한 회차에 올리는 의견 묶음이다.

    {
      "submission_id": "chatgpt-20261206T1405-a1b2c3",
      "agent": "chatgpt",
      "created_at": "2026-12-06T14:05:00+09:00",
      "question": "이번 회차 질문",
      "canonical_sha": "…64hex…",          # 자기가 읽은 기준본 지문
      "mode": "live" | "mock" | "local",
      "claims": [
        {"claim_id": "c1", "key": "memory.hot_limit", "text": "…",
         "status": "확정" | "미검증" | "가설", "confidence": 0.0~1.0,
         "stance": "support" | "refute", "refutes": "다른 claim key/id(선택)",
         "evidence": [{"kind": "doc|url|cmd|hash", "ref": "…",
                       "sha256": "…(선택)", "excerpt": "…(선택)"}]}
      ],
      "next_actions": ["…"]
    }

표준 라이브러리만 쓴다. 개인정보는 validate 단계에서 치환하고 원문을 보관하지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any

AGENTS = ("pickle", "chatgpt", "gemini", "claude")
STATUSES = ("확정", "미검증", "가설")
STANCES = ("support", "refute")
KINDS = ("doc", "url", "cmd", "hash", "test")
MAX_CLAIMS = 20
MAX_TEXT = 2000
MAX_ACTIONS = 8
MAX_ACTION_LEN = 400
MAX_EVIDENCE = 6
MAX_EXCERPT = 400
MAX_BODY = 65536
MAX_AGE_H = 24 * 7
KST = timezone(timedelta(hours=9))

# 개인정보 치환 — 종류만 남기고 값은 버린다.
_PII_PATTERNS = (
    ("phone", re.compile(r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}")),
    ("rrc", re.compile(r"\b\d{6}[-\s]?\d{7}\b")),
    ("card", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("handle", re.compile(r"@[A-Za-z0-9_]{3,30}")),
)


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone(KST).isoformat(timespec="seconds")


def parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def text_key(text: str, limit: int = 42) -> str:
    """key 없이 온 claim을 묶을 때 쓰는 정규화 키."""
    norm = unicodedata.normalize("NFKC", str(text)).lower()
    norm = re.sub(r"[^0-9a-z가-힣]+", "-", norm).strip("-")
    return norm[:limit] or "empty"


def scrub(value: Any, extra_terms: tuple[str, ...] = ()) -> tuple[Any, int]:
    """문자열 전부에 개인정보 패턴·추가 용어를 치환. (정제값, 건수)."""
    hits = 0

    def walk(v: Any) -> Any:
        nonlocal hits
        if isinstance(v, str):
            out = v
            for term in extra_terms:
                if term and term in out:
                    out = out.replace(term, "[PII:term]")
                    hits += 1
            for kind, pat in _PII_PATTERNS:
                out, n = pat.subn(f"[PII:{kind}]", out)
                hits += n
            return out
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v

    return walk(value), hits


def _clean_line(text: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def validate_submission(raw: dict, agent: str | None = None, now: datetime | None = None,
                        max_age_h: int = MAX_AGE_H) -> tuple[dict | None, list[str], int]:
    """원본 dict → (정규화 제출, 오류 목록, 치환 건수). 오류가 있으면 제출은 None."""
    errors: list[str] = []
    if not isinstance(raw, dict):
        return None, ["submission_not_object"], 0
    guess = agent or raw.get("agent") or ""
    sub, blocked = scrub(raw)

    name = str(guess).strip().lower()
    if name not in AGENTS:
        errors.append("agent_unknown")

    created = parse_iso(str(sub.get("created_at") or ""))
    stamp = now or datetime.now(timezone.utc)
    if created is None:
        created = stamp
    age_h = (stamp - created.astimezone(timezone.utc)).total_seconds() / 3600
    if age_h > max_age_h:
        errors.append("submission_stale")
    if age_h < -1:
        errors.append("submission_future")

    claims_raw = sub.get("claims")
    if not isinstance(claims_raw, list) or not claims_raw:
        errors.append("claims_empty")
        claims_raw = []
    if len(claims_raw) > MAX_CLAIMS:
        errors.append("claims_too_many")
        claims_raw = claims_raw[:MAX_CLAIMS]

    claims: list[dict] = []
    for idx, item in enumerate(claims_raw, 1):
        if not isinstance(item, dict):
            errors.append(f"claim_{idx}_not_object")
            continue
        text = _clean_line(item.get("text"), MAX_TEXT)
        if len(text) < 4:
            errors.append(f"claim_{idx}_text_short")
            continue
        status = str(item.get("status") or "").strip()
        if status not in STATUSES:
            errors.append(f"claim_{idx}_status_bad")
            status = "미검증"
        try:
            confidence = float(item.get("confidence", 0.5))
        except (TypeError, ValueError):
            confidence = 0.5
        confidence = max(0.0, min(1.0, confidence))
        stance = str(item.get("stance") or "support").strip().lower()
        if stance not in STANCES:
            errors.append(f"claim_{idx}_stance_bad")
            stance = "support"
        evidence = []
        for ev in (item.get("evidence") or [])[:MAX_EVIDENCE]:
            if not isinstance(ev, dict):
                continue
            kind = str(ev.get("kind") or "").strip().lower()
            if kind not in KINDS:
                kind = "doc"
            ref = _clean_line(ev.get("ref"), 300)
            if not ref:
                continue
            evidence.append({
                "kind": kind,
                "ref": ref,
                "sha256": _clean_line(ev.get("sha256"), 64),
                "excerpt": _clean_line(ev.get("excerpt"), MAX_EXCERPT),
            })
        key = text_key(str(item.get("key") or "")) if item.get("key") else text_key(text)
        claims.append({
            "claim_id": _clean_line(item.get("claim_id") or f"{name}-{idx}", 40),
            "key": key,
            "text": text,
            "status": status,
            "confidence": round(confidence, 3),
            "stance": stance,
            "refutes": text_key(str(item.get("refutes"))) if item.get("refutes") else "",
            "evidence": evidence,
        })

    actions = []
    for a in (sub.get("next_actions") or [])[:MAX_ACTIONS]:
        line = _clean_line(a, MAX_ACTION_LEN)
        if line:
            actions.append(line)

    canonical_sha = re.sub(r"[^0-9a-f]", "", str(sub.get("canonical_sha") or "").lower())[:64]
    question = _clean_line(sub.get("question"), 300)
    model = _clean_line(sub.get("model"), 60)  # 어느 모델이 그 슬롯을 채웠는지(선택) — 예: openai/gpt-oss-120b via api.groq.com
    mode = str(sub.get("mode") or "live").strip().lower()
    if mode not in ("live", "mock", "local"):
        mode = "live"

    sid = _clean_line(sub.get("submission_id"), 60)
    if not sid:
        sid = f"{name}-{created.astimezone(KST).strftime('%Y%m%dT%H%M%S')}-" \
              f"{sha256_hex(canonical_json(claims))[:6]}"

    if errors:
        return None, sorted(set(errors)), blocked
    return {
        "submission_id": sid,
        "agent": name,
        "created_at": created.astimezone(KST).isoformat(timespec="seconds"),
        "question": question,
        "canonical_sha": canonical_sha,
        "mode": mode,
        "claims": claims,
        "next_actions": actions,
        **({"model": model} if model else {}),
    }, [], blocked
