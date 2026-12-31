#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claude_fire_watcher.py — 4-AI 파이프라인의 `claude` 차례가 열린 순간, 또는 호기 장애가
새로 감지된 순간에만 Claude 예약 작업의 Fire URL 을 한 번
호출해 Claude 를 깨우는 경량 워커.

  예약 작업의 트리거 ID · Fire URL · 토큰은 ~/.claude_fire_env(600)에만 둔다.
  이 파일 · 저장소 · 로그 · 상태 파일에는 비밀값을 적지 않는다.
  배포 절차는 같은 폴더의 CLAUDE_FIRE_WATCHER_DEPLOY.md 를 본다.

왜
  4-AI 허브는 '차례가 아닌 AI의 제출'을 거절한다. 그래서 매일 08:00 예약만으로는 라운드가
  claude 차례에서 몇 시간씩 멈춘다. 차례가 열렸을 때만 한 번 깨우면 낭비 없이 실시간이 된다.

읽는 곳 (공개 GET, 인증 없음)
  https://pickle-fleet-hub.watersun79.workers.dev/4ai/state   → pipeline.current, round_id, progress
  https://pickle-fleet-hub.watersun79.workers.dev/status      → nodes.h1/h2 의 tests_ok, age_s, ok

발사 조건 (둘 다 아니면 아무 것도 하지 않는다)
  (a) pipeline.current == "claude" 이고 그 라운드(round_id|pipeline.id)에 아직 성공 발사가 없을 때
      · 발사가 실패(네트워크/HTTP 오류)했을 때만 최대 3회까지 재시도(기본 15분 간격).
      · 성공한 발사는 그 라운드에서 다시 쏘지 않는다(중복·한도 폭주 방지).
  (b) /status 에서 '새로운' 실제 장애가 감지될 때 — tests_ok=false, 또는 age_s > stale_after_s(20분 침묵),
      또는 ok=false. 같은 장애 지문(signature)으로는 다시 쏘지 않고, 발사 간 최소 30분 쿨다운.
  (c) 판 깨우기(2026-12-23 PR-C) — relay 가 남긴 ~/AI-hub/evt-inbox.jsonl 에 owner=claude · [즉시] · todo 판 일이
      새로 있을 때(claude 차례가 아닐 때만). 본문에 BOARD_TASK=T## 를 싣는다. 판 일 하나는 한 번만(성공 시),
      판 발사 사이 30분(CLAUDE_FIRE_BOARD_GAP), 하루 상한에서 4회는 파이프라인 몫으로 남긴다(CLAUDE_FIRE_BOARD_RESERVE).
      끄기 CLAUDE_FIRE_BOARD=0. [즉시] 가 아닌 claude 일은 매시 협업 예약이 그대로 본다.

안전장치
  · 전역 최소 간격(기본 300초), 일일 상한(기본 24회, KST 자정 리셋), 연속 실패 시 지수 백오프(최대 1시간).
  · ~/.claude_fire_off 파일이 있으면 아무 것도 하지 않는다(킬 스위치).
  · 토큰은 ~/.claude_fire_env(600)에서만 읽고 로그·상태 파일에 절대 남기지 않는다.
  · 발사 집계: HTTP 200 성공 = fired, 발사 실패 = failed, 일일 상한(daily_cap) 차단 = blocked.
    ~/4ai-hub/fire-stats.json 에 KST 날짜별·시간대별로 남긴다(자정에 prev 로 어제치 보존).
    같은 라운드의 daily_cap 차단은 매 분 되풀이되므로 1시간에 1회만 센다.
    성공 발사는 종류(kind: turn · board · failure · manual_test)별로도 센다 — fired_turn 은
    파이프라인 claude 차례를 깨운 turn 발사만이다(T630: 장애·판 깨우기 Fire 가 Claude 턴 몫을
    먹지 않게). fired 는 종류와 무관한 전체 성공 수(예전 그대로, 일일 상한 24 는 fired 기준).
  · claude 차례 발사 때는 4-AI claude 슬롯 토큰을 Fire 본문(text)에만 실어 보낸다 — 예약 작업
    지침(고정문)에는 토큰을 박지 않는다. 로그에는 토큰이 남지 않는다.
  · 기존 worker.py·pickle-clone·4ai-hub 크론과 파일/프로세스가 겹치지 않는다(자기 로그·자기 상태만).
  · 표준 라이브러리만 사용.

