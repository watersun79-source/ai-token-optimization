# -*- coding: utf-8 -*-
"""한 회차 실행 — 4개 슬롯의 제출을 모아 합의·충돌·보상·기억 승격까지 끝낸다.

중요한 구분
  real  = mode 가 local(피클 분신) 또는 live(실제 AI가 넣은 제출)인 것 → 합의·보상·기억에 반영
  mock  = 키가 없을 때 파이프라인을 시험하려고 만든 것 → `simulation` 에만 남기고 절대 세지 않는다
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import consensus as C
from . import ledger as L
from . import memory
from . import pipeline as P
from . import reward as R
from . import selfupdate as SU
from . import heal as H
from . import routine as RT
from . import board as B
from .schema import AGENTS, KST, now_iso, parse_iso, scrub, sha256_hex, validate_submission
from .store import HubStore

HUB_DIR = Path(__file__).resolve().parents[1]


def hub_info(store: HubStore | None = None) -> dict | None:
    """설치본 지문 · 저장소 사본 지문 · 마지막 자동 업데이트 — 상태 게시를 막지 않게 실패는 None.

    store 가 있으면 무료 한도 장부(quota)와 이 호기의 저장소 시험 요약(repo_tests)도 싣는다.
    repo_tests: 2026-12-08 1호기만 tests_ok=false(2호기는 같은 커밋에서 true)인데 원격에서는 어느
    시험인지 볼 길이 없었다 — 동기화가 남긴 fleet-status.json 의 tests 절을 짧게 · 개인정보를 지워 싣는다.
    """
    try:
        info = SU.build_info(HUB_DIR)
    except Exception:  # noqa: BLE001
        return None
    if store is None:
        return info
    tests = _repo_tests(store)
    if tests is not None:
        info["repo_tests"] = tests
    try:
        gw = gemini_worker_public(store.root)
        if gw:
            info["gemini_worker"] = gw
    except Exception:  # noqa: BLE001
        pass
    try:
        ledger = L.open_ledger(store.root, store.repo())
        if ledger is not None:
            follow_fire_stats(store.root, ledger)
            res = [r for r in (L.resource_for_model(m) for m in L.gemini_models()) if r] + [
                L.CHATGPT_BRIDGE, L.CLAUDE_ROUTINE]
            view = ledger.public_view(res)
            if view:
                info["quota"] = view
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import lease as LS
        held = LS.public(store)
        if held:
            info["lease"] = held  # 누가 지휘 임대를 쥐었나(h1 · h2, neon · solo) — 바뀔 때만 바뀐다
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import doctor as D
        seen = D.public(store)
        if seen:
            info["doctor"] = seen  # 허브 의사의 마지막 진단(수준 · 코드) — 다른 AI 가 차례에 읽고 돕는다
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import digest as DG
        day = DG.read(store.root)
        if day.get("day"):
            info["daily"] = day  # 어제 하루 요약(KST) — 하루에 한 번만 바뀐다. 피클은 이것만 읽으면 된다
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import heal as H
        healed = H.public(store.root)
        if healed:
            info["heal"] = healed  # 자가 치유 이력(/4ai/brief 의 auto_healed) — 사건이 있을 때만 바뀐다
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import handoff as HO
        inbox = HO.public(store.root)
        if inbox:
            info["pickle_inbox"] = inbox  # 피클 인수인계 큐(/4ai/brief 의 pickle_inbox) — 쌓이거나 받을 때만 바뀐다
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import relay as RL
        rp = RL.public(store.root)
        if rp:
            # 원격 브라우저 중계 — 연결 여부 · Chromium · Lightpanda 만(일 수 · 시각은 상태 지문을 흔들어 게시가 늘어 빼다)
            info["relay"] = {"node": rp.get("node"), "connected": rp.get("connected"), "browser": rp.get("browser"),
                             "lightpanda": rp.get("lightpanda")}
            if rp.get("selftest"):
                info["relay"]["selftest"] = rp["selftest"]
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import webcheck_setup as WC
        wc = WC.public(HUB_DIR)
        if wc:
            info["webcheck"] = wc  # oracle-webcheck 설치 · 검증 요약(진단 · CLI · API · systemd) — 다시 설치할 때만 바뀐다
    except Exception:  # noqa: BLE001
        pass
    try:
        rt = RT.public(store.root, time.time(), _keys())
        if rt:
            info["claude_routine"] = rt  # claude 예약 작업 경로가 꺼짐(off) · 잠듦(dormant) — 평소에는 없다
    except Exception:  # noqa: BLE001
        pass
    try:
        if str(HUB_DIR) not in sys.path:
            sys.path.insert(0, str(HUB_DIR))
        from adapters import copilot_adapter
        cp = copilot_adapter.CopilotAdapter().public()
        if cp:
            info["copilot"] = cp  # claude 칸 대체 경로(Copilot CLI) — 켰을 때만. 하루 · 달 수와 마지막 결과
    except Exception:  # noqa: BLE001
        pass
    return info


def _attach_usage(store: HubStore, state: dict) -> None:
    """모든 AI · 서버 사용량(ai_hub/usage.py)을 맨 위 usage 로 — 상태 지문에는 들지 않는다."""
    try:
        from . import usage as U
        snap = U.snapshot(store)
        if snap:
            state["usage"] = snap
    except Exception:  # noqa: BLE001
        pass


FIRE_STATS = "fire-stats.json"
# claude 차례가 열렸는데 감시가 이만큼(회차 한 번) Fire 를 보내지 않으면 30분 시한을 기다리지 않고 넘긴다.
# 2026-12-08 10:04~12:40 KST: 허브 장부는 '몫 안'(12/22 + 여유 3)이라 차례를 열었지만 감시는 자기 규칙으로
# Fire 를 보내지 않아, claude 차례마다 30분을 서서 회차가 10~20분 → 50분 간격으로 늘었다.
NO_FIRE_S = 9 * 60
GEMINI_STATE = "gemini-worker-state.json"
GEMINI_SILENT_S = 300  # 워커는 10초마다 심장 박동을 적는다 — 5분 넘게 없으면 죽은 것
# 일시 실패(모델 혼잡 · 한도) — 최근 이 시간 안에 턴을 성공시켰다면 '실패'로 올리지 않는다.
# 2026-12-15: gemini-3.5-flash-lite 의 구글 측 503("high demand") 한 번에 상태가 failing 이 됐다가
#   다음 성공(≈60초 뒤)에 꺼지는 일이 반복돼, 아침 카드와 doctor Slack 경고가 하루에도 여러 번 흔들렸다.
GEMINI_TRANSIENT_S = 900
GEMINI_TRANSIENT_CODES = ("http_503", "http_429")
_CODE = re.compile(r"(http_\d{3}|[a-z][a-z_]{0,23})(:[a-z_]{1,23})?")
_ISO = re.compile(r"[^0-9T:+\-Z.]")


def _code(value) -> str:
    """공개해도 되는 오류 코드만(http_404 · urlerror · no_json:cut 꼴) — 아니면 'other'. 주소 · 키 · 본문은 못 지난다."""
    raw = str(value or "").strip().lower()
    return raw if _CODE.fullmatch(raw) else ("other" if raw else "")


def follow_fire_stats(root, ledger, now: float | None = None) -> int | None:
    """claude_routine_runs = 오라클 claude_fire_watcher 가 센 오늘(KST) 파이프라인 turn Fire 수(fire-stats.json).

    Fire 한 번이 Claude 예약 작업 세션 하나 — 구독 사용량 그 자체다. 2026-12-08: 제출 수로 세었더니
    06:20→06:54 KST 에 1→16 으로 부풀어(시험 제출 · 중복 제출) claude 차례가 quota_paced 로 막혔다.
    2026-12-31 T630: 감시 워커의 장애 깨우기(failure)·판 깨우기(board) Fire 도 fired 에는 들어가지만
    파이프라인 claude 차례 몫을 쓰는 건 turn 발사뿐이다 — fired_turn 이 있으면 그것을 쓰고,
    없는 예전 fire-stats.json 은 fired 로 대신한다(하루 상한 CLAUDE_FIRE_DAILY_CAP 24 는 그대로).
    파일이 없거나 오늘 것이 아니면 None(예전처럼 제출 수로 센다).
    """
    if ledger is None:
        return None
    try:
        d = json.loads((Path(root) / FIRE_STATS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t = time.time() if now is None else float(now)
    if not isinstance(d, dict) or d.get("day") != datetime.fromtimestamp(t, KST).date().isoformat():
        return None

    def _count(value) -> int | None:
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    fired = _count(d.get("fired"))
    if fired is None:
        return None
    count = _count(d.get("fired_turn"))
    if count is None:
        count = fired  # 예전 fire-stats.json — 종류 구분이 없으니 전체 성공 발사로 센다
    ledger.set_used(L.CLAUDE_ROUTINE, count, now=t)
    return count


def gemini_worker_public(root, now: float | None = None, code_dir=None) -> dict | None:
    """상주 gemini_worker 상태 — ok · failing(+오류 코드) · quota_cooldown · silent.

    stale_code: 워커가 설치본과 다른(옛) 코드로 돈다. restart: 지키미(gemini_watch)가 마지막으로 다시 띄운 때.

    retrying: 마지막 시도가 일시 실패(503·429)지만 최근 15분 안 성공이 있어 ok 로 둔 경우 그 코드.

    상태 지문에 들어가므로 실행마다 바뀌는 값(경과 초)은 싣지 않는다. 2026-12-08: gemini 차례가 9분 넘게
    서 있었는데 원격에서는 워커가 살았는지 · 왜 실패하는지 볼 길이 없었다.
    """
    try:
        s = json.loads((Path(root) / GEMINI_STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(s, dict):
        return None
    t = time.time() if now is None else float(now)
    beat = parse_iso(str(s.get("last_heartbeat") or ""))
    last = s.get("last_result") if isinstance(s.get("last_result"), dict) else {}
    if beat is None or t - beat.timestamp() > GEMINI_SILENT_S:
        out = {"state": "silent"}
    elif last.get("action") == "failed":
        err = _code(last.get("error")) or "unknown"
        turn = parse_iso(str(s.get("last_turn_at") or ""))
        recent_ok = turn is not None and (t - turn.timestamp()) <= GEMINI_TRANSIENT_S
        if err in GEMINI_TRANSIENT_CODES and recent_ok:
            out = {"state": "ok", "retrying": err}  # 일시 실패 · 최근 성공이 있으니 곧 회복된다
        else:
            out = {"state": "failing", "error": err}
    elif last.get("why") == "quota_cooldown":
        out = {"state": "quota_cooldown"}
    else:
        out = {"state": "ok"}
    if s.get("last_turn_at"):
        out["last_turn_at"] = _ISO.sub("", str(s["last_turn_at"]))[:25]
    try:
        from . import gemini_watch as W
        here = Path(code_dir) if code_dir else Path(__file__).resolve().parents[1]
        if s.get("code") != W.code_fingerprint(here) and W.code_settled_for(here, t) > W.STALE_GRACE_S:
            out["stale_code"] = True
        restart = W.last_restart(root)
        if restart:
            out["restart"] = {"at": _ISO.sub("", restart["at"])[:25], "why": _code(restart["why"])}
    except Exception:  # noqa: BLE001
        pass
    return out


def _repo_tests(store: HubStore) -> dict | None:
    """fleet-status.json 의 tests 절 — 짧은 값만, 목록은 5개 · 120자까지, 개인정보 치환."""
    try:
        data = json.loads(_fleet_path(store).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    tests = data.get("tests") if isinstance(data, dict) else None
    if not isinstance(tests, dict):
        return None
    out: dict = {}
    for key, val in list(tests.items())[:16]:
        if isinstance(val, (bool, int, float)) or val is None:
            out[key] = val
        elif isinstance(val, str):
            out[key] = val[-240:]
        elif isinstance(val, list):
            out[key] = [str(x)[:120] for x in val[:5]]
    cleaned, _hits = scrub(out)
    return cleaned

# 차례 시한(분). 한 AI 가 이만큼 안 내면 그 차례만 skipped 로 닫고 다음 AI 가 잇는다.
# 2026-12-06 17:34 이후 ChatGPT 차례에서 4시간 넘게 0/4 로 멈춘 실측이 근거다.
# 0 이면 끈다(예전처럼 무한정 기다림). 키 파일 또는 환경변수 FOURAI_TURN_TIMEOUT_MIN.
DEFAULT_TURN_TIMEOUT_MIN = 30.0

# 기다려도 오늘은 풀리지 않는 차례 오류 — 시한까지 기다리지 않고 그 차례를 바로 skipped 로 닫는다.
# daily_cap: 브리지 Worker 의 Workers AI 하루 상한(LLM_DAILY_CAP) 소진, 00:00 UTC(09:00 KST)에 풀린다.
# 2026-12-07 실측: 파이프라인이 시간당 약 3번 chatgpt 를 불러(09:00~12:41 KST 10번) 상한 30 이
# 저녁 7~8시 KST 에 닿는다. 그 뒤 매 파이프라인이 chatgpt 차례에서 30분씩 서 있지 않게 한다.
# quota_exhausted: 한도 장부(ai_hub/ledger.py)가 그 차례의 무료 모델이 모두 오래(L.SKIP_AFTER_S 이상)
# 쉬어야 한다고 적었다(제공자 429 · 브리지 daily_cap). 부르지도 기다리지도 않고 바로 넘긴다.
# quota_paced: 브리지 하루 상한(30)을 하루에 고르게 쓴다(L.paced) — 몫을 넘으면 부르지 않고 바로 넘긴다.
SKIP_NOW_ERRORS = ("daily_cap", "quota_exhausted", "quota_paced", "backoff",  # backoff: 자가 치유가 중계를 쉬게 했다
                   "routine_off", "routine_dormant")  # claude 예약 작업 경로가 꺼짐 · 잠듦(ai_hub.routine)
BRIDGE_ERROR = "bridge_error"  # 브리지가 몫을 센 실패 — 바로 건너뛴다(이유에 오류 종류를 남긴다)


def _keys(keys_path=None) -> dict:
    try:
        if str(HUB_DIR) not in sys.path:
            sys.path.insert(0, str(HUB_DIR))
        from adapters import base
        return base.load_keys(keys_path)
    except Exception:  # noqa: BLE001
        return {}


def turn_timeout_s(keys_path=None) -> float:
    raw = os.environ.get("FOURAI_TURN_TIMEOUT_MIN")
    if raw is None:
        hub_dir = Path(__file__).resolve().parents[1]
        if str(hub_dir) not in sys.path:
            sys.path.insert(0, str(hub_dir))
        from adapters import base
        raw = base.load_keys(keys_path).get("FOURAI_TURN_TIMEOUT_MIN")
    try:
        minutes = float(raw) if raw not in (None, "") else DEFAULT_TURN_TIMEOUT_MIN
    except ValueError:
        minutes = DEFAULT_TURN_TIMEOUT_MIN
    return max(0.0, minutes) * 60.0


def _now_pair(now: datetime | None) -> tuple[datetime, str]:
    dt = now or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt, dt.astimezone(KST).isoformat(timespec="seconds")


def _skip_ts(now: datetime | None) -> str:
    """차례를 건너뛸 때 completed_at 에 찍을 '지금' 시각(KST ISO).

    2026-12-31 T630: 예전에는 run_pipeline 시작 때 한 번 잡아 둔 now_s 를 썼다. 앞 차례(중계 호출)가
    몇십 초 걸린 뒤 즉시 건너뛴 차례가 앞 차례보다 이른 시각으로 찍혔다(02:04:10 < 02:04:28).
    시계를 주입한 시험(now 인자)은 그 시각을 그대로 쓰고, 실운영(now=None)은 부를 때의 시계를 쓴다.
    """
    return _now_pair(now)[1]


DEFAULT_QUESTIONS = [
    "이번 회차 공용 기억에서 확정할 것과 미검증으로 남길 것은 무엇인가",
    "오라클 1·2호기 상태에서 다음에 고칠 것은 무엇인가",
    "4-AI 협업 규칙에서 충돌하는 항목은 무엇인가",
    "장기 기억으로 승격할 만한 사실은 무엇인가",
    "다음 회차에 각 AI가 맡을 일은 무엇인가",
]


def _adapters(keys_path=None, root=None):
    hub_dir = Path(__file__).resolve().parents[1]
    if str(hub_dir) not in sys.path:
        sys.path.insert(0, str(hub_dir))
    from adapters import (anthropic_adapter, copilot_adapter, gemini_adapter, openai_adapter,
                          pickle_adapter, relay_adapter)

    def slot(native, name):
        # 직접 API 키가 없으면 중계(FOURAI_RELAY_URL)로 같은 프롬프트를 보내 실제 답을 받는다.
        return relay_adapter.Preferred(native, relay_adapter.RelayAdapter(name, keys_path))

    return {
        "pickle": pickle_adapter.PickleAdapter(root or hub_dir),
        "chatgpt": slot(openai_adapter.OpenAIAdapter(keys_path), "chatgpt"),
        "gemini": slot(gemini_adapter.GeminiAdapter(keys_path), "gemini"),
        # claude 칸: API 키 → Copilot CLI(FOURAI_COPILOT=1, 하루 상한) → 중계. 셋 다 꺼지면 예전처럼
        # 오라클 감시가 Claude 예약 작업을 Fire 로 깨워 채운다(Pro 가 끝나면 no_fire 로 건너뛴다).
        "claude": slot(relay_adapter.Chain(anthropic_adapter.AnthropicAdapter(keys_path),
                                           copilot_adapter.CopilotAdapter(keys_path)), "claude"),
        "mocks": {
            "chatgpt": openai_adapter.mock_proposal,
            "gemini": gemini_adapter.mock_proposal,
            "claude": anthropic_adapter.mock_proposal,
        },
    }


def _submission_from(raw: dict, canonical: str) -> tuple[dict | None, list[str], int]:
    raw = {k: v for k, v in (raw or {}).items() if not str(k).startswith("_")}  # 어댑터 내부 표시는 싣지 않는다
    raw.setdefault("canonical_sha", canonical)
    raw.setdefault("created_at", now_iso())
    return validate_submission(raw)


def run_round(store: HubStore, question: str | None = None, allow_mock: bool = True,
              bridge_ok: bool | None = None, keys_path=None, extra_submissions: list[dict] | None = None,
              source: str = "local", collect_adapters: bool = True) -> dict:
    with store.lock():
        prev = store.state()
        rounds_done = int(prev.get("rounds") or 0) + 1
        questions = DEFAULT_QUESTIONS
        qpath = store.root / "questions.json"
        try:
            custom = json.loads(qpath.read_text(encoding="utf-8"))
            if isinstance(custom, list) and custom:
                questions = [str(x) for x in custom]
        except (OSError, ValueError):
            pass
        q = question or questions[(rounds_done - 1) % len(questions)]
        repo = store.repo()
        canonical = memory.canonical_sha(repo)
        snippets = memory.search(repo, q, limit=3)

        adapters = _adapters(keys_path, root=repo)
        raw_submissions: list[dict] = []
        adapter_report: dict[str, dict] = {}
        errors = 0

        for name in (AGENTS if collect_adapters else ()):
            adapter = adapters[name]
            try:
                if name == "pickle":
                    proposal = adapter.propose(q, canonical)
                elif adapter.available():
                    proposal = adapter.propose(q, canonical, snippets)
                elif allow_mock:
                    proposal = adapters["mocks"][name](q, canonical, snippets)
                else:
                    proposal = None
            except Exception as exc:  # noqa: BLE001 - 한 어댑터 실패가 회차를 막지 않는다
                proposal = None
                adapter_report[name] = {"status": "error", "error": type(exc).__name__}
            if not proposal:
                adapter_report.setdefault(name, {"status": "absent"})
                continue
            if proposal.get("error"):
                adapter_report[name] = {"status": "error", "error": proposal.get("error"),
                                        "mode": proposal.get("mode")}
                errors += 1
                continue
            sub, errs, blocked = _submission_from(proposal, canonical)
            if sub is None:
                errors += 1
                adapter_report[name] = {"status": "invalid", "errors": errs, "pii_blocked": blocked}
                continue
            raw_submissions.append(sub)
            adapter_report[name] = {"status": "submitted", "mode": sub["mode"],
                                    "claims": len(sub["claims"]), "pii_blocked": blocked}

        # 허브 HTTP/브리지로 들어온 실제 제출(inbox)도 이번 회차에 합친다 — 단독 회차일 때만.
        # 파이프라인 마감 회차(collect_adapters=False)는 차례에 실제로 낸 제출(extra_submissions)만
        # 센다. 2026-12-07 00:44·02:04 실측: chatgpt·claude 차례가 시한으로 skipped 인데 24시간 큐의
        # 옛 제출 20건이 다시 합쳐져 quorum 4/4·live_agents 에 잡히고, 이미 풀린 옛 [확정]
        # ("1호기 tests_ok=false")이 회차마다 되살아났다.
        inbox_subs = (store.latest_round_submissions(max_age_h=24, limit=40)
                      if collect_adapters else [])
        for sub in inbox_subs:
            if sub.get("submission_id") in {s["submission_id"] for s in raw_submissions}:
                continue
            raw_submissions.append(sub)

        if extra_submissions:
            seen = {s["submission_id"] for s in raw_submissions}
            for item in extra_submissions:
                sub, errs, _blocked = _submission_from(item, canonical)
                if sub and sub["submission_id"] not in seen:
                    raw_submissions.append(sub)
                    seen.add(sub["submission_id"])
                elif sub is None:
                    errors += 1

        real = [s for s in raw_submissions if s.get("mode") in ("live", "local")]
        mock = [s for s in raw_submissions if s.get("mode") == "mock"]

        consensus = C.build_consensus(real)
        simulation = C.build_consensus(mock) if mock else None
        reward = R.compute_reward(consensus, raw_submissions, errors=errors, bridge_ok=bridge_ok,
                                  selfcheck_ok=True)
        blockers = sum(int((adapter_report.get(a) or {}).get("pii_blocked") or 0) for a in AGENTS)
        if blockers:
            reward["components"]["selfcheck"] = 0.0
            reward["rl_4ai_reward"] = round(sum(reward["components"].values()), 3)

        round_id = f"r4-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
        weights = store.update_weights(consensus, real, reward)
        promoted = store.promote_memory(consensus, round_id)

        confirmed = [c for c in consensus["clusters"] if c["status"] == "확정"][:5]
        unverified = [c for c in consensus["clusters"] if c["status"] == "미검증"][:5]
        next_actions = []
        for s in real:
            next_actions.extend(s.get("next_actions") or [])
        next_actions = list(dict.fromkeys(next_actions))[:8]

        state = {
            "version": "1.0",
            "round_id": round_id,
            "rounds": rounds_done,
            "at": now_iso(),
            "source": source,
            "question": q,
            "canonical_sha": canonical,
            "consensus_score": consensus["consensus_score"],
            "quorum": f"{consensus['quorum']}/4",
            "agents": consensus["agents"],
            "submitted": {k: v for k, v in adapter_report.items()},
            "inbox_used": len(inbox_subs),
            "reward": reward,
            "rl_4ai_reward": reward["rl_4ai_reward"],
            "reward_max": reward["max"],
            "confirmed": [{"key": c["key"], "text": c["text"], "agents": c["agents"],
                           "consensus": c["consensus"]} for c in confirmed],
            "unverified": [{"key": c["key"], "text": c["text"], "agents": c["agents"],
                            "consensus": c["consensus"]} for c in unverified],
            "conflicts": consensus["conflicts"],
            "next_actions": next_actions,
            "promoted": promoted,
            "memory_total": len(store.memory()),
            "agent_reliability": {a: weights["agents"].get(a, {}).get("ema") for a in AGENTS},
            "simulation": None if simulation is None else {
                "note": "키 없는 모의(mock) 제출 — 합의·보상·기억에 세지 않음",
                "agents": simulation["agents"],
                "consensus_score": simulation["consensus_score"],
                "claim_count": simulation["claim_count"],
            },
            "ok": consensus["quorum"] >= 1 and not consensus["conflicts"],
        }
        ps = P.PipelineStore(store.root)
        pl = ps.load()
        state["pipeline"] = P.summary(pl)
        if pl and P.expected_agent(pl):
            prev = pl["submissions"][-1]["agent"] if pl["submissions"] else "start"
            state["pipeline_handoff"] = P.build_handoff(consensus, pl["submissions"], prev,
                                                        canonical, pl["question"])
        else:
            state["pipeline_handoff"] = None
        state["state_sha16"] = sha256_hex(json.dumps(state, ensure_ascii=False, sort_keys=True))[:16]
        state["hub"] = hub_info(store)  # 지문 계산 뒤에 붙인다 — 배포 정보가 회차 내용 지문을 바꾸지 않게
        _attach_usage(store, state)
        store.write_state(state)
        _merge_fleet(store, state)

        bridge = render_bridge(state)
        store.write_bridge(bridge)
        record = {
            "round_id": round_id, "at": state["at"], "question": q,
            "quorum": state["quorum"], "consensus": consensus["consensus_score"],
            "reward": reward["rl_4ai_reward"], "conflicts": len(consensus["conflicts"]),
            "agents": consensus["agents"], "promoted": [p["key"] for p in promoted],
            "simulation": bool(simulation), "ok": state["ok"],
        }
        store.append_round(record)
        return {"state": state, "bridge": bridge, "record": record}


def render_bridge(state: dict) -> str:
    """SHARED_MEMORY.md·이슈 #33 에 그대로 붙이는 4줄 블록(개인정보 없음)."""
    conf = state.get("confirmed") or []
    unv = state.get("unverified") or []
    acts = state.get("next_actions") or []
    lines = [f"### 4AI {state['round_id']} · {state['at']}"]
    lines.append("[확정] " + (conf[0]["text"] if conf else "없음"))
    lines.append("[미검증] " + (unv[0]["text"] if unv else "없음"))
    lines.append("[다음 할 일] " + ("; ".join(acts[:2]) if acts else "다음 회차 제출 대기"))
    r = state.get("reward") or {}
    lines.append(
        f"canonical_sha: {state.get('canonical_sha', '')[:16]} · consensus: "
        f"{state.get('consensus_score')} · quorum {state.get('quorum')} · "
        f"conflicts {len(state.get('conflicts') or [])} · rl_4ai_reward "
        f"{r.get('rl_4ai_reward')}/{r.get('max')}")
    return "\n".join(lines)


