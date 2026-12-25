# -*- coding: utf-8 -*-
"""한도 장부 연결 — 허브(gemini_worker · run_pipeline)가 무료 AI 를 부르기 전에 한도 장부를 본다.

왜
  2026-12-07 실측: Gemini 무료 한도가 바닥나 429 가 나도 gemini_worker 는 실패 뒤 60초마다 모델 두 개를
  다시 불렀다(하루 최대 약 2,880번 헛호출). 그동안 gemini 차례는 30분 시한까지 서 있었다.

어떻게
  · 제공자의 429 가 진실이다. 429 를 받으면 그 모델의 자원을 장부에서 쉬게 한다(resilience.quota.mark_limited):
    하루 한도(PerDay)면 그 창(태평양 시각 자정)까지, 분당 한도면 알려 준 초만큼, 모르면 2·4·8…분.
  · 쉬는 모델은 부르지 않는다. 모든 모델이 쉬면 워커는 API 를 부르지 않고 idle(quota_cooldown).
  · 오래(SKIP_AFTER_S 이상) 쉬어야 하면 run_pipeline 이 그 차례를 시한까지 기다리지 않고 바로 건너뛴다
    (service.SKIP_NOW_ERRORS 의 quota_exhausted).
  · 성공(200)은 장부에 1을 더하고 쉼을 푼다 — 상태(used/limit/state)로 사용량을 본다.

실패에 열려 있다(fail-open)
  장부(저장소의 tools/resilience)가 없거나 깨져도 허브는 예전처럼 돈다 — 모든 함수가 예외를 삼키고
  '막지 않음' 쪽 값을 돌려준다. 장부 파일은 <허브 루트>/ledger.db(SQLite WAL) 하나다.
  끄기: FOURAI_LEDGER=0.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

SKIP_AFTER_S = 900  # 이만큼 넘게 쉬어야 하면 그 차례를 바로 건너뛴다(짧은 분당 제한은 기다린다)
PACE_BURST = 3  # 하루 창이 막 시작했어도 이만큼은 바로 쓴다
DEFAULT_GEMINI_MODELS = "gemini-3.5-flash-lite,gemini-3.5-flash"
CHATGPT_BRIDGE = "workers_ai_gpt_oss"
# 2026-12-24 (T461): workers_ai_gpt_oss(하루 상한 30, 00:00 UTC 리셋)는 종전 기준선 '상한 × 경과율 + 3' 이 너무 빨라
# 09:00 KST 무렵 30/30 에 닿았다(실측 1.41회/h). 이 자원은 시간당 기준선으로 고르게 쓴다 — 시작 1, 시간당 1.0.
# 2026-12-26: '1.2 × 경과 시간(h) + 1' 은 08:24 KST 에 30/30(100% 빨강)까지 닿았다(사용자 "좀더 여유롭게").
# 하루 상한 30 은 그대로 두고 기준선만 1.0/h · 최대 25 로 낮춰 리셋(09:00 KST) 직전에도 25/30(83%, 노랑)에서 멈춘다.
# 다른 하루 자원은 종전 기준선 그대로다.
WORKERS_AI_EVEN_PER_H = 1.0
WORKERS_AI_EVEN_START = 1.0
WORKERS_AI_EVEN_CAP = 25.0  # 리셋 직전에도 25/30(83%) 이상 쓰지 않는다 — 100% 빨강 경고 방지
# claude 차례는 오라클 claude_fire_watcher 가 Claude 예약 작업을 Fire 로 깨워 채운다. Fire 한 번이 Claude 세션
# 하나(구독 사용량)이고 감시의 하루 상한(24, 00:00 KST)이 오후에 바닥나 밤새 차례가 30분씩 섰다(2026-12-07).
CLAUDE_ROUTINE = "claude_routine_runs"
# 2026-12-25: claude_routine_runs(하루 상한 22, 00:00 KST 리셋)도 종전 '상한 × 경과율 + 3' 이 너무 빨라 20:00 KST 에
# 22/22 조기 소진 → 20:00~24:00 4시간 claude 차례 전부 quota_paced(done 0). '상한/24 × 경과 시간(h) + 1' 로 고르게 쓴다
# (22/24 = 0.917/h, 22.91h 에 상한 22 도달). 총 22회는 그대로 — 배분만 하루 전체로 옮긴다.
CLAUDE_EVEN_START = 1.0
PACED_AGENTS = ("chatgpt", "claude")
# 브리지 Worker(/4ai/llm)는 인증 · 형식 검사를 통과하면 모델을 부르기 *전에* 하루 수를 센다 — 실패한 호출도 몫을 쓴다.
# 이 오류들만 세기 전에 돌아온다(2026-12-08: 허브 장부 0, Worker 30/30 — 실패가 장부에 안 잡혀 고르게 쓰기가 못 막았다).
BRIDGE_UNCOUNTED = ("daily_cap", "http_400", "http_401", "http_403", "http_405", "http_413", "http_503")
_OFF = ("0", "false", "no", "off")
_CACHE: dict[tuple[str, str], "Ledger"] = {}


def pace_line(resource: str, elapsed: float, limit: float) -> float:
    """고르게 쓰기 기준선 — 이 이상 쓴 양이면 paced(True). elapsed 는 창 경과율(0~1).

    workers_ai_gpt_oss 는 시간당 1.0 + 시작 1 을 상한 25 로 자르고, claude_routine_runs 는 상한/24 × 경과 시간(h) + 1 로 올리고
    (둘 다 상한으로 자름), 나머지 하루 창 자원은 종전 '상한 × 경과율 + PACE_BURST' 를 쓴다.
    """
    hours = elapsed * 24.0
    if resource == CHATGPT_BRIDGE:
        return min(limit, WORKERS_AI_EVEN_CAP, WORKERS_AI_EVEN_PER_H * hours + WORKERS_AI_EVEN_START)
    if resource == CLAUDE_ROUTINE:
        return min(limit, (limit / 24.0) * hours + CLAUDE_EVEN_START)
    return min(limit, limit * elapsed + PACE_BURST)


def pace_on(environ=None, agent: str = "chatgpt") -> bool:
    """차례별 고르게 쓰기 스위치 — FOURAI_CHATGPT_PACE · FOURAI_CLAUDE_PACE (기본 켜짐)."""
    env = os.environ if environ is None else environ
    return str(env.get(f"FOURAI_{agent.upper()}_PACE", "1")).strip().lower() not in _OFF


def gemini_models(environ=None) -> list[str]:
    env = os.environ if environ is None else environ
    raw = env.get("FOURAI_GEMINI_MODELS") or DEFAULT_GEMINI_MODELS
    return [m.strip() for m in raw.split(",") if m.strip()]


def resource_for_model(model: str | None) -> str | None:
    """Gemini 모델 이름 → 장부 자원. 모르는 모델은 None(장부가 막지 않는다)."""
    m = (model or "").lower()
    if "gemini" not in m:
        return None
    if "flash-lite" in m:
        return "gemini_flash_lite"
    if "flash" in m:
        return "gemini_flash"
    return None


_RETRY = re.compile(r"(?:retry[ _-]?in|retry=|retryDelay\"?\s*:\s*\"?)\s*([0-9]+(?:\.[0-9]+)?)\s*s?", re.I)


def classify_429(text: str) -> tuple[str, float | None]:
    """429 본문에서 한도 종류와 대기 초를 읽는다 → ("day"|"minute"|"", 초 또는 None)."""
    t = text or ""
    m = _RETRY.search(t)
    retry = float(m.group(1)) if m else None
    if "quota=day" in t or "PerDay" in t:
        return "day", retry
    if "quota=minute" in t or "PerMinute" in t:
        return "minute", retry
    return "", retry


def tag_429(detail: str) -> str:
    """로그용 짧은 꼬리표 — 본문 앞부분이 잘려도 한도 종류는 남긴다."""
    kind, retry = classify_429(detail)
    bits = []
    if kind:
        bits.append(f"quota={kind}")
    if retry is not None:
        bits.append(f"retry={int(retry)}")
    return (";".join(bits) + ";") if bits else ""


class Ledger:
    def __init__(self, conn, limits: dict, quota_mod, path: Path):
        self.conn, self.limits, self.Q, self.path = conn, limits, quota_mod, path

    def blocked_s(self, resource: str | None, now: float | None = None) -> float:
        """쉼이 남은 초. 장부에 없는 자원 · 오류는 0(막지 않음)."""
        if not resource or resource not in self.limits:
            return 0.0
        try:
            return float(self.Q.cooling(self.conn, self.limits, resource, now=now))
        except Exception:  # noqa: BLE001 - fail-open
            return 0.0

    def blocked_all(self, resources, now: float | None = None) -> float:
        """모든 자원이 쉴 때만 그 중 가장 짧은 쉼(초). 하나라도 쓸 수 있으면 0."""
        waits = [self.blocked_s(r, now) for r in resources]
        return min(waits) if waits else 0.0

    def usable(self, models, now: float | None = None) -> list[str]:
        return [m for m in models if self.blocked_s(resource_for_model(m), now) <= 0]

    def note(self, resource: str | None, status: int, detail: str = "", now: float | None = None) -> dict | None:
        """호출 결과를 적는다 — 200 은 +1 · 쉼 풀기, 429 는 쉼. 그 밖은 적지 않는다."""
        if not resource or resource not in self.limits:
            return None
        try:
            if status == 200:
                self.Q.clear_limited(self.conn, resource)
                return self.Q.record(self.conn, self.limits, resource, 1, now=now)
            if status == 429:
                kind, retry = classify_429(detail)
                return self.Q.mark_limited(self.conn, self.limits, resource, whole_window=(kind == "day"),
                                           seconds=None if kind == "day" else retry,
                                           reason=f"429:{kind or '?'}", now=now)
        except Exception:  # noqa: BLE001 - fail-open
            return None
        return None

    def set_used(self, resource: str | None, used: int, now: float | None = None) -> None:
        """이 창의 쓴 양을 바깥의 정확한 수로 맞춘다(올리기 · 내리기 모두). 쉼은 건드리지 않는다."""
        spec = self.limits.get(resource or "")
        if not spec:
            return
        try:
            import time
            t = time.time() if now is None else float(now)
            have = int(self.Q.status(self.conn, {resource: spec}, now=t)[0]["used"])
            if int(used) != have:
                self.Q.record(self.conn, self.limits, resource, int(used) - have, now=t)
        except Exception:  # noqa: BLE001 - fail-open
            pass

    def spend(self, resource: str | None, now: float | None = None) -> dict | None:
        """몫을 쓴 실패 한 번 — 쉼은 건드리지 않고 +1."""
        if not resource or resource not in self.limits:
            return None
        try:
            return self.Q.record(self.conn, self.limits, resource, 1, now=now)
        except Exception:  # noqa: BLE001 - fail-open
            return None

    def sync(self, resource: str | None, day: str, used: int, now: float | None = None) -> int:
        """Worker 가 센 오늘(UTC) 수가 장부보다 많으면 차이만큼 더한다 — 고르게 쓰기가 실제 몫을 본다.

        2호기 대신 돌기 · 다른 호출자가 쓴 몫도 들어온다. 날짜가 이 창(UTC 날짜)과 다르면 하지 않는다. 더한 수.
        """
        spec = self.limits.get(resource or "")
        if not spec or spec.get("window") != "day_utc":
            return 0
        try:
            import time
            from datetime import datetime, timezone
            t = time.time() if now is None else float(now)
            if datetime.fromtimestamp(t, timezone.utc).date().isoformat() != day:
                return 0
            have = int(self.Q.status(self.conn, {resource: spec}, now=t)[0]["used"])
            gap = int(used) - have
            if gap > 0:
                self.Q.record(self.conn, self.limits, resource, gap, now=t)
            return max(0, gap)
        except Exception:  # noqa: BLE001 - fail-open
            return 0

    def exhaust(self, resource: str | None, reason: str = "", now: float | None = None) -> dict | None:
        """창이 끝나야 풀리는 한도(예: 브리지 Worker 의 daily_cap)를 적는다."""
        if not resource or resource not in self.limits:
            return None
        try:
            return self.Q.mark_limited(self.conn, self.limits, resource, whole_window=True,
                                       reason=reason, now=now)
        except Exception:  # noqa: BLE001 - fail-open
            return None

    def paced(self, resource: str | None, now: float | None = None) -> bool:
        """하루 한도를 하루 전체에 고르게 쓴다 — 쓴 양이 pace_line 기준선 이상이면 True.

        2026-12-07 실측: 브리지 하루 상한 30 이 저녁 7~8시 KST 에 닿아 밤새 chatgpt 차례가 비었다.
        2026-12-24 (T461): workers_ai_gpt_oss 는 시간당 기준선(pace_line 참고, 2026-12-26 부터 '1.0 × 경과 시간 + 1' · 최대 25).
        2026-12-25: claude_routine_runs 는 '상한/24 × 경과 시간 + 1' 기준선(pace_line 참고).
        하루 창(day_*)만 고르게 한다. 장부 오류는 False(막지 않음).
        """
        spec = self.limits.get(resource or "")
        if not spec or not str(spec.get("window", "")).startswith("day"):
            return False
        try:
            import time
            t = time.time() if now is None else float(now)
            row = self.Q.status(self.conn, {resource: spec}, now=t)[0]
            left = self.Q.reset_at(spec["window"], t) - t
            elapsed = max(0.0, min(1.0, 1.0 - left / 86400.0))
            limit = float(spec["limit"])
            # 2026-12-21: 기준선(상한 × 지난 몫 + 버스트)이 저녁에 상한을 넘으면(claude 22 → 20:44 KST) 상한에 닿은 뒤에도
            # False 가 돼 차례가 열렸다(쉼은 429 로만 생겨 blocked_all 도 0). 기준선을 상한으로 자른다.
            return float(row["used"]) >= pace_line(resource, elapsed, limit)
        except Exception:  # noqa: BLE001 - fail-open
            return False

    def public_view(self, resources, now: float | None = None) -> dict:
        """공개 상태용 — 쉼은 남은 초가 아니라 끝나는 시각(분 단위)으로 싣는다.

        상태 지문(bridge.state_fingerprint)에 들어가므로 실행마다 바뀌는 값을 넣지 않는다
        (바뀌면 Worker 에 다시 올리고 KV 를 2건 쓴다).
        """
        out = {}
        try:
            import time
            from datetime import datetime, timezone
            t = time.time() if now is None else float(now)
            for row in self.Q.status(self.conn, self.limits, now=t):
                if row["resource"] not in resources:
                    continue
                item = {"used": int(row["used"]), "limit": int(row["limit"]), "state": row["state"]}
                if row.get("cooling_s"):
                    rec = self.conn.execute("SELECT until FROM cooldown WHERE resource=?",
                                            (row["resource"],)).fetchone()
                    if rec:
                        item["state"] = "resting"
                        item["rest_until"] = datetime.fromtimestamp(float(rec["until"]), timezone.utc) \
                            .isoformat(timespec="minutes")
                out[row["resource"]] = item
        except Exception:  # noqa: BLE001 - fail-open
            return {}
        return out

    def view(self, resources=None, now: float | None = None) -> dict:
        """상태 파일용 요약 {자원: {used, limit, state, cooling_s?}}."""
        try:
            rows = self.Q.status(self.conn, self.limits, now=now)
        except Exception:  # noqa: BLE001 - fail-open
            return {}
        want = set(resources) if resources else None
        out = {}
        for r in rows:
            if want is not None and r["resource"] not in want:
                continue
            item = {"used": r["used"], "limit": r["limit"], "state": r["state"]}
            if r.get("cooling_s"):
                item["cooling_s"] = r["cooling_s"]
            out[r["resource"]] = item
        return out


def _find_tools(repo) -> Path | None:
    """기준본 저장소(store.repo())의 tools — 거기 장부 코드가 없으면 None."""
    if not repo:
        return None
    tools = Path(repo).expanduser() / "tools"
    if (tools / "resilience" / "quota.py").is_file() and (tools / "resilience" / "quotas.json").is_file():
        return tools
    return None


def open_ledger(root, repo=None) -> Ledger | None:
    """<root>/ledger.db 장부를 연다. 쓸 수 없으면 None — 부르는 쪽은 예전처럼 돈다."""
    if str(os.environ.get("FOURAI_LEDGER", "1")).strip().lower() in _OFF:
        return None
    try:
        tools = _find_tools(repo)
        if tools is None:
            return None
        root = Path(root).expanduser().resolve()
        key = (str(root), str(tools))
        if key in _CACHE:
            return _CACHE[key]
        if str(tools) not in sys.path:
            sys.path.append(str(tools))  # 뒤에 붙인다 — 허브 · 표준 모듈을 가리지 않는다
        from resilience import quota as Q
        from resilience import store as S
        limits = Q.load_limits(tools / "resilience" / "quotas.json")
        root.mkdir(parents=True, exist_ok=True)
        path = root / "ledger.db"
        ledger = Ledger(S.connect(path), limits, Q, path)
        _CACHE[key] = ledger
        return ledger
    except Exception:  # noqa: BLE001 - fail-open
        return None