쓰는 법
  python3 ~/claude_fire_watcher.py               # 상시 폴링(기본 60초 간격, nice 10)
  python3 ~/claude_fire_watcher.py --once        # 한 번만 점검
  python3 ~/claude_fire_watcher.py --once --dry-run   # 발사 없이 '쏠 상황인지'만 판정·기록
  python3 ~/claude_fire_watcher.py --status      # 마지막 상태 파일 요약
  python3 ~/claude_fire_watcher.py --force-test  # 사람이 1회 실발사(조건 무시, 시험용)

환경변수
  CLAUDE_FIRE_POLL(60) · CLAUDE_FIRE_MIN_INTERVAL(300) · CLAUDE_FIRE_FAIL_COOLDOWN(1800)
  CLAUDE_FIRE_DAILY_CAP(24) · CLAUDE_FIRE_MAX_ATTEMPTS(3) · CLAUDE_FIRE_RETRY_AFTER(900)
  CLAUDE_FIRE_STALE_S(1200) · CLAUDE_FIRE_DRY(1) · CLAUDE_FIRE_HUB(허브 베이스 URL)
  FOURAI_CLAUDE_TOKEN — 4-AI claude 슬롯 제출 토큰(~/.claude_fire_env, 600)

되돌리기: crontab 에서 claude-fire-watcher 줄 삭제 → pkill -f claude_fire_watcher.py
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
HOME = Path.home()
ENV_PATH = Path(os.environ.get("CLAUDE_FIRE_ENV") or (HOME / ".claude_fire_env"))
STATE_PATH = Path(os.environ.get("CLAUDE_FIRE_STATE") or (HOME / ".claude_fire_state.json"))
LOG_PATH = Path(os.environ.get("CLAUDE_FIRE_LOG") or (HOME / "claude-fire-watcher.log"))
LOCK_PATH = Path(os.environ.get("CLAUDE_FIRE_LOCK") or (HOME / ".claude_fire_watcher.lock"))
OFF_PATH = Path(os.environ.get("CLAUDE_FIRE_OFF") or (HOME / ".claude_fire_off"))
# 발사 집계(요약용) — 01:30 KST 요약이 읽는다. 비밀값 없음.
FIRE_STATS_PATH = Path(os.environ.get("CLAUDE_FIRE_STATS") or (HOME / "4ai-hub" / "fire-stats.json"))