def read_view(store: HubStore, topic: str = "") -> dict:
    st = store.state()
    mem = store.memory()
    if topic:
        mem = [m for m in mem if topic.lower() in (m.get("key", "") + m.get("text", "")).lower()]
    return {
        "round_id": st.get("round_id"),
        "at": st.get("at"),
        "question": st.get("question"),
        "canonical_sha": st.get("canonical_sha"),
        "consensus_score": st.get("consensus_score"),
        "quorum": st.get("quorum"),
        "reward": st.get("rl_4ai_reward"),
        "confirmed": st.get("confirmed", []),
        "unverified": st.get("unverified", []),
        "next_actions": st.get("next_actions", []),
        "conflicts": st.get("conflicts", []),
        "memory": mem[-10:],
        "pipeline": st.get("pipeline"),
        "pipeline_handoff": st.get("pipeline_handoff"),
        "how_to_submit": "ai_hub_cli.py pipeline submit --agent <이름> --file submission.json",
    }


# ── 순서형 파이프라인 (1 ChatGPT → 2 Claude → 3 Gemini → 4 피클) ─────────────
def _next_question(store: HubStore) -> str:
    qpath = store.root / "questions.json"
    questions = DEFAULT_QUESTIONS
    try:
        custom = json.loads(qpath.read_text(encoding="utf-8"))
        if isinstance(custom, list) and custom:
            questions = [str(x) for x in custom]
    except (OSError, ValueError):
        pass
    # 회차 수는 상태의 누적 카운터(rounds)로 센다. rounds.jsonl 은 읽을 때 최근 2,000줄로 잘려(_read_jsonl)
    # 2,000회를 넘으면 len 이 2,000 에 멈추고 같은 질문만 되풀이된다(정각 원탁 '같은 질문 반복' 검증이 잡을 일).
    try:
        n = int(store.state().get("rounds") or 0)
    except (TypeError, ValueError, AttributeError):
        n = 0
    if n <= 0:
        n = len(store.rounds())
    return questions[n % len(questions)]


