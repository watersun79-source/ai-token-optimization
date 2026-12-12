# -*- coding: utf-8 -*-
"""어댑터 공통 — 키 파일 읽기, JSON 호출, 엄격한 응답 파싱.

키는 `~/.4ai-keys.env`(chmod 600) 한 곳에만 둔다. 값은 절대 로그·상태·오류 메시지에 남기지 않고
`configured: true/false` 만 노출한다. 키가 없으면 그 어댑터는 조용히 mock 으로 남는다.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any



def key_path() -> Path:
    """키 파일 위치 — 부를 때마다 `FOURAI_KEYS` 를 다시 읽는다(시험 격리가 import 순서에 기대지 않게)."""
    return Path(os.environ.get("FOURAI_KEYS") or "~/.4ai-keys.env").expanduser()


KEY_PATH = key_path()  # 하위 호환용 이름. 읽을 때는 key_path() 를 쓴다.
TIMEOUT = int(os.environ.get("FOURAI_HTTP_TIMEOUT", "45"))


def load_keys(path: str | Path | None = None) -> dict[str, str]:
    p = Path(path).expanduser() if path else key_path()
    out: dict[str, str] = {}
    try:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def key_configured(name: str, path: str | Path | None = None) -> bool:
    value = load_keys(path).get(name, "")
    return bool(value) and not value.startswith("(없음")


def live_enabled(path: str | Path | None = None) -> bool:
    keys = load_keys(path)
    return str(keys.get("FOURAI_LIVE", "0")).strip() in ("1", "true", "yes", "on")


def post_json(url: str, body: dict, headers: dict[str, str], timeout: int = TIMEOUT,
              error_kind: bool = False) -> tuple[int, dict | None, str]:
    """error_kind: HTTP 오류 본문이 {"error": "<낱말>"} 이면 오류를 http_<코드>:<낱말> 로 — 낱말만(설명 · 본문은 버린다)."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(400_000).decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw), ""
            except ValueError:
                return resp.status, None, "non_json_response"
    except urllib.error.HTTPError as exc:
        err = f"http_{exc.code}"
        if error_kind:
            try:
                kind = json.loads(exc.read(2000).decode("utf-8", "replace")).get("error")
                if isinstance(kind, str) and re.fullmatch(r"[a-z_]{1,30}", kind):
                    err += ":" + kind
            except Exception:  # noqa: BLE001 - 종류를 못 읽어도 코드는 남긴다
                pass
        return exc.code, None, err
    except Exception as exc:  # noqa: BLE001 - 종류만 남긴다
        return 0, None, type(exc).__name__


def extract_json(text: str) -> dict | None:
    """모델이 ```json 울타리나 앞말을 붙여도 첫 JSON 객체를 꺼낸다."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text)
    start = cleaned.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(cleaned[start:i + 1])
                    return obj if isinstance(obj, dict) else None
                except ValueError:
                    return None
    return None


# 턴 공통 규칙 — TASTE.md(Greg 7단계, 2026-12-03) 반영. 모든 어댑터가 같은 계약으로 답하게 한다.
SHARED_TURN_RULES = (
    "교차 검수(이 답은 다른 모델이 PASS/FAIL 4문항으로 엄격 채점한다 — 5점 척도 금지): "
    "①수치·사실·파일 경로가 실제 확인 결과와 일치 ②간결·결론 우선·형식 준수 "
    "③과거 실패(Avoid) 미재발 ④수정 없이 바로 전달 가능. 하나라도 미달이면 스스로 FAIL로 내린다. "
    "브리프 5항목(새 작업·위임): Goal / Context / Done looks like / Avoid / Check your work — "
    "모호하면 시작 전 질문 최대 5개. "
    "문맥 썩기 방지: 세션이 길면 결정·완료/잔여·핵심 파일·실패 시도를 1페이지 handoff로 남기고 넘긴다."
)


def instruction(question: str, canonical: str, snippets: list[dict], role: str,
                handoff_text: str = "") -> str:
    """모든 어댑터가 같은 계약으로 답하게 하는 프롬프트."""
    context = "\n".join(f"- ({s['src']}) {s['text']}" for s in snippets) or "- (기준본 발췌 없음)"
    prev = f"\n\n앞 단계에서 넘어온 것(이것을 검증·보완한다):\n{handoff_text}\n" if handoff_text else ""
    return (
        f"너는 4-AI 협업 허브의 '{role}' 슬롯이다. 아래 기준본 발췌만 근거로 답한다.\n"
        f"질문: {question}\n"
        f"기준본 지문(canonical_sha): {canonical}\n"
        f"발췌:\n{context}{prev}\n"
        "JSON 하나만 출력한다. 형식:\n"
        '{"claims":[{"key":"짧은.안정.키","text":"주장","status":"확정|미검증|가설",'
        '"confidence":0.0,"stance":"support|refute","refutes":"","evidence":[{"kind":"doc",'
        '"ref":"HOT.md:12","sha256":"","excerpt":""}]}],'
        '"next_actions":["다음 할 일"]}\n'
        "규칙: 발췌에 없는 내용은 status=가설. 개인정보(이름·전화·주소·계좌)는 쓰지 않는다. "
        "확정은 발췌가 직접 뒷받침할 때만.\n"
        "6대 자동화(매 턴 상시 · 사용자 지시 2026-12-12): "
        "①자동 병렬처리=서로 독립인 주장·근거 확인은 한 응답에서 함께 낸다. "
        "②자동 최적화=발췌 안의 근거만 쓰고 같은 인용을 되풀이하지 않으며 문장을 짧게 유지한다. "
        "③자동 검증=확정은 발췌가 직접 뒷받침할 때만, 못 하면 미검증·가설로 내린다. "
        "④자동 적용=근거가 확실하면 미루지 않고 확정으로 올리고 next_actions에 실제 다음 한 걸음을 적는다. "
        "⑤자동 협업=앞 단계 handoff의 [확정]은 전제로, [미검증]은 반박·보강 대상으로 다룬다. "
        "⑥자동 공용 기억 공유=주어진 canonical_sha 기준본에 묶어 답하고 다른 출처를 섞지 않는다.\n"
        + SHARED_TURN_RULES
    )