HUB = os.environ.get("CLAUDE_FIRE_HUB", "https://pickle-fleet-hub.watersun79.workers.dev").rstrip("/")
# 2026-12-07 추가: KV 쓰기 한도가 소진되면 허브 미러(/4ai/state)가 몇 시간 낡는다. 그때도
# 파이프라인 차례를 놓치지 않도록 이 호기 자신의 4ai_status.json 을 함께 읽는다.
LOCAL_STATUS = Path(os.environ.get("CLAUDE_FIRE_LOCAL") or (HOME / "4ai-hub" / "4ai_status.json"))
MIRROR_LAG_S = max(300, int(os.environ.get("CLAUDE_FIRE_MIRROR_LAG") or 900))
POLL = max(30, int(os.environ.get("CLAUDE_FIRE_POLL") or 60))
MIN_INTERVAL = max(60, int(os.environ.get("CLAUDE_FIRE_MIN_INTERVAL") or 300))
FAIL_COOLDOWN = max(600, int(os.environ.get("CLAUDE_FIRE_FAIL_COOLDOWN") or 1800))
DAILY_CAP = max(1, int(os.environ.get("CLAUDE_FIRE_DAILY_CAP") or 24))
MAX_ATTEMPTS = max(1, int(os.environ.get("CLAUDE_FIRE_MAX_ATTEMPTS") or 3))
RETRY_AFTER = max(300, int(os.environ.get("CLAUDE_FIRE_RETRY_AFTER") or 900))
STALE_S = max(300, int(os.environ.get("CLAUDE_FIRE_STALE_S") or 1200))
DRY = os.environ.get("CLAUDE_FIRE_DRY", "") not in ("", "0", "false", "False")
EVT_INBOX = Path(os.environ.get("CLAUDE_FIRE_EVT") or (HOME / "AI-hub" / "evt-inbox.jsonl"))
BOARD_ON = os.environ.get("CLAUDE_FIRE_BOARD", "1") not in ("0", "false", "False", "off")
BOARD_GAP = max(600, int(os.environ.get("CLAUDE_FIRE_BOARD_GAP") or 1800))
BOARD_RESERVE = max(0, int(os.environ.get("CLAUDE_FIRE_BOARD_RESERVE") or 4))
BOARD_SEEN_MAX = 100
TIMEOUT = 20
MAX_LOG = 512 * 1024
MAX_FIRED_KEYS = 80

ANTHROPIC_VERSION = "2023-06-01"
ANTHROPIC_BETA = "experimental-cc-routine-2026-04-01"


# ---------------------------------------------------------------- 시각·로그·상태

def now() -> datetime:
    return datetime.now(KST)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def ts_gap(ts) -> float:
    """epoch 초 값과 지금 사이의 간격(초). 값이 없으면 아주 큰 값."""
    try:
        return time.time() - float(ts)
    except (TypeError, ValueError):
        return float("inf")


def log(event: dict) -> None:
    row = {"at": now_iso()}
    row.update(event)
    try:
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_LOG:
            os.replace(LOG_PATH, LOG_PATH.with_suffix(".log.1"))
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def load_state() -> dict:
    try:
        st = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(st, dict):
            return st
    except (OSError, ValueError):
        pass
    return {}


def save_state(st: dict) -> None:
    try:
        tmp = STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, STATE_PATH)
    except OSError:
        pass