def _fresh_pipeline(store: HubStore, question: str | None, canonical: str, keys_path=None) -> dict:
    """새 파이프라인 — 질문을 따로 받지 않았으면 협업 판(Worker /4ai/board)의 열린 질문을 먼저 쓴다.

    판에 질문이 없거나 닿지 않으면 예전처럼 기본 질문 차례(_next_question). 받은 할 일 번호는 board_task 에 둔다 —
    회차가 끝나면 B.finish 가 결과를 그 할 일에 달고 닫는다.
    """
    at = now_iso()
    fresh = P.new_pipeline(question or _next_question(store), canonical, at)
    if not question:
        ask = B.take_ask(store.root, fresh["id"], keys_path)
        if ask:
            fresh["question"] = ask["question"]
            fresh["board_task"] = ask["id"]
    return fresh


def _slot_resources(adapters: dict, agent: str, keys_path=None) -> list[str]:
    """그 차례가 쓰는 무료 한도 자원(장부 이름). 모르면 [] — 장부가 막지 않는다.

    · chatgpt: 브리지 Worker(Workers AI gpt-oss)로 갈 때만. 직접 키 · Groq 등은 장부 밖이다.
    · gemini: 허브 안에 Gemini 경로(키 · 중계)가 없고 gemini_worker 만 부를 때 — 그 워커의 모델들.
    · claude: 허브 안에 Claude 경로(키 · 중계)가 없을 때 — 오라클 감시가 Fire 로 깨우는 Claude 예약 작업.
    """
    try:
        hub_dir = Path(__file__).resolve().parents[1]
        if str(hub_dir) not in sys.path:
            sys.path.insert(0, str(hub_dir))
        from adapters import base, openai_adapter
        if agent == "chatgpt":
            picked = openai_adapter.route(base.load_keys(keys_path))
            return [L.CHATGPT_BRIDGE] if picked and picked[0].get("host") == "workers-ai" else []
        if agent == "gemini" and not adapters["gemini"].available():
            return [r for r in (L.resource_for_model(m) for m in L.gemini_models()) if r]
        if agent == "claude" and not adapters["claude"].available():
            return [L.CLAUDE_ROUTINE]
    except Exception:  # noqa: BLE001 - fail-open
        return []
    return []


