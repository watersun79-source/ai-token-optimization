#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemini_worker.py — 4-AI 허브의 Gemini 슬롯을 무료 API로 '거의 실시간' 자동 응답하는 경량 워커.

동작
  `~/4ai-hub/pipeline.json` 의 현재 차례(`expected_agent`)가 `gemini` 이면 곧바로
  ① 앞 턴(ChatGPT·Claude)의 handoff(확정/미검증/충돌/다음 할 일)와
  ② 기준본 발췌(memory.search)와
  ③ 오라클 1호기 서버 상태(load/RAM/disk/4ai 절)를 읽어
  Google Gemini 무료 API(gemini-3.5-flash-lite → gemini-3.5-flash)를 직접 호출하고,
  응답 JSON 을 4-AI 제출 스키마로 검증한 뒤 `3/4 → pickle` 로 넘긴다.
  넘긴 직후(pickle_turn.advance) 4번 피클 턴을 그 자리에서 채워 `4/4` 완주까지 수 초 안에 끝낸다
  — 10분 크론을 기다리지 않는다. 사람이 허브로 올려 둔 pickle 제출이 있으면 그것을 먼저 쓴다.

경계
  · 키는 `~/.gemini_api_key`(600) 한 곳에서만 읽고 로그·상태에 남기지 않는다.
  · 유료 모델·결제 경로를 쓰지 않는다. 실패하면 그 턴을 mock 으로 채우지 않고 다음 폴링에 다시 시도한다.
  · 한도 장부(four_ai_hub/ledger.py): 429 를 받은 모델은 쉬게 하고 부르지 않는다. 모든 모델이 쉬면
    API 를 부르지 않고 idle(quota_cooldown) — 예전에는 한도가 바닥나도 60초마다 두 모델을 다시 불렀다.
    쓴 양 · 쉼은 상태 파일 `quota` 에 보인다.
  · 기존 worker.py·pickle-clone·허브 크론에는 손대지 않는다(자기 프로세스·자기 로그만).
  · 표준 라이브러리만 쓴다.

쓰는 법
  python3 ~/4ai-hub/gemini_worker.py            # 상시 폴링(기본 10초)
  GEMINI_WORKER_ONCE=1 python3 ...              # 한 번만 점검(시험용)
환경변수
  FOURAI_ROOT(기본 ~/4ai-hub) · GEMINI_WORKER_POLL(기본 10) ·
  FOURAI_GEMINI_MODELS(기본 gemini-3.5-flash-lite,gemini-3.5-flash) · GEMINI_API_KEY(선택) ·
  PICKLE_TURN_ON(기본 1: gemini 제출 직후 pickle 턴 즉시 완주) · PICKLE_TURN_INBOX(기본 1) ·
  GEMINI_WORKER_RELOAD(기본 1: 코드가 바뀌면 자기 자신을 다시 띄움) ·
  GEMINI_WEB_TOOLS(기본 1: 무료 API 웹 도구 부착) · GEMINI_SEARCH_COOLDOWN_S(기본 21600 = 6h)

웹 도구(2026-12-13 사용자 지시로 연동)
  Gemini 무료 API 의 `url_context`(URL 본문 읽기)와 `google_search`(검색 그라운딩)를 같은 호출에 붙인다.
  · `url_context` — 2026-12-13 실측: 무료 키 `gemini-3.5-flash-lite` 로 200 · `URL_RETRIEVAL_STATUS_SUCCESS`
    (en.wikipedia.org/wiki/Seoul 본문 인용 확인). 사이트가 막는 곳은 `URL_RETRIEVAL_STATUS_ERROR` 로 온다.
  · `google_search` — 같은 날 실측: 무료 등급 프로젝트(Billing 없음)에서는 모델을 가리지 않고 즉시
    429 RESOURCE_EXHAUSTED. Google 안내(2026-10-19, discuss.ai.google.dev)대로 검색 그라운딩은
    **유료 등급(Billing 연결) 프로젝트에서만** 열린다. 그래서 붙였다가 429 면 그 종류를 6시간 쉬게 하고
    (상태 `web_tools.search`), 유료 키가 들어오면 쉼이 풀린 뒤 자동으로 다시 붙는다.
  · 도구가 붙은 호출이 400·429 면 그 모델은 **도구만 떼고 한 번 더** 부른다 — 도구 한도 때문에
    3/4 턴을 잃지 않고, 모델 자체 한도(장부)도 도구 때문에 잘못 쉬지 않는다.
  · 응답의 `groundingMetadata`(검색) · `urlContextMetadata`(URL) 요약을 로그 `web` · 상태 `web_tools.last`
    에 남긴다(질의 수 · 출처 수 · URL 별 SUCCESS/ERROR). 본문 전체는 남기지 않는다.