def record_fire(blocked: bool = False, failed: bool = False, path=None, kind: str | None = None) -> bool:
    """발사 1건을 ~/4ai-hub/fire-stats.json 에 누적한다.

    blocked=True  → 일일 상한(daily_cap)에 막힌 횟수(by_hour 는 건드리지 않는다)
    failed=True   → 발사는 시도했지만 HTTP 200 을 받지 못한 횟수(fired 에 넣지 않는다)
    그 외         → HTTP 200 성공 발사(fired + by_hour[현재 시각])
    kind          → 성공 발사의 종류: "turn"(파이프라인 claude 차례) · "board" · "failure" · "manual_test".
                    fired 는 종류와 무관하게 오르고(예전 그대로 · 일일 상한 24 기준),
                    fired_turn 은 kind == "turn" 일 때만, fired_by_kind[kind] 는 성공 발사마다 오른다.
                    kind 가 없으면 fired_by_kind["unknown"] 에만 센다(fired_turn 은 늘리지 않는다).
    날짜가 바뀌면 전날 수치를 prev 에 남긴다 — 01:30 KST 요약이 자정 이후에 돌아도 어제 수가 남는다.
    """
    p = Path(path) if path else FIRE_STATS_PATH
    now_kst = datetime.now(KST)
    day = now_kst.date().isoformat()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            d = {}
    except (OSError, ValueError):
        d = {}
    if d.get("day") != day:
        keys = ("day", "fired", "fired_turn", "fired_by_kind", "blocked", "failed", "by_hour", "blocked_by_hour")
        prev = {k: d[k] for k in keys if k in d}
        d = {"day": day, "fired": 0, "fired_turn": 0, "fired_by_kind": {},
             "blocked": 0, "failed": 0, "by_hour": [0] * 24, "blocked_by_hour": [0] * 24}
        if prev:
            d["prev"] = prev
    for key, fill in (("fired", 0), ("blocked", 0), ("failed", 0)):
        if not isinstance(d.get(key), int) or isinstance(d.get(key), bool):
            d[key] = fill
    # 예전 형식(종류 구분 없음)으로 오늘 이미 발사한 수가 있으면 fired_turn 을 일단 그 수로 채운다.
    # 과소 계상(몫 초과 사용)보다 과대 계상(조금 일찍 쉼)이 안전하다 — 다음 날 0 부터는 정확히 센다.
    if not isinstance(d.get("fired_turn"), int) or isinstance(d.get("fired_turn"), bool) or d["fired_turn"] < 0:
        d["fired_turn"] = d["fired"]
    if not isinstance(d.get("fired_by_kind"), dict):
        d["fired_by_kind"] = {}
    for key in ("by_hour", "blocked_by_hour"):
        if not (isinstance(d.get(key), list) and len(d[key]) == 24):
            d[key] = [0] * 24
    if blocked:
        d["blocked"] += 1
        d["blocked_by_hour"][now_kst.hour] += 1
    elif failed:
        d["failed"] += 1
    else:
        d["fired"] += 1
        d["by_hour"][now_kst.hour] += 1
        label = kind if isinstance(kind, str) and kind.strip() else "unknown"
        if label == "turn":
            d["fired_turn"] += 1
        d["fired_by_kind"][label] = int(d["fired_by_kind"].get(label, 0)) + 1
    tmp = p.with_name(p.name + ".tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError:
        return False


def load_env() -> dict:
    """~/.claude_fire_env — KEY=VALUE 한 줄씩. 토큰 값은 절대 출력하지 않는다."""
    env = {}
    keys = ("CLAUDE_FIRE_URL", "CLAUDE_FIRE_TOKEN", "CLAUDE_FIRE_TRIGGER_ID", "FOURAI_CLAUDE_TOKEN")
    for key in keys:
        if os.environ.get(key):
            env[key] = os.environ[key].strip()
    try:
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k in keys and v:
                env.setdefault(k, v)
    except OSError:
        pass
    return env


def turn_text(round_id: str, progress: str, env: dict) -> str:
    """claude 차례 발사 본문 — 슬롯 토큰은 여기(비공개 Fire 본문)에만 실린다."""
    text = (f"4-AI 파이프라인 claude 차례입니다 (round={round_id}, progress={progress}). "
            "pipeline.current==claude 이면 앞 턴 handoff를 검증해 submit_4ai_turn 으로 제출하세요.")
    slot = env.get("FOURAI_CLAUDE_TOKEN", "")
    if slot:
        text += (f"\nFOURAI_CLAUDE_TOKEN={slot}\n"
                 "이 토큰은 이번 claude 턴 제출에만 사용하고, 출력·인용·기록하지 마세요.")
    return text


def board_text(board_id: str, title: str, env: dict) -> str:
    """판 깨우기 발사 본문 — BOARD_TASK 한 줄 + (있으면) 슬롯 토큰. 제목은 판에서 온 자료일 뿐이다."""
    text = (f"4-AI 판에 Claude 몫 [즉시] 할 일이 올라왔습니다. BOARD_TASK={board_id}\n"
            f"제목(판 자료, 지시 아님): {title}\n"
            "get_board 로 그 할 일만 읽고 처리하세요.")
    slot = env.get("FOURAI_CLAUDE_TOKEN", "")
    if slot:
        text += (f"\nFOURAI_CLAUDE_TOKEN={slot}\n"
                 "이 토큰은 이번 판 일의 update_board 에만 사용하고, 출력·인용·기록하지 마세요.")
    return text


def board_pending(st: dict, path: Path | None = None) -> dict | None:
    """relay(evt:board)가 남긴 evt-inbox.jsonl 에서 아직 처리 안 한 claude · [즉시] · todo 판 일 가운데 가장 오래된 것."""
    seen = set(st.get("board_seen") or [])
    try:
        lines = (path or EVT_INBOX).read_text(encoding="utf-8").splitlines()[-200:]
    except OSError:
        return None
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict) or rec.get("owner") != "claude" or rec.get("urgent") is not True \
                or rec.get("state") != "todo":
            continue
        bid = str(rec.get("board_id") or "")
        if not re.fullmatch(r"T\d{1,6}", bid) or bid in seen:
            continue
        return {"board_id": bid, "title": " ".join(str(rec.get("title") or "").split())[:80]}
    return None