def _adapter_proposal(adapters: dict, agent: str, question: str, canonical: str,
                      snippets: list[dict], handoff: dict, allow_mock: bool):
    adapter = adapters[agent]
    payload = dict(handoff)
    payload["_text"] = P.handoff_text(handoff)
    if agent == "pickle":
        return adapter.propose(question, canonical, handoff=payload), "local"
    if adapter.available():
        return adapter.propose(question, canonical, snippets, handoff=payload), "live"
    if allow_mock:
        return adapters["mocks"][agent](question, canonical, snippets, handoff=payload), "mock"
    return None, "absent"




def _fleet_path(store: HubStore) -> Path:
    cand = store.root.parent / "pickle-memory" / "fleet-status.json"
    return cand


def _merge_fleet(store: HubStore, state: dict) -> None:
    """~/pickle-memory/fleet-status.json 의 `4ai` 절만 갈아 끼운다 — 분신·sync 상태는 건드리지 않는다."""
    path = _fleet_path(store)
    if not path.parent.exists():
        return
    import fcntl
    lock_path = path.parent / ".4ai-fleet.lock"
    try:
        with open(lock_path, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = {}
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    data = {}
            except (OSError, ValueError):
                data = {}
            rw = state.get("reward") or {}
            pl = state.get("pipeline") or {}
            data["4ai"] = {
                "ok": bool(state.get("ok")),
                "at": now_iso(),
                "round": state.get("round_id"),
                "turn": pl.get("current"),
                "progress": pl.get("progress"),
                "consensus": state.get("consensus_score"),
                "reward": state.get("rl_4ai_reward"),
                "agents": sorted(set((rw.get("live_agents") or []) + (rw.get("local_agents") or []))),
                "mock": rw.get("mock_agents") or [],
            }
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
            fcntl.flock(lock, fcntl.LOCK_UN)
    except OSError:
        return

def _publish_pipeline_state(store: HubStore, p: dict) -> dict:
    """파이프라인이 아직 진행 중이어도 현재 턴·핸드오프를 state 에 실어 브리지가 내보내게 한다."""
    st = store.state() or {"version": "1.0", "rounds": 0, "ok": True,
                           "canonical_sha": p.get("canonical_sha", "")}
    st["pipeline"] = P.summary(p)
    cur = P.expected_agent(p)
    if cur:
        real = [s for s in p["submissions"] if s.get("mode") in ("live", "local")]
        prev = p["submissions"][-1]["agent"] if p["submissions"] else cur
        st["pipeline_handoff"] = P.build_handoff(C.build_consensus(real), p["submissions"],
                                                prev, p.get("canonical_sha", ""), p.get("question", ""))
    else:
        st["pipeline_handoff"] = None
    st["pipeline_at"] = now_iso()
    st["hub"] = hub_info(store)
    _attach_usage(store, st)
    store.write_state(st)
    _merge_fleet(store, st)
    return st

def seed_used(store: HubStore, prev: dict | None, created_at: str) -> list[str]:
    """새 파이프라인이 물려받을 '이미 쓴 제출' — 앞 회차 기록 ∪ 앞 회차보다 더 오래된 큐 항목.

    2026-12-06 17:14·17:24 실측 사고: 24시간 큐에는 여러 회차 제출이 남아 있고, 앞 회차 하나만
    물려받으면 그보다 오래된 회차(15:20·15:24)의 Gemini·Pickle 제출이 새 차례를 채워 4/4 로
    마감했다. 그래서 '앞 회차 기록'에 더해 '앞 회차가 열리기 전에 큐에 있던 제출'도 이미 쓴 것으로 둔다.
    (파이프라인이 아예 없을 때 큐에 있던 제출은 다음 파이프라인 차례를 채우는 것이 정상이다.)
    """
    used = carry_used(prev)
    made = parse_iso(created_at)
    prev_at = parse_iso(str((prev or {}).get("created_at") or ""))
    # 앞 회차에서 시한을 넘겨 건너뛴 AI 가 그 회차가 끝나기 전에 늦게 낸 제출은 앞 회차 질문에 대한
    # 답이다 — 새 회차(다른 질문)의 차례를 채우지 않게 이미 쓴 것으로 둔다.
    skipped = set(P.skipped_agents(prev))
    prev_done = parse_iso(str((prev or {}).get("completed_at") or ""))
    for sub in store.latest_round_submissions(max_age_h=24, limit=200):
        sid = sub.get("submission_id")
        if not sid or sid in used:
            continue
        when = parse_iso(str(sub.get("created_at") or ""))
        older_than_prev = prev_at is not None and (when is None or when < prev_at)
        older_than_now = made is not None and (when is None or when < made)
        late_for_skipped = (sub.get("agent") in skipped and prev_done is not None
                            and (when is None or when <= prev_done))
        # 앞 회차가 있으면 '앞 회차 시작 전' 항목이 곧 더 오래된 회차 것이다.
        if older_than_prev or late_for_skipped or (prev_at is None and not older_than_now):
            used.append(sid)
    return used


def carry_used(prev: dict | None) -> list[str]:
    """새 파이프라인이 물려받을 '이미 쓴 제출' 목록 — 앞 회차의 used ∪ 앞 회차에 기록된 모든 제출.

    2026-12-06 17:14 실측 사고: 새 파이프라인(p-17:07:34)이 16:54 회차의 Gemini·Pickle 제출을
    그대로 채워 4/4 로 마감했다(합의·보상이 실제 작업 없이 부푼다). 원인은 `pipeline start` 로
    만든 파이프라인이 앞 회차 `used` 만 물려받고, 앞 회차에 기록된 제출 id 는 몰랐던 것이다.
    시각으로 자르면 시험 고정값(14:00)까지 늙은 것으로 보므로, 기록된 id 로 정확히 가른다.
    """
    used = list((prev or {}).get("used") or [])
    for sub in (prev or {}).get("submissions") or []:
        sid = (sub or {}).get("submission_id")
        if sid and sid not in used:
            used.append(sid)
    return used


def submit_pipeline_turn(store: HubStore, agent: str, raw: dict, keys_path=None,
                         question: str | None = None, now: datetime | None = None) -> dict:
    """사람/AI 가 자기 차례에 한 번 제출한다. 차례가 아니면 거절한다.

    단, 앞 차례가 시한을 넘겨 멈춰 있으면 그 차례를 skipped 로 닫고 뒤 AI 의 제출을 받는다 —
    준비된 AI 가 다음 크론(최대 10분)을 기다리지 않고 바로 이어간다.
    """
    ps = P.PipelineStore(store.root)
    p = ps.load()
    canonical = memory.canonical_sha(store.repo())
    now_dt, _ = _now_pair(now)
    if p is None or p.get("status") == "completed":
        fresh = _fresh_pipeline(store, question, canonical, keys_path)
        prev_used = seed_used(store, p, fresh["created_at"])
        p = fresh
        if prev_used:
            p["used"] = prev_used
    want = P.expected_agent(p)
    if (want != agent and agent in P.ORDER and want in P.ORDER
            and P.ORDER.index(agent) > P.ORDER.index(want)):
        timeout_s = turn_timeout_s(keys_path)
        while want != agent and P.overdue(p, now_dt, timeout_s):
            P.skip_turn(p, want, _skip_ts(now), reason=f"overdue>{int(timeout_s // 60)}m;next_ready={agent}")
            want = P.expected_agent(p)
    want = P.expected_agent(p)
    if want != agent:
        raise ValueError(f"turn_order: expected={want} got={agent}")
    raw = dict(raw or {})
    raw.setdefault("agent", agent)
    raw.setdefault("canonical_sha", canonical)
    raw.setdefault("created_at", now_iso())
    raw.setdefault("mode", "live")
    sub, errors, blocked = validate_submission(raw, agent=agent)
    if sub is None:
        return {"ok": False, "errors": errors, "pii_blocked": blocked, "expected": want}
    interim = [s for s in p["submissions"] if s.get("mode") in ("live", "local")] + [sub]
    consensus_now = C.build_consensus(interim)
    nxt = P.next_agent(agent)
    handoff_out = P.build_handoff(consensus_now, p["submissions"] + [sub], agent,
                                  canonical, p["question"]) if nxt else None
    P.record_turn(p, agent, sub, sub.get("mode", "live"), handoff_out)
    ps.save(p)
    store.add_submissions([sub])
    result = {"ok": True, "turn": P.turn_for(p, agent), "handoff_out": handoff_out,
              "next": P.expected_agent(p), "progress": P.progress(p), "pii_blocked": blocked}
    if p["status"] != "completed":
        _publish_pipeline_state(store, p)
    if p["status"] == "completed":
        final = run_round(store, question=p["question"], allow_mock=False,
                          extra_submissions=p["submissions"], source="pipeline",
                          collect_adapters=False)
        result["state"] = final["state"]
        result["bridge"] = final["bridge"]
        if p.get("board_task"):
            result["board"] = B.finish(store.root, p["board_task"], final["state"], p.get("id", ""), keys_path)
    return result


def pipeline_status(store: HubStore) -> dict:
    ps = P.PipelineStore(store.root)
    p = ps.load()
    if not p:
        return {"pipeline": None, "hint": "ai_hub_cli.py pipeline start --question '…'"}
    cur = P.expected_agent(p)
    handoff = None
    if cur:
        real = [s for s in p["submissions"] if s.get("mode") in ("live", "local")]
        prev = p["submissions"][-1]["agent"] if p["submissions"] else cur
        handoff = P.build_handoff(C.build_consensus(real), p["submissions"], prev,
                                  p.get("canonical_sha", ""), p.get("question", ""))
    return {"pipeline": P.summary(p), "next_agent": cur, "handoff_to_next": handoff}


def run_pipeline(store: HubStore, question: str | None = None, allow_mock: bool = True,
                 bridge_ok: bool | None = None, keys_path=None, source: str = "cli",
                 now: datetime | None = None) -> dict:
    """차례대로 생성·이어받기·기록. 실제 AI 제출이 큐에 있으면 그것을 먼저 쓴다.

    지금 차례 AI 가 없고(키·제출 없음) 시한을 넘겼으면 그 차례를 skipped 로 닫고 다음으로 간다.
    """
    ps = P.PipelineStore(store.root)
    p = ps.load()
    canonical = memory.canonical_sha(store.repo())
    now_dt, _ = _now_pair(now)
    timeout_s = turn_timeout_s(keys_path)
    if p is None or p.get("status") == "completed":
        fresh = _fresh_pipeline(store, question, canonical, keys_path)
        prev_used = seed_used(store, p, fresh["created_at"])
        p = fresh
        if prev_used:
            # 지난 회차에서 이미 쓴 제출은 새 파이프라인에 다시 넣지 않는다 — 한 제출이 여러 회차에
            # 중복 계상돼 합의가 부풀던 문제를 막는다(새 차례는 새 제출·실제 AI 응답으로만 채운다).
            p["used"] = prev_used
        if p.get("board_task"):
            ps.save(p)  # 판에 '받음'을 적었다 — 회차가 중간에 끊겨도 어느 할 일인지 잃지 않게
    if question:
        p["question"] = question
        p["canonical_sha"] = canonical
    adapters = _adapters(keys_path, root=store.repo())
    inbox = store.latest_round_submissions(max_age_h=24, limit=60)
    ledger = L.open_ledger(store.root, store.repo())
    t_now = now_dt.timestamp()
    fires = follow_fire_stats(store.root, ledger, t_now)
    log = []
    while True:
        agent = P.expected_agent(p)
        if agent is None:
            break
        queued = [s for s in inbox
                  if s.get("agent") == agent and s.get("submission_id") not in p["used"]]
        sub = queued[-1] if queued else None
        mode = sub.get("mode", "live") if sub else None
        if (sub is not None and agent == "claude" and ledger and fires is None
                and sub.get("mode", "live") == "live"):
            # Fire 기록(fire-stats.json)이 없을 때만 — 예약 작업이 낸 차례 하나 = 오늘 몫 하나.
            for r in _slot_resources(adapters, agent, keys_path):
                ledger.note(r, 200, now=t_now)
        if sub is None:
            real = [s for s in p["submissions"] if s.get("mode") in ("live", "local")]
            prev = p["submissions"][-1]["agent"] if p["submissions"] else agent
            handoff = P.build_handoff(C.build_consensus(real), p["submissions"], prev,
                                      canonical, p["question"])
            snippets = memory.search(store.repo(), p["question"], limit=3)
            res = _slot_resources(adapters, agent, keys_path) if ledger else []
            routine_skip = (RT.decide(store.root, t_now, _keys(keys_path))
                            if agent == "claude" and not adapters["claude"].available() else None)
            if routine_skip:
                # Pro 만료 · 감시 침묵 — 열어 봐야 Fire 가 세션을 못 띄운다. 9~30분 서 있지 않고 바로 넘긴다.
                proposal, mode = {"agent": agent, "mode": "live", "error": routine_skip}, "live"
            elif res and ledger.blocked_all(res, now=t_now) >= L.SKIP_AFTER_S:
                # 장부가 '오늘(이 창)은 안 풀린다'고 한다 — 부르지 않는다(토큰 · 요청 0).
                proposal, mode = {"agent": agent, "mode": "live", "error": "quota_exhausted"}, "live"
            elif agent == "chatgpt" and H.backing_off(store.root, t_now):
                # 자가 치유(ai_hub.heal): 중계가 방금 시간 초과 · 502/504 로 넘어졌다 — 쉬는 동안 부르지 않는다.
                proposal, mode = {"agent": agent, "mode": "live", "error": "backoff"}, "live"
            elif (agent in L.PACED_AGENTS and res and L.pace_on(agent=agent)
                  and ledger.paced(res[0], now=t_now)):
                # 오늘 몫을 이미 썼다 — 남은 상한은 밤 회차를 위해 아껴 둔다. claude 는 차례가 열리지 않으니
                # 오라클 감시도 Fire 를 보내지 않는다(Claude 구독 사용량 0).
                proposal, mode = {"agent": agent, "mode": "live", "error": "quota_paced"}, "live"
            else:
                try:
                    proposal, mode = _adapter_proposal(adapters, agent, p["question"], canonical,
                                                       snippets, handoff, allow_mock)
                except Exception as exc:  # noqa: BLE001
                    proposal, mode = None, f"error:{type(exc).__name__}"
                worker = proposal.pop("_bridge_used", None) if isinstance(proposal, dict) else None
                if ledger and agent == "chatgpt" and res and mode == "live" and proposal:
                    err = proposal.get("error")
                    if err == "daily_cap":
                        ledger.exhaust(res[0], reason="daily_cap", now=t_now)
                    elif not err:
                        ledger.note(res[0], 200, now=t_now)
                    elif str(err).split(":")[0] not in L.BRIDGE_UNCOUNTED:
                        # Worker 가 이미 센 실패 — 장부에도 적고, 같은 차례를 10분마다 다시 불러 몫을 태우지 않는다.
                        ledger.spend(res[0], now=t_now)
                        proposal = {**proposal, "error": f"{BRIDGE_ERROR}:{err}"[:60]}
                    if worker:
                        ledger.sync(res[0], worker[0], worker[1], now=t_now)
                if agent == "chatgpt":
                    raw_err = (proposal.get("error") if isinstance(proposal, dict) else None) or (
                        mode[len("error:"):] if str(mode).startswith("error:") else None)
                    if raw_err and H.is_transient(raw_err):
                        # 일시 장애 — 다음 회차들이 같은 중계를 바로 다시 부르지 않게 쉬게 하고, 이 차례는 넘긴다.
                        H.on_bridge_timeout(store.root, str(raw_err), now=t_now)
                        if not (isinstance(proposal, dict) and proposal.get("error")):
                            proposal, mode = {"agent": agent, "mode": "live", "error": "backoff"}, "live"
            stalled = None
            if not proposal:
                stalled = {"agent": agent, "status": "waiting", "mode": mode}
            elif proposal.get("error"):
                stalled = {"agent": agent, "status": "error", "error": proposal["error"]}
            else:
                sub, errors, _blocked = _submission_from(proposal, canonical)
                if sub is None:
                    stalled = {"agent": agent, "status": "invalid", "errors": errors}
            if stalled:
                # 시한을 끈 설정(0)은 예전처럼 무한정 기다린다 — 바로 건너뛰기도 하지 않는다.
                err = str(stalled.get("error") or "")
                skip_now = (timeout_s > 0 and agent in P.SKIPPABLE
                            and (err in SKIP_NOW_ERRORS or err.startswith(BRIDGE_ERROR + ":")))
                if (not skip_now and agent == "claude" and fires is not None and timeout_s > 0
                        and stalled["status"] == "waiting" and agent in P.SKIPPABLE):
                    base = p.get("claude_fire_base")
                    if not isinstance(base, int) or base > fires:  # 처음 본 차례 · 자정(KST)에 다시 0 부터
                        p["claude_fire_base"] = fires
                    elif base == fires and P.overdue(p, now_dt, NO_FIRE_S):
                        stalled, skip_now = {**stalled, "error": "no_fire"}, True
                if skip_now or P.overdue(p, now_dt, timeout_s):
                    reason = (f"{stalled['error']};skip_now" if skip_now
                              else f"overdue>{int(timeout_s // 60)}m;{stalled['status']}")
                    P.skip_turn(p, agent, _skip_ts(now), reason=reason)
                    log.append({"agent": agent, "status": "skipped", "mode": "timeout",
                                "reason": reason})
                    ps.save(p)
                    continue
                log.append(stalled)
                break
        real = [s for s in p["submissions"] if s.get("mode") in ("live", "local")]
        interim = C.build_consensus(real + ([sub] if sub.get("mode") in ("live", "local") else []))
        nxt = P.next_agent(agent)
        handoff_out = P.build_handoff(interim, p["submissions"] + [sub], agent,
                                      canonical, p["question"]) if nxt else None
        P.record_turn(p, agent, sub, sub.get("mode", "live"), handoff_out)
        log.append({"agent": agent, "status": "done", "mode": sub.get("mode"),
                    "submission_id": sub["submission_id"]})
        # 차례마다 바로 저장한다 — 크론 timeout 이 다음 차례의 느린 중계 호출 중에 회차를 끊어도
        # 이미 받은 실제 답(과 그 슬롯의 호출 간격 기록)이 버려지지 않게.
        ps.save(p)
    ps.save(p)

    result = {"pipeline": P.summary(p), "log": log, "complete": p.get("status") == "completed"}
    if p.get("status") != "completed":
        _publish_pipeline_state(store, p)
    if p.get("status") == "completed":
        final = run_round(store, question=p["question"], allow_mock=allow_mock,
                          bridge_ok=bridge_ok, extra_submissions=p["submissions"],
                          source=source, collect_adapters=False)
        result.update(final)
        result["pipeline"] = P.summary(p)
        if p.get("board_task"):
            result["board"] = B.finish(store.root, p["board_task"], final.get("state") or {}, p.get("id", ""), keys_path)
    return result
