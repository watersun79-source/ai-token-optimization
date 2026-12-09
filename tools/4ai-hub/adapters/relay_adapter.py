# -*- coding: utf-8 -*-
"""중계 슬롯 — 서버에 그 AI 의 API 키가 없을 때, 사람이 만든 중계 흐름(예: Activepieces 웹훅)에
같은 프롬프트를 보내 실제 모델 답을 받아 그 차례를 채운다.

  FOURAI_RELAY_URL=https://…            (비어 있으면 꺼짐 — 주소는 비밀값처럼 키 파일에만 둔다)
  FOURAI_RELAY_SECRET=…                 (중계 흐름이 확인하는 공유 비밀 — X-4AI-Relay-Key 헤더로 보낸다)
  FOURAI_RELAY_AGENTS=chatgpt,claude    (중계로 채울 슬롯)
  FOURAI_RELAY_MIN_INTERVAL_MIN=60      (한 슬롯을 성공적으로 부른 뒤 다음 호출까지 최소 간격 — 비용 상한)
  FOURAI_RELAY_RETRY_MIN=10             (실패한 뒤 다시 부르기까지 간격)

중계 흐름 계약
  요청  POST {agent, role, question, canonical_sha, instruction}
  응답  {"claims":[…], "next_actions":[…]}  또는  {"text": "<claims JSON 이 든 모델 답>"}
        실패면 {"error": "…"} 또는 2xx 가 아닌 상태 코드

실제 모델이 답하므로 mode=live 로 기록한다(합의·보상에 센다). 주소·응답 원문은 로그에 남기지 않는다.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import base

DEFAULT_AGENTS = ("chatgpt", "claude")
DEFAULT_MIN_INTERVAL_MIN = 60.0
DEFAULT_RETRY_MIN = 10.0
RELAY_HEADER = "X-4AI-Relay-Key"
TIMEOUT = int(os.environ.get("FOURAI_RELAY_TIMEOUT", "60"))


def _minutes(value, default: float) -> float:
    try:
        return max(0.0, float(value)) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


class RelayAdapter:
    kind = "live"

    def __init__(self, name: str, keys_path=None, state_path=None, clock=time.time):
        self.name = name
        self.keys_path = keys_path
        self.clock = clock
        keys = base.load_keys(keys_path)
        root = keys.get("FOURAI_ROOT") or "~/4ai-hub"
        self.state_path = Path(state_path or os.environ.get("FOURAI_RELAY_STATE")
                               or Path(root) / "relay-state.json").expanduser()

    # ── 설정 ───────────────────────────────────────────────────────────
    def _keys(self) -> dict[str, str]:
        return base.load_keys(self.keys_path)

    def configured(self) -> bool:
        if str(os.environ.get("FOURAI_RELAY_OFF", "")).strip().lower() in ("1", "true", "yes", "on"):
            return False  # 설치 검증 회차 등 — 중계 비용 · 호출 간격을 쓰지 않는다
        keys = self._keys()
        url = keys.get("FOURAI_RELAY_URL", "")
        agents = [a.strip() for a in (keys.get("FOURAI_RELAY_AGENTS") or ",".join(DEFAULT_AGENTS)).split(",")]
        return url.startswith("https://") and self.name in agents

    # ── 호출 간격(비용 상한) ───────────────────────────────────────────
    def _state(self) -> dict:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _record(self, ok: bool) -> None:
        state = self._state()
        state[self.name] = {"at": self.clock(), "ok": bool(ok)}
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.state_path)
        except OSError:
            pass

    def wait_s(self) -> float:
        """다음 호출까지 남은 초. 0 이면 지금 불러도 된다."""
        last = self._state().get(self.name) or {}
        at = last.get("at")
        if not isinstance(at, (int, float)):
            return 0.0
        keys = self._keys()
        gap_min = (_minutes(keys.get("FOURAI_RELAY_MIN_INTERVAL_MIN"), DEFAULT_MIN_INTERVAL_MIN)
                   if last.get("ok") else _minutes(keys.get("FOURAI_RELAY_RETRY_MIN"), DEFAULT_RETRY_MIN))
        return max(0.0, at + gap_min * 60.0 - self.clock())

    def available(self) -> bool:
        return self.configured() and self.wait_s() <= 0

    # ── 제안 ───────────────────────────────────────────────────────────
    def propose(self, question: str, canonical: str, snippets: list[dict],
                handoff=None) -> dict | None:
        if not self.available():
            return None
        from four_ai_hub.pipeline import ROLES  # 순환 import 를 피해 호출 시점에 읽는다
        keys = self._keys()
        url = keys.get("FOURAI_RELAY_URL", "")
        headers = {"User-Agent": "pickle-4ai-hub/1.0"}
        if keys.get("FOURAI_RELAY_SECRET"):
            headers[RELAY_HEADER] = keys["FOURAI_RELAY_SECRET"]
        handoff_text = handoff.get("_text", "") if handoff else ""
        body = {
            "agent": self.name,
            "role": ROLES.get(self.name, ""),
            "question": question,
            "canonical_sha": canonical,
            "instruction": base.instruction(question, canonical, snippets, self.name, handoff_text),
        }
        status, data, err = base.post_json(url, body, headers, timeout=TIMEOUT)
        if status != 200 or not isinstance(data, dict):
            self._record(False)
            return {"agent": self.name, "mode": "live", "error": "relay_" + (err or f"http_{status}")}
        if data.get("error"):
            self._record(False)
            return {"agent": self.name, "mode": "live", "error": "relay_upstream"}
        obj = data if isinstance(data.get("claims"), list) else base.extract_json(str(data.get("text") or ""))
        if not obj or not isinstance(obj.get("claims"), list) or not obj["claims"]:
            self._record(False)
            return {"agent": self.name, "mode": "live", "error": "relay_no_claims"}
        self._record(True)
        return {"agent": self.name, "mode": "live", "canonical_sha": canonical,
                "claims": obj.get("claims") or [], "next_actions": obj.get("next_actions") or []}


class Preferred:
    """그 AI 의 직접 API 어댑터가 켜져 있으면 그것을, 아니면 중계를 쓴다(둘 다 없으면 꺼짐)."""

    def __init__(self, native, relay: RelayAdapter):
        self.native = native
        self.relay = relay
        self.name = getattr(native, "name", relay.name)
        self.kind = "live"

    def _pick(self):
        if self.native.available():
            return self.native
        return self.relay if self.relay.available() else None

    def available(self) -> bool:
        return self._pick() is not None

    def propose(self, question: str, canonical: str, snippets: list[dict], handoff=None):
        chosen = self._pick()
        return chosen.propose(question, canonical, snippets, handoff=handoff) if chosen else None


class Chain:
    """앞에서부터 켜진 첫 어댑터를 쓴다 — 예: claude 칸 = Anthropic API 키 → Copilot CLI."""

    def __init__(self, *adapters):
        self.adapters = adapters
        self.name = getattr(adapters[0], "name", "")
        self.kind = "live"

    def _pick(self):
        return next((a for a in self.adapters if a.available()), None)

    def available(self) -> bool:
        return self._pick() is not None

    def propose(self, question: str, canonical: str, snippets: list[dict], handoff=None):
        chosen = self._pick()
        return chosen.propose(question, canonical, snippets, handoff=handoff) if chosen else None