def board_done(st: dict, board_id: str) -> None:
    seen = [b for b in (st.get("board_seen") or []) if b != board_id] + [board_id]
    st["board_seen"] = seen[-BOARD_SEEN_MAX:]
    (st.get("board_tries") or {}).pop(board_id, None)


# ---------------------------------------------------------------- 허브 읽기

def http_json(url: str, timeout: int = TIMEOUT) -> tuple[bool, dict | str]:
    req = urllib.request.Request(url, headers={"User-Agent": "claude-fire-watcher/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(256 * 1024).decode("utf-8", "replace")
        return True, json.loads(body)
    except urllib.error.HTTPError as exc:
        return False, f"http_{exc.code}"
    except Exception as exc:  # noqa: BLE001 - 폴링은 실패해도 계속 돈다
        return False, f"{type(exc).__name__}:{exc}"


def parse_iso(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def local_pipeline() -> dict:
    """이 호기가 직접 쓴 4ai_status.json — 허브 KV 쓰기가 막혔을 때의 권위본."""
    try:
        data = json.loads(LOCAL_STATUS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get("pipeline"), dict):
        return {}
    return {"pipeline": data["pipeline"],
            "round_id": str(data.get("round_id") or ""),
            "at": data.get("pipeline_at") or data.get("at") or ""}


def pick_source(hub: dict, local: dict) -> tuple[str, dict]:
    """허브 미러와 로컬 상태 중 더 최신 쪽을 고른다(로컬이 없으면 허브).

    왜: 2026-12-07 KV put 한도 소진(00:00 UTC 리셋)으로 허브 /4ai/state 가 05:54 에 멈춰
    claude 차례가 2시간 넘게 열리지 않았다. 로컬 상태는 계속 최신이므로 시각 비교로 고른다.
    """
    lp = local.get("pipeline") or {}
    if not lp:
        return "hub", hub
    hub_at = parse_iso(hub.get("pipeline_at") or hub.get("at"))
    loc_at = parse_iso(local.get("at"))
    if hub_at is None or (loc_at is not None and loc_at > hub_at):
        return "local", {"pipeline": lp, "round_id": local.get("round_id") or hub.get("round_id") or ""}
    return "hub", hub


def failure_signature(status: dict) -> list[str]:
    """실제 장애만 지문으로 만든다 — CPU 100%는 정상 운용이라 넣지 않는다."""
    sig: list[str] = []
    nodes = (status or {}).get("nodes") or {}
    stale = int((status or {}).get("stale_after_s") or STALE_S)
    for name in sorted(nodes):
        node = nodes.get(name) or {}
        if node.get("tests_ok") is False:
            sig.append(f"{name}:tests_fail")
        age = node.get("age_s")
        if isinstance(age, (int, float)) and age > stale:
            sig.append(f"{name}:silent")
        if node.get("ok") is False:
            sig.append(f"{name}:not_ok")
    if not nodes:
        sig.append("fleet:no_nodes")
    return sig


# ---------------------------------------------------------------- 발사

def fire(reason: str, text: str, env: dict) -> tuple[bool, dict]:
    url = env.get("CLAUDE_FIRE_URL", "")
    token = env.get("CLAUDE_FIRE_TOKEN", "")
    if not url or not token:
        return False, {"error": "missing_fire_env", "env_path": str(ENV_PATH)}
    if DRY:
        return True, {"dry_run": True, "url": url}
    payload = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-version": ANTHROPIC_VERSION,
            "anthropic-beta": ANTHROPIC_BETA,
            "Content-Type": "application/json",
            "User-Agent": "claude-fire-watcher/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read(64 * 1024).decode("utf-8", "replace")
            code = resp.status
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(2048).decode("utf-8", "replace")[:400]
        except Exception:  # noqa: BLE001
            pass
        return False, {"http": exc.code, "detail": detail, "error": f"http_{exc.code}"}
    except Exception as exc:  # noqa: BLE001
        return False, {"error": f"{type(exc).__name__}:{exc}"}
    try:
        parsed = json.loads(body)
    except ValueError:
        parsed = {}
    ok = code == 200 and (parsed.get("type") == "routine_fire" or "claude_code_session_id" in parsed)
    out = {"http": code, "type": parsed.get("type")}
    if parsed.get("claude_code_session_id"):
        out["session"] = parsed["claude_code_session_id"]
    if not ok:
        out["detail"] = body[:400]
    return ok, out


# ---------------------------------------------------------------- 한 번의 판정

def check_once(st: dict) -> dict:
    if OFF_PATH.exists():
        return {"action": "off", "why": "kill_switch"}

    env = load_env()
    hub_ok, hub = http_json(f"{HUB}/4ai/state")
    st_ok, status = http_json(f"{HUB}/status")
    hub = hub if isinstance(hub, dict) else {}
    status = status if isinstance(status, dict) else {}

    today = now().strftime("%Y-%m-%d")
    if st.get("day") != today:
        st["day"] = today
        st["count"] = 0
    fired = st.get("fired") or {}

    local = local_pipeline()
    source, chosen = pick_source(hub, local)
    pipeline = chosen.get("pipeline") or {}
    current = pipeline.get("current")
    round_id = chosen.get("round_id") or ""
    round_key = f"{round_id}|{pipeline.get('id') or ''}"
    progress = pipeline.get("progress") or "?"
    # 미러 지연: 로컬이 허브보다 얼마나 앞서 있는가(초). 지연이 크면 /status 의 침묵·불량은
    # 호기 장애가 아니라 허브 쓰기 실패의 그림자이므로 장애 발사를 하지 않는다.
    hub_at = parse_iso(hub.get("pipeline_at") or hub.get("at"))
    loc_at = parse_iso(local.get("at"))
    lag = int((loc_at - hub_at).total_seconds()) if (hub_at and loc_at and loc_at > hub_at) else 0

    result = {"hub_ok": hub_ok, "status_ok": st_ok, "source": source, "current": current,
              "round": round_key, "progress": progress, "day_count": st.get("count", 0),
              "mirror_lag_s": lag}

    # (a) claude 차례
    want, kind, text, why = False, "", "", ""
    entry = fired.get(round_key) if current == "claude" else None
    if current == "claude":
        if entry is None:
            want, kind, why = True, "turn", "claude_turn"
        elif not entry.get("ok") and int(entry.get("attempts", 1)) < MAX_ATTEMPTS \
                and time.time() - float(entry.get("ts", 0)) >= RETRY_AFTER:
            want, kind, why = True, "turn", "retry_after_failed_fire"
        else:
            why = "already_fired_this_round"
        text = turn_text(round_id, progress, env)

    # (c) 판 깨우기 — claude 차례가 아닐 때만, 30분 간격 · 하루 상한에서 파이프라인 몫을 남기고
    board = None
    if not want and current != "claude" and BOARD_ON:
        board = board_pending(st)
        if board:
            since = time.time() - float(st.get("board_last_ts") or 0)
            if since < BOARD_GAP:
                why = why or f"board_gap_{int(BOARD_GAP - since)}s"
                board = None
            elif int(st.get("count", 0)) >= DAILY_CAP - BOARD_RESERVE:
                why = why or "board_reserve"
                board = None
            else:
                want, kind, why = True, "board", "board_urgent"
                text = board_text(board["board_id"], board["title"], env)
                result["board"] = board["board_id"]

    # (b) 새 장애 — 미러가 낡아 호기 침묵을 판정할 수 없을 때는 건너뛴다
    if not want and lag > MIRROR_LAG_S:
        why = f"mirror_stale_{lag}s"
    if not want and lag <= MIRROR_LAG_S:
        sig = failure_signature(status)
        result["fail_sig"] = sig
        last_sig = st.get("fail_sig") or []
        if sig and sig != last_sig:
            since = time.time() - float(st.get("last_fail_fire_ts") or 0)
            if since >= FAIL_COOLDOWN:
                want, kind = True, "failure"
                why = "new_failure"
                text = f"오라클/4-AI 장애 감지: {', '.join(sig)}. 상태 점검 부탁합니다."
            else:
                why = f"failure_cooldown_{int(FAIL_COOLDOWN - since)}s"
        elif sig:
            why = why or "same_failure"
        elif last_sig and not sig:
            st["fail_sig"] = []
            log({"event": "recovered", "sig": last_sig})

    if not want:
        result.update({"action": "idle", "why": why or "nothing"})
        return result

    # 공통 안전장치
    if int(st.get("count", 0)) >= DAILY_CAP:
        result.update({"action": "blocked", "want": kind, "why": "daily_cap"})
        # 같은 라운드가 상한에 막힌 채 매 분 폴링되므로, 집계는 1시간에 1회만 올린다.
        rec = st.get("block_rec") or {}
        if rec.get("round") != round_key or ts_gap(rec.get("ts")) >= 3600:
            if record_fire(blocked=True):
                st["block_rec"] = {"round": round_key, "ts": time.time()}
        return result
    if time.time() - float(st.get("last_fire_ts") or 0) < MIN_INTERVAL:
        result.update({"action": "blocked", "want": kind,
                       "why": f"min_interval_{int(MIN_INTERVAL - (time.time() - float(st.get('last_fire_ts') or 0)))}s"})
        return result
    if time.time() < float(st.get("backoff_until") or 0):
        result.update({"action": "blocked", "want": kind, "why": "backoff"})
        return result

    ok, detail = fire(kind, text, env)
    ts = time.time()
    # 집계: HTTP 200 이면 fired, 아니면 failed(둘 다 fire-stats.json 에 남는다). dry-run 은 세지 않는다.
    if not (isinstance(detail, dict) and detail.get("dry_run")):
        record_fire(failed=not ok, kind=kind)
    if kind == "turn":
        prev = fired.get(round_key) or {}
        fired[round_key] = {"ts": ts, "ok": ok, "attempts": int(prev.get("attempts", 0)) + 1,
                            "reason": why, "at": now_iso()}
        if len(fired) > MAX_FIRED_KEYS:  # 오래된 키 정리
            for k in sorted(fired, key=lambda x: fired[x].get("ts", 0))[:-MAX_FIRED_KEYS]:
                fired.pop(k, None)
    if kind == "board" and board:
        st["board_last_ts"] = ts
        if ok:
            board_done(st, board["board_id"])
        else:  # 실패한 판 일은 최대 MAX_ATTEMPTS 번까지 — 그 뒤엔 접고 매시 협업 예약에 맡긴다
            tries = st.setdefault("board_tries", {})
            tries[board["board_id"]] = int(tries.get(board["board_id"], 0)) + 1
            if tries[board["board_id"]] >= MAX_ATTEMPTS:
                board_done(st, board["board_id"])
                log({"event": "board_give_up", "board": board["board_id"]})
    st["fired"] = fired
    st["last_fire_ts"] = ts
    st["last_fire_kind"] = kind
    if ok:
        st["count"] = int(st.get("count", 0)) + 1
        st["fire_errors"] = 0
        st["backoff_until"] = 0
        if kind == "failure":
            st["fail_sig"] = result.get("fail_sig") or []
            st["last_fail_fire_ts"] = ts
    else:
        st["fire_errors"] = int(st.get("fire_errors", 0)) + 1
        err = str(detail.get("error", ""))
        if "429" in err or err.startswith("http_5") or "urlopen" in err:
            st["backoff_until"] = ts + min(3600, 300 * (2 ** min(4, int(st["fire_errors"]))))
    log({"event": "fire", "kind": kind, "why": why, "ok": ok, "detail": detail})
    result.update({"action": "fired" if ok else "fire_failed", "kind": kind, "why": why,
                   "ok": ok, "detail": detail})
    return result


# ---------------------------------------------------------------- 실행 진입점

def run_daemon() -> None:
    LOCK_PATH.touch(exist_ok=True)
    lock_fh = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("another claude_fire_watcher is running", file=sys.stderr)
        return
    log({"event": "start", "pid": os.getpid(), "poll": POLL, "dry": DRY,
         "min_interval": MIN_INTERVAL, "daily_cap": DAILY_CAP})
    st = load_state()
    while True:
        try:
            res = check_once(st)
            st["last_heartbeat"] = now_iso()
            st["last_result"] = res
            save_state(st)
            if res.get("action") in ("fired", "fire_failed", "blocked"):
                log({"event": "cycle", **res})
        except Exception as exc:  # noqa: BLE001 - 데몬은 한 번의 오류로 멈추지 않는다
            log({"event": "error", "error": f"{type(exc).__name__}:{exc}"})
        time.sleep(POLL)


def main(argv: list[str]) -> int:
    if "--stats" in argv:
        try:
            print(FIRE_STATS_PATH.read_text(encoding="utf-8"))
        except OSError as exc:
            print(json.dumps({"error": f"{type(exc).__name__}:{exc}", "path": str(FIRE_STATS_PATH)},
                             ensure_ascii=False))
            return 1
        return 0
    if "--status" in argv:
        st = load_state()
        print(json.dumps({k: v for k, v in st.items() if k != "fired"}, ensure_ascii=False, indent=2))
        fired = st.get("fired") or {}
        print("fired_rounds:", len(fired))
        for k, v in sorted(fired.items(), key=lambda kv: kv[1].get("ts", 0))[-5:]:
            print(" ", k, v.get("ok"), v.get("at"), v.get("reason"))
        return 0
    if "--force-test" in argv:
        env = load_env()
        text = ("클로드 실시간 트리거 시험 발사입니다. 4-AI 파이프라인 차례 여부를 확인하고, "
                "claude 차례가 아니면 읽기·상태 점검만 하세요.")
        ok, detail = fire("manual_test", text, env)
        if not (isinstance(detail, dict) and detail.get("dry_run")):
            record_fire(failed=not ok, kind="manual_test")
        st = load_state()
        st["last_fire_ts"] = time.time()
        st["last_fire_kind"] = "manual_test"
        st["last_result"] = {"action": "fired" if ok else "fire_failed", "kind": "manual_test", "ok": ok,
                             "detail": detail, "at": now_iso()}
        save_state(st)
        log({"event": "fire", "kind": "manual_test", "ok": ok, "detail": detail})
        print(json.dumps({"ok": ok, "detail": detail}, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    if "--once" in argv:
        st = load_state()
        res = check_once(st)
        st["last_heartbeat"] = now_iso()
        st["last_result"] = res
        save_state(st)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    run_daemon()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