코드 갱신
  상주 프로세스는 시작할 때 읽은 코드로 계속 돈다. selfupdate 가 `~/4ai-hub` 파일을 바꿔도 이 워커는
  옛 service 로 마감 회차(pickle_turn → run_round)를 계산했다 — 2026-12-07 08:44 KST 회차가 PR #40
  배포 뒤인데도 `inbox_used 38` · `quorum 4/4` 였다(동기화 ≠ 배포의 두 번째 층). 그래서 30초마다
  코드 지문(이 파일 · pickle_turn.py · four_ai_hub/*.py · adapters/*.py 내용)을 보고, 시작 때와 다르고
  그 새 지문이 60초 동안 그대로이며 selfupdate 잠금이 풀려 있으면 같은 인자로 자기 자신을 exec 한다.
  잠금 파일은 exec 때 닫혀(비상속 fd) 새 프로세스가 다시 잡는다. 지문은 상태 파일 `code` 에 남는다.
"""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from adapters import base  # noqa: E402
from four_ai_hub import consensus as C  # noqa: E402
from four_ai_hub import gemini_watch as W  # noqa: E402
from four_ai_hub import ledger as L  # noqa: E402
from four_ai_hub import memory  # noqa: E402
from four_ai_hub import pipeline as P  # noqa: E402
from four_ai_hub import service  # noqa: E402
from four_ai_hub.schema import now_iso  # noqa: E402
from four_ai_hub.store import HubStore  # noqa: E402

KST = timezone(timedelta(hours=9))
ROOT = Path(os.environ.get("FOURAI_ROOT") or "~/4ai-hub").expanduser().resolve()
KEY_FILE = Path(os.environ.get("GEMINI_KEY_FILE") or "~/.gemini_api_key").expanduser()
LOG_PATH = ROOT / "gemini-worker.log"
STATE_PATH = ROOT / "gemini-worker-state.json"
LOCK_PATH = ROOT / "gemini-worker.lock"
POLL = max(3, int(os.environ.get("GEMINI_WORKER_POLL") or 10))
MODELS = [m.strip() for m in (os.environ.get("FOURAI_GEMINI_MODELS")
                              or "gemini-3.5-flash-lite,gemini-3.5-flash").split(",") if m.strip()]
MAX_LOG = 512 * 1024
TIMEOUT = 60
PICKLE_ON = str(os.environ.get("PICKLE_TURN_ON", "1")).strip().lower() not in ("0", "false", "no", "off")
RELOAD_ON = str(os.environ.get("GEMINI_WORKER_RELOAD", "1")).strip().lower() not in ("0", "false", "no", "off")
CODE_FILES = W.CODE_FILES  # 지키미(four_ai_hub/gemini_watch.py)와 같은 지문을 본다
RELOAD_SETTLE_S = 60
RELOAD_EVERY_S = 30
WEB_TOOLS_ON = str(os.environ.get("GEMINI_WEB_TOOLS", "1")).strip().lower() not in ("0", "false", "no", "off")
SEARCH_COOLDOWN_S = max(600, int(os.environ.get("GEMINI_SEARCH_COOLDOWN_S") or 6 * 3600))
URL_COOLDOWN_S = max(300, int(os.environ.get("GEMINI_URL_COOLDOWN_S") or 3600))


# ---------------------------------------------------------------- 코드 갱신(자기 재시작)

def code_fingerprint(here: Path = HERE) -> str:
    """이 워커가 import 하는 코드의 내용 지문(16자)."""
    return W.code_fingerprint(here)


def selfupdate_busy(here: Path = HERE) -> bool:
    """selfupdate 가 파일을 바꾸거나 시험 · 되돌리기 중이면 True(그 잠금을 잡고 있다)."""
    lock_path = here / ".selfupdate" / "lock"
    if not lock_path.exists():
        return False
    try:
        with open(lock_path, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return False


class Reloader:
    """시작 때와 코드 지문이 다르고, 새 지문이 settle 초 동안 그대로이며, selfupdate 가 쉬고 있으면 새 지문을 돌려준다."""

    def __init__(self, here: Path = HERE, settle: float = RELOAD_SETTLE_S, every: float = RELOAD_EVERY_S,
                 clock=time.time):
        self.here, self.settle, self.every, self.clock = Path(here), settle, every, clock
        self.boot = code_fingerprint(self.here)
        self.pending: str | None = None
        self.since = 0.0
        self.last = float("-inf")

    def check(self) -> str | None:
        now = self.clock()
        if now - self.last < self.every:
            return None
        self.last = now
        cur = code_fingerprint(self.here)
        if cur == self.boot:
            self.pending = None
            return None
        if cur != self.pending:
            self.pending, self.since = cur, now
            return None
        if now - self.since < self.settle or selfupdate_busy(self.here):
            return None
        return cur


def maybe_reload(reloader: "Reloader | None", state: dict, execv=os.execv) -> bool:
    """바뀐 코드가 자리 잡았으면 기록하고 같은 인자로 자기 자신을 exec 한다(돌아오지 않는다)."""
    if reloader is None:
        return False
    new = reloader.check()
    if not new:
        return False
    log({"event": "reload", "pid": os.getpid(), "from": reloader.boot, "to": new})
    state["reload_to"] = new
    state["reload_at"] = now_iso()
    save_state(state)
    try:
        execv(sys.executable, [sys.executable, str(Path(__file__).resolve())] + sys.argv[1:])
    except OSError as exc:  # exec 실패면 옛 코드로라도 계속 돈다(잠금은 그대로 쥐고 있다)
        log({"event": "reload_failed", "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
        reloader.boot = new  # 같은 지문으로 매번 다시 시도하지 않는다
        return False
    return True


# ---------------------------------------------------------------- 로그·상태

def log(event: dict) -> None:
    row = dict(event)
    row.setdefault("at", now_iso())
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_LOG:
            os.replace(LOG_PATH, LOG_PATH.with_suffix(".log.1"))
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def save_state(state: dict) -> None:
    try:
        tmp = STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, STATE_PATH)
    except OSError:
        pass


# ---------------------------------------------------------------- 입력 읽기

def load_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    try:
        return KEY_FILE.read_text(encoding="utf-8").strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return ""


def server_status() -> str:
    """앞 턴 AI가 볼 '지금 이 서버' 실측 요약 — 짧게."""
    bits = [f"host={socket.gethostname()}"]
    try:
        one, five, fifteen = os.getloadavg()
        bits.append(f"load1={one:.2f} 5m={five:.2f} 15m={fifteen:.2f} cores={os.cpu_count()}")
    except OSError:
        pass
    try:
        mem = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition(":")
            mem[k] = int(v.strip().split()[0]) // 1024
        bits.append(f"mem_avail={mem.get('MemAvailable', 0)}MB/{mem.get('MemTotal', 0)}MB")
    except (OSError, ValueError, IndexError):
        pass
    try:
        du = shutil.disk_usage(str(ROOT))
        bits.append(f"disk_free={du.free // (1024 ** 3)}GB/{du.total // (1024 ** 3)}GB")
    except OSError:
        pass
    try:
        fleet = json.loads((ROOT.parent / "pickle-memory" / "fleet-status.json").read_text(encoding="utf-8"))
        hub = fleet.get("4ai") or {}
        if hub:
            bits.append("4ai: round={} turn={} progress={} reward={}".format(
                hub.get("round"), hub.get("turn"), hub.get("progress"), hub.get("reward")))
    except (OSError, ValueError):
        pass
    return " · ".join(bits)


def web_note(names: list[str]) -> str:
    """이번 호출에 붙은 웹 도구를 프롬프트에 알린다 — 있는 도구만 근거로, 출처는 kind='url'."""
    if not names:
        return ""
    return ("\n\n웹 도구(2026-12-13 사용자 지시로 연동, 이번 호출에 붙음): " + " · ".join(names) + ". "
            "도구가 실제로 가져온 내용만 근거로 쓰고, 그 근거는 evidence kind='url', ref=<도구가 준 실제 URL>, "
            "excerpt=<짧은 인용> 으로 적어라. 도구가 못 가져왔거나 결과가 비면 그 주장은 기준본 발췌로만 "
            "판단하고, 보지 못한 출처·URL 을 지어내지 마라.")


def build_prompt(question: str, canonical: str, snippets: list[dict], handoff: dict,
                 web_names: list[str] | None = None) -> str:
    payload = dict(handoff)
    payload["_text"] = P.handoff_text(handoff)
    text = base.instruction(question, canonical, snippets, "gemini", payload["_text"])
    return (text + web_note(list(web_names or [])) + "\n\n서버 상태(오라클, 실측): " + server_status() + "\n"
            "너의 역할은 '보완·연결'이다. 앞 단계 [확정]은 전제로만 쓰고, [미검증]은 발췌 근거를 붙여 "
            "확정하거나 refute 로 반박한다. 앞 단계 AI의 주장을 이어받을 때는 evidence kind='doc', "
            "ref='handoff:{에이전트명}' 로 인용해도 된다(주장을 그대로 확정으로 옮기지는 말고, 발췌로 "
            "뒷받침되면 확정·아니면 미검증 유지). 근거가 없으면 status=가설. 최소 2개 이상의 주장을 낸다.")


# ---------------------------------------------------------------- 웹 도구(url_context · google_search)

_WEB: dict = {"search": {}, "url": {}, "last": {}}
_WEB_KEYS = ("search", "url")


def load_web_state(path: Path | None = None) -> dict:
    """지난 상태 파일에서 웹 도구 상태(상태 · 쉼)를 이어받는다 — 재시작해도 6시간 쉼이 풀리지 않게."""
    try:
        prev = json.loads((path or STATE_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _WEB
    web = prev.get("web_tools") if isinstance(prev, dict) else None
    if isinstance(web, dict):
        for k in _WEB_KEYS:
            if isinstance(web.get(k), dict):
                _WEB[k] = dict(web[k])
        if isinstance(web.get("last"), dict):
            _WEB["last"] = dict(web["last"])
    return _WEB


def _cooling(kind: str, now: float | None = None) -> bool:
    """그 도구가 지금 쉼인가 — until_ts 가 지나면 자동으로 불러 본다(유료 키가 들어오면 스스로 복귀)."""
    st = _WEB.get(kind) or {}
    return st.get("state") == "cooldown" and float(st.get("until_ts") or 0) > (now if now is not None else time.time())


def web_tools_plan(now: float | None = None) -> tuple[list[dict], list[str], str]:
    """이번 호출에 붙일 도구 — `url_context` 는 상시, `google_search` 는 쉼이 아닐 때만.

    셋째 값은 검색 상태('on' · 'cooldown' · 'off') — 로그 · 상태에 그대로 남긴다.
    """
    if not WEB_TOOLS_ON:
        return [], [], "off"
    tools: list[dict] = []
    names: list[str] = []
    search = "cooldown" if _cooling("search", now) else "on"
    if search == "on":
        tools.append({"google_search": {}})
        names.append("google_search")
    if not _cooling("url", now):
        tools.append({"url_context": {}})
        names.append("url_context")
    return tools, names, search


def _set_cooldown(kind: str, why: str, seconds: int, now: float | None = None) -> None:
    """그 도구를 쉬게 한다 — 상태가 바뀔 때만 로그 한 줄(429 가 턴마다 쌓이지 않게)."""
    now = now if now is not None else time.time()
    was = bool(_cooling(kind, now))
    _WEB[kind] = {"state": "cooldown", "why": why, "at": now_iso(),
                  "until": datetime.fromtimestamp(now + seconds, KST).isoformat(timespec="seconds"),
                  "until_ts": now + seconds}
    if not was:
        log({"event": "web_tool_cooldown", "tool": kind, "why": why, "for_s": seconds})


def _set_ok(kind: str, detail: dict | None = None) -> None:
    if _cooling(kind):
        return  # 아직 쉬는 중이면 남은 시간을 그대로 둔다
    _WEB[kind] = {"state": "ok", "at": now_iso(), **(detail or {})}


def web_usage_of(data: dict) -> dict:
    """응답에서 웹 도구가 실제로 한 일만 뽑는다(질의 수 · 출처 수 · URL 별 상태). 본문은 남기지 않는다."""
    cand = ((data or {}).get("candidates") or [{}])[0]
    gm = cand.get("groundingMetadata") or {}
    ucm = cand.get("urlContextMetadata") or {}
    urls = []
    for u in (ucm.get("urlMetadata") or [])[:8]:
        if not isinstance(u, dict):
            continue
        urls.append({"url": str(u.get("retrievedUrl") or "")[:180],
                     "status": str(u.get("urlRetrievalStatus") or "")})
    return {"search_queries": len(gm.get("webSearchQueries") or []),
            "search_sources": len(gm.get("groundingChunks") or []),
            "urls": urls,
            "url_ok": sum(1 for u in urls if u["status"].endswith("SUCCESS"))}


def note_web_result(names: list[str], web: dict | None = None, status: int | None = None) -> None:
    """도구를 붙인 호출의 결과를 쉼 · 정상 상태로 반영한다."""
    if not names:
        return
    if status in (400, 403, 429):
        if "google_search" in names:
            _set_cooldown("search", f"http_{status}", SEARCH_COOLDOWN_S)
        if "url_context" in names:
            _set_cooldown("url", f"http_{status}", URL_COOLDOWN_S)
        return
    if not web:
        return
    if "google_search" in names:
        _set_ok("search", {"queries": web.get("search_queries"), "sources": web.get("search_sources")})
    if "url_context" in names:
        _set_ok("url", {"urls": len(web.get("urls") or []), "ok": web.get("url_ok")})
    _WEB["last"] = {"at": now_iso(),
                    "search_queries": web.get("search_queries"),
                    "search_sources": web.get("search_sources"),
                    "url_ok": web.get("url_ok"),
                    "urls": (web.get("urls") or [])[:4]}


# ---------------------------------------------------------------- Gemini 호출

def post(url: str, body: dict) -> tuple[int, dict | None, str]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"content-type": "application/json",
                                          "User-Agent": "pickle-4ai-gemini-worker/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read(600_000).decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw), ""
            except ValueError:
                return resp.status, None, "non_json_response"
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            # 429 의 한도 종류(PerDay · PerMinute)와 대기 초는 본문 뒤쪽에 있다 — 더 읽고 꼬리표로 남긴다.
            detail = exc.read(6000 if exc.code == 429 else 400).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            pass
        tag = L.tag_429(detail) if exc.code == 429 else ""
        return exc.code, None, f"http_{exc.code}:{tag}{detail[:180]}"
    except Exception as exc:  # noqa: BLE001 - 종류만 남긴다
        return 0, None, type(exc).__name__


def _text_of(data: dict) -> str | None:
    """응답에서 본문 텍스트만 — 모양이 다르면 None."""
    try:
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)
    except (KeyError, IndexError, TypeError):
        return None


def _tool_name(tool: dict) -> str:
    return next(iter(tool), "")


def tool_ladder(names: list[str]) -> list[list[str]]:
    """도구를 붙이는 차례 — 실패하면 먼저 검색을 떼고, 그래도 실패하면 도구를 모두 뗀다.

    2026-12-13 실측: 무료 등급에서는 google_search 가 429, url_context 는 200 이었다.
    검색 하나 때문에 URL 읽기까지 버리지 않도록 사다리를 둔다.
    """
    names = list(names or [])
    ladder = [names] if names else [[]]
    if "google_search" in names:
        ladder.append([n for n in names if n != "google_search"])
    if ladder[-1]:
        ladder.append([])
    return ladder


def call_gemini(key: str, prompt: str, models: list[str],
                ledger: "L.Ledger | None" = None, tools: list[dict] | None = None,
                names: list[str] | None = None) -> tuple[str | None, str, dict, list[dict]]:
    """성공하면 (model, text, usage, attempts) — 실패하면 (None, err, {}, attempts).

    ledger 가 있으면 모델의 최종 결과를 적는다 — 도구 때문에 난 429 는 모델을 쉬게 하지 않는다
    (도구만 떼고 같은 모델로 다시 부르고, 그 200 을 적는다).
    tools·names 가 있으면 웹 도구를 붙이고, 400·403·429 면 `tool_ladder` 대로 검색→전체를 덜어
    가며 다시 부른다(tools: [google_search, url_context] → [url_context] → []).
    """
    names = list(names or [])
    by_name = {_tool_name(t): t for t in (tools or [])}
    attempts: list[dict] = []
    for model in models:
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
               f":generateContent?key={key}")
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json",
                                 "maxOutputTokens": 1600},
        }
        failed: set[str] = set()
        status, data, err, step = 0, None, "no_attempt", []
        for step in tool_ladder(names):
            body.pop("tools", None)
            if step:
                body["tools"] = [by_name[n] for n in step if n in by_name]
            status, data, err = post(url, body)
            if status == 200 and data:
                break
            if step and status in (400, 403, 429):
                # 어느 도구가 막은 것인지 모르므로 이 단계의 도구를 다 실패로 적고, 다음 단계로.
                failed |= set(step)
                attempts.append({"model": model, "status": status, "error": err[:160], "tools": step})
                continue
            attempts.append({"model": model, "status": status, "error": err[:200], "tools": step})
            break
        if ledger is not None:
            ledger.note(L.resource_for_model(model), status, err)
        if status == 200 and data:
            text = _text_of(data)
            if text is None:
                attempts.append({"model": model, "status": status, "error": "shape", "tools": step})
                continue
            web = web_usage_of(data) if step else None
            if step:
                note_web_result(step, web)
            dropped = sorted(failed - set(step))  # 이 호출에서 빠졌으면 그 도구만 쉬게
            if dropped:
                note_web_result(dropped, None, 429)
            row = {"model": model, "status": status,
                   "tokens": (data.get("usageMetadata") or {}).get("totalTokenCount"), "tools": step,
                   **({"dropped": dropped} if dropped else {})}
            if web:
                row["web"] = {k: web.get(k) for k in ("search_queries", "search_sources", "url_ok", "urls")}
            attempts.append(row)
            if text.strip():
                return model, text, (data.get("usageMetadata") or {}), attempts
            attempts.append({"model": model, "error": "empty_text", "tools": step})
            continue
        if status in (401, 403):
            break  # 키 문제 — 다른 모델도 같다
    return None, (attempts[-1].get("error") if attempts else "no_model"), {}, attempts


def fail_code(attempts: list[dict]) -> str:
    """마지막 시도의 짧은 코드 — http_404 · URLError · empty_text 등(주소 · 키 · 본문은 넣지 않는다)."""
    a = attempts[-1] if attempts else {}
    if a.get("status"):
        return f"http_{int(a['status'])}"
    head = str(a.get("error") or "no_model").split(":")[0].split(" ")[0]
    # 예외 이름(URLError · TimeoutError …)이나 알려진 낱말만 — 그 밖(주소 · key=… 등)은 'other'
    if head in ("no_model", "empty_text", "shape", "non_json_response", "no_json") or (
            len(head) <= 30 and head[:1].isupper() and head.isalpha()
            and head.endswith(("Error", "Exception", "Timeout", "Disconnected"))):
        return head
    return "other"


# ---------------------------------------------------------------- 4/4 즉시 완주
def advance_pickle(store: HubStore, reason: str = "") -> dict | None:
    """3/4(gemini) 를 기록한 직후 4번 피클 턴을 즉시 채워 4/4 완주까지 잇는다.

    · 차례가 pickle 이 아니거나 이미 완료면 아무 것도 하지 않는다(pickle_turn 이 판정).
    · 사람이 허브로 올린 pickle 제출이 있으면 그것을 먼저 쓴다.
    · 이 함수의 실패가 gemini 턴 기록·워커 수명에 영향을 주지 않는다.
    """
    if not PICKLE_ON:
        return None
    try:
        import pickle_turn  # 같은 폴더 — 지연 import 로 워커 기동을 막지 않는다
        out = pickle_turn.advance(store, reason=reason)
    except Exception as exc:  # noqa: BLE001 - 즉시 완주는 보조 단계다
        out = {"action": "error", "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
        log({"event": "pickle_advance_error", "reason": reason, **out})
        return out
    if out.get("action") not in ("idle", "busy"):
        log({"event": "pickle_advance", "reason": reason,
             **{k: out.get(k) for k in ("action", "via", "progress", "round", "reward",
                                        "quorum", "sec", "why", "error")}})
    return out


# ---------------------------------------------------------------- 한도(쉼) 기록 — 바뀔 때만 한 줄

_QUOTA = {"waiting": False}


def quota_transition(waiting: bool, wait_s: float = 0.0, view: dict | None = None) -> None:
    """모든 모델이 쉬기 시작할 때와 다시 부를 때만 로그에 남긴다(10초 폴링마다 쌓이지 않게)."""
    if waiting and not _QUOTA["waiting"]:
        log({"event": "quota_wait", "retry_in_s": int(wait_s), "quota": view or {}})
    elif not waiting and _QUOTA["waiting"]:
        log({"event": "quota_resume"})
    _QUOTA["waiting"] = waiting


def gemini_resources(models=None) -> list[str]:
    return [r for r in (L.resource_for_model(m) for m in (models or MODELS)) if r]


# ---------------------------------------------------------------- 한 턴

def handle_turn(store: HubStore, key: str) -> dict:
    ps = P.PipelineStore(store.root)
    p = ps.load()
    if not p:
        return {"action": "idle", "why": "no_pipeline"}
    if p.get("status") == "completed":
        return {"action": "idle", "why": "pipeline_completed"}
    agent = P.expected_agent(p)
    if agent != "gemini":
        return {"action": "idle", "why": f"turn={agent}"}
    turn = P.turn_for(p, "gemini")
    if not turn or turn.get("status") != "waiting":
        return {"action": "idle", "why": f"gemini_status={turn and turn.get('status')}"}

    ledger = L.open_ledger(store.root, store.repo())
    models = ledger.usable(MODELS) if ledger else list(MODELS)
    if not models:
        # 모든 모델이 한도로 쉬는 중 — API 를 부르지 않는다. 오래 쉬면 run_pipeline 이 이 차례를 건너뛴다.
        wait = ledger.blocked_all(gemini_resources())
        quota_transition(True, wait, ledger.view(gemini_resources()))
        return {"action": "idle", "why": "quota_cooldown", "retry_in_s": int(wait)}
    quota_transition(False)

    canonical = memory.canonical_sha(store.repo())
    real = [s for s in p["submissions"] if s.get("mode") in ("live", "local")]
    prev = p["submissions"][-1]["agent"] if p["submissions"] else "claude"
    handoff = P.build_handoff(C.build_consensus(real), p["submissions"] if "submissions" in p else [],
                              prev, p.get("canonical_sha") or canonical, p.get("question", ""))
    snippets = memory.search(store.repo(), p.get("question", ""), limit=5)
    tools, web_names, search_state = web_tools_plan()
    prompt = build_prompt(p.get("question", ""), p.get("canonical_sha") or canonical, snippets, handoff,
                          web_names)
    started = time.time()
    model, text, usage, attempts = call_gemini(key, prompt, models, ledger, tools, web_names)
    if not model:
        log({"event": "api_failed", "attempts": attempts, "sec": round(time.time() - started, 1)})
        return {"action": "failed", "attempts": attempts, "error": fail_code(attempts)}
    obj = base.extract_json(text)
    if not obj:
        log({"event": "no_json", "model": model, "chars": len(text),
             "head": text[:180], "sec": round(time.time() - started, 1)})
        # 깨진/잘린 JSON 은 재호출로 대개 바로 낫는다 — 3/4 에서 60초 멈추지 않게 한 번만 더 부른다.
        retry_models = ledger.usable(models) if ledger else models
        tools2, names2, _ = web_tools_plan()
        model2, text2, usage2, attempts2 = (call_gemini(key, prompt, retry_models, ledger, tools2, names2)
                                            if retry_models
                                            else (None, "quota_cooldown", {}, []))
        attempts = attempts + [dict(a, retry=1) for a in attempts2]
        obj = base.extract_json(text2 or "")
        if obj and model2:
            log({"event": "no_json_retry_ok", "model": model2, "sec": round(time.time() - started, 1)})
            model, text, usage = model2, text2, usage2 or usage
        else:
            log({"event": "no_json_final", "model": model2 or model,
                 "sec": round(time.time() - started, 1)})
            return {"action": "failed", "error": "no_json", "model": model2 or model}

    claims = [c for c in (obj.get("claims") or []) if isinstance(c, dict)][:12]
    proposal = {
        "agent": "gemini",
        "mode": "live",
        "canonical_sha": p.get("canonical_sha") or canonical,
        "claims": claims,
        "next_actions": [str(a)[:300] for a in (obj.get("next_actions") or [])][:6],
        "model": model,
    }

    # 호출 중에 다른 경로(크론·타 AI)가 이 턴을 가져갔으면 제출하지 않는다.
    fresh = ps.load()
    if not fresh or P.expected_agent(fresh) != "gemini":
        log({"event": "turn_taken_elsewhere", "model": model})
        return {"action": "skipped", "why": "turn_moved"}

    result = service.submit_pipeline_turn(store, "gemini", proposal)
    if not result.get("ok"):
        log({"event": "submit_rejected", "errors": result.get("errors"),
             "pii_blocked": result.get("pii_blocked"), "model": model})
        return {"action": "failed", "error": "rejected", "detail": result.get("errors")}

    # 저장이 경쟁(크론의 낡은 저장)으로 덮였는지 확인 — 덮였으면 API 재호출 없이 한 번만 다시 기록한다.
    subm_id = (result.get("turn") or {}).get("submission_id")

    def _recorded() -> bool:
        cur = ps.load() or {}
        return subm_id in {s.get("submission_id") for s in (cur.get("submissions") or [])}

    recorded = _recorded()
    if not recorded:
        try:
            again = service.submit_pipeline_turn(store, "gemini", proposal)
            log({"event": "rerecord", "ok": again.get("ok"),
                 "errors": again.get("errors")})
        except ValueError as exc:
            log({"event": "rerecord_rejected", "error": str(exc)[:160]})
        recorded = _recorded()
    claims_out = [{"key": c.get("key"), "status": c.get("status"),
                   "confidence": c.get("confidence")} for c in claims][:6]
    web = next((a.get("web") for a in reversed(attempts)
                if isinstance(a, dict) and a.get("web")), None)
    event = {
        "event": "turn_submitted", "model": model, "progress": result.get("progress"),
        "next": result.get("next"), "claims": len(claims), "claim_keys": claims_out,
        "actions": len(proposal["next_actions"]), "pii_blocked": result.get("pii_blocked"),
        "tokens": usage.get("totalTokenCount"), "sec": round(time.time() - started, 1),
        "attempts": attempts, "recorded": recorded,
        "web_tools": web_names, "web_search": search_state, "web": web,
    }
    log(event)
    return {"action": "submitted", **event}


# ---------------------------------------------------------------- 단독 일(협업 판)

def gemini_solo(store: HubStore, key: str, now: float | None = None) -> dict:
    """쉬는 틈에 Gemini 하나에게 맡긴 일(폰 /m · 다른 AI) 하나 — 판 · 10분 간격 · 쉼은 four_ai_hub.solo 가 본다.

    한도 장부를 그대로 쓴다: 모든 모델이 쉬면 부르지 않고 todo 로 둔다. 실패해도 워커는 계속 돈다.
    """
    try:
        from four_ai_hub import solo as S
        if not S.enabled():
            return {"action": "off"}
        ledger = L.open_ledger(store.root, store.repo())

        def models():
            return (ledger.usable(MODELS) if ledger else list(MODELS)) or []

        def ready():
            return None if models() else "quota_cooldown"

        def ask(prompt: str):
            model, text, _usage, attempts = call_gemini(key, prompt, models(), ledger)
            return (text, "") if model else (None, fail_code(attempts))

        return S.run(store.root, "gemini", ready, ask, now=now)
    except Exception as exc:  # noqa: BLE001 - 워커는 죽지 않는다
        return {"action": "error", "error": type(exc).__name__}


# ---------------------------------------------------------------- 본체

def acquire_lock():
    fh = open(LOCK_PATH, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


def main() -> int:
    ROOT.mkdir(parents=True, exist_ok=True)
    lock = acquire_lock()
    if lock is None:
        print("already running")
        return 0
    key = load_key()
    if not key:
        log({"event": "no_key", "key_file": str(KEY_FILE)})
        print("no key at", KEY_FILE, file=sys.stderr)
        return 2
    store = HubStore(ROOT)
    load_web_state()
    once = str(os.environ.get("GEMINI_WORKER_ONCE", "")).strip() in ("1", "true", "yes")
    reloader = Reloader() if (RELOAD_ON and not once) else None
    state = {"pid": os.getpid(), "root": str(ROOT), "started_at": now_iso(),
             "poll_sec": POLL, "models": MODELS, "last_heartbeat": None,
             "last_turn_at": None, "last_result": None, "web_tools": dict(_WEB),
             "code": reloader.boot if reloader else code_fingerprint()}
    log({"event": "start", "pid": os.getpid(), "root": str(ROOT), "poll": POLL, "models": MODELS,
         "code": state["code"], "web_tools": WEB_TOOLS_ON})
    wait_until = 0.0
    while True:
        try:
            now = time.time()
            if now >= wait_until:
                out = handle_turn(store, key)
                # gemini 턴을 기록했든(3/4) 이미 pickle 차례에서 기다리든, 그 자리에서 4/4 까지 잇는다.
                adv = advance_pickle(store, reason=f"gemini_worker:{out.get('action')}")
                state["last_heartbeat"] = now_iso()
                state["last_result"] = {"action": out.get("action"), "at": now_iso(),
                                        "why": out.get("why"), "model": out.get("model"),
                                        "next": out.get("next"), "error": out.get("error")}
                if adv and adv.get("action") not in ("idle", "busy"):
                    state["last_pickle"] = {"action": adv.get("action"), "via": adv.get("via"),
                                            "progress": adv.get("progress"), "at": now_iso(),
                                            "round": adv.get("round"), "reward": adv.get("reward"),
                                            "sec": adv.get("sec"), "error": adv.get("error")}
                if out.get("action") == "submitted":
                    state["last_turn_at"] = now_iso()
                if out.get("action") == "idle" and not (adv and adv.get("action") not in ("idle", "busy")):
                    solo = gemini_solo(store, key)
                    if solo.get("action") in ("done", "blocked", "deferred", "error"):
                        state["last_solo"] = {**solo, "at": now_iso()}
                        log({"event": "solo", **solo})
                if adv and adv.get("action") == "completed":
                    state["last_4of4_at"] = now_iso()
                ledger = L.open_ledger(store.root, store.repo())
                if ledger is not None:
                    state["quota"] = ledger.view(gemini_resources())
                state["web_tools"] = dict(_WEB)
                save_state(state)
                if out.get("action") == "failed":
                    wait_until = time.time() + max(60, POLL * 3)  # 실패는 천천히 다시
                else:
                    wait_until = time.time() + POLL
            if once:
                return 0
            maybe_reload(reloader, state)
            time.sleep(min(3, POLL))
        except KeyboardInterrupt:
            log({"event": "stop", "pid": os.getpid()})
            return 0
        except Exception as exc:  # noqa: BLE001 - 워커는 죽지 않는다
            log({"event": "loop_error", "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
            time.sleep(max(15, POLL))


if __name__ == "__main__":
    sys.exit(main())

EXIT: 0
