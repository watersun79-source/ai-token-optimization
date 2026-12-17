# -*- coding: utf-8 -*-
"""정각 원탁 — 매시 00분, 허브가 4-AI 의 지난 1시간을 묶고 · 확인하고 · 나누고 · 알린다. LLM 호출 0.

2026-12-12 사용자: «모든 ai는 매시 정각 예약 만들어서 … 자동 병렬처리, 자동 최적화, 자동검증, 자동 적용,
자동 협업, 자동 공용 기억 공유 등등 자동으로 하게 만들어». AI 를 부르는 일은 10분 회차가 이미 한다. 정각 원탁은
그 둘레의 일을 사람 · AI 손 없이, 무료 한도를 쓰지 않고 한다.

  ① 병렬 — 서로 독립인 읽기(Worker 상태 · 판, 한도 장부, 이 호기 기록)를 스레드로 한꺼번에. 읽기마다 ms · 성패를 남긴다.
  ② 검증 — 지난 1시간에 끝난 파이프라인의 차례별 결과(냄 · 쉼 · 놓침), Worker 에 걸린 회차가 이 호기 마지막 회차와
     같은지(재조회), 같은 질문이 연달아 REPEAT_MAX 번 넘게 돌았는지.
  ③ 최적화 — 한도 장부로 AI 마다 다음 1시간 몫(남은 양 ÷ 초기화까지 시간)을 계산하고, 70% 넘었거나 쉬는 쪽은 '아낌'.
  ④ 협업 — 판에서 1시간 넘게 아무도 안 잡은 owner=any 할 일 하나를 몫이 가장 넉넉한 허브 AI(ChatGPT · Gemini)에게
     넘긴다(그 AI 의 단독 일 처리기 solo · gemini_worker 가 푼다). 판에 ChatGPT · Gemini · 허브 '지금' 한 줄씩.
  ⑤ 공용 기억 — 하루 안에 승격된 합의(memory.jsonl: 2명 이상 지지 · 충돌 없음) 가운데 아직 안 나눈 것 최대
     MEM_PER_RUN 건을 공용 기억 메모(remember)로. 모든 AI 가 get_shared_memory 로 바로 보고, 피클이 HOT · WARM 으로 옮긴다.
  ⑥ 적용 — 설치본이 저장소 사본과 다르면(in_sync=false) 자동 업데이트(시험 통과 시에만 교체)를 바로 한 번.

기록: hourly.json(마지막 한 번) · hourly.jsonl(최근 HISTORY_MAX). 공개 상태(state)에는 싣지 않는다 — 상태가 바뀌면
Worker 가 KV 를 한 번 더 쓴다(무료 1,000/일, 이미 70% 넘음). 판 쓰기는 Durable Object 저장소라 KV 를 쓰지 않는다.
끄기: FOURAI_HOURLY=0. 판 · 기억 쓰기는 FOURAI_BOARD=0 이면 하지 않는다(시험 helpers 가 끈다).
2호기(--standby)는 1호기가 STANDBY_AFTER_S 넘게 조용할 때만 돈다.
"""
from __future__ import annotations

import json
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .digest import kind as _turn_kind
from .store import _append_jsonl, _atomic_write, _read_jsonl

KST = timezone(timedelta(hours=9))
LAST_FILE = "hourly.json"
LOG_FILE = "hourly.jsonl"
HISTORY_MAX = 720            # 30일
WINDOW_S = 3600
GATHER_TIMEOUT_S = 40
ROUTE_WAIT_S = 3600          # owner=any 할 일을 넘기기 전에 기다리는 시간(그사이 Claude · 피클이 잡을 수 있게)
MEM_PER_RUN = 2
MEM_LOOKBACK_S = 24 * 3600
SHARED_KEEP = 500
REPEAT_MAX = 2
HOT_PCT = 70
STANDBY_AFTER_S = 900
HUB_AIS = ("chatgpt", "gemini")
NAME = {"chatgpt": "ChatGPT", "gemini": "Gemini", "claude": "Claude", "pickle": "피클"}
# AI → 그 AI 의 무료 한도 자원(여럿이면 1시간 몫이 가장 넉넉한 것을 본다)
AGENT_RES = {"chatgpt": ("workers_ai_gpt_oss",), "gemini": ("gemini_flash_lite", "gemini_flash"),
             "claude": ("claude_routine_runs",)}
# 놓친 차례로 세는 것(쉼 · 고르게 쓰기 · 한도는 일부러 건너뛴 것이라 빼다)
MISS_KINDS = ("overdue", "bridge_error", "no_fire", "other")
_OFF = ("0", "false", "off", "no")


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_HOURLY", "1")).strip().lower() not in _OFF


def writes_enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_BOARD", "1")).strip().lower() not in _OFF


def _parse(iso) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=KST)


def _age_s(iso, now: float) -> float | None:
    t = _parse(iso)
    return None if t is None else now - t.timestamp()


def _clip(text, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


# ── ① 병렬 수집 ────────────────────────────────────────────────────────────────────────────────
def gather(jobs: dict, timeout: float = GATHER_TIMEOUT_S) -> tuple[dict, dict]:
    """서로 독립인 읽기를 한꺼번에 → (결과, {이름: {ok, ms, error?}}). 하나가 실패하거나 늦어도 나머지는 쓴다."""
    results, meta = {}, {}
    if not jobs:
        return results, meta
    pool = ThreadPoolExecutor(max_workers=len(jobs), thread_name_prefix="hourly")
    started = time.monotonic()

    def timed(fn):
        t0 = time.monotonic()
        try:
            return True, fn(), int((time.monotonic() - t0) * 1000), ""
        except Exception as exc:  # noqa: BLE001 - 읽기 하나의 실패가 원탁을 막지 않는다
            return False, None, int((time.monotonic() - t0) * 1000), type(exc).__name__

    futs = {name: pool.submit(timed, fn) for name, fn in jobs.items()}
    for name, fut in futs.items():
        left = max(0.1, timeout - (time.monotonic() - started))
        try:
            ok, val, ms, err = fut.result(timeout=left)
        except FutureTimeout:
            ok, val, ms, err = False, None, int(timeout * 1000), "timeout"
        results[name] = val if ok else None
        meta[name] = {"ok": ok, "ms": ms, **({"error": err} if err else {})}
    pool.shutdown(wait=False, cancel_futures=True)
    return results, meta


# ── ② 자동 검증 ────────────────────────────────────────────────────────────────────────────────
def verify(pipelines: list, rounds: list, local_round, remote_round, now: float) -> dict:
    """지난 1시간 — 끝난 파이프라인 · 차례별 결과 · 놓친 겹 · 게시 재조회 · 같은 질문 반복."""
    recent = [p for p in pipelines or [] if isinstance(p, dict)
              and (lambda a: a is not None and 0 <= a <= WINDOW_S)(_age_s(p.get("completed_at"), now))]
    turns: dict[str, Counter] = {}
    missed = Counter()
    for p in recent:
        for t in p.get("turns") or []:
            if not isinstance(t, dict) or not t.get("agent"):
                continue
            k = _turn_kind(t)
            turns.setdefault(t["agent"], Counter())[k] += 1
            if k in MISS_KINDS:
                missed[f"{t['agent']}:{k}"] += 1
    if local_round and remote_round:
        published = "same" if local_round == remote_round else "differs"
    else:
        published = "unknown"
    qs = [str(r.get("question") or "") for r in (rounds or [])[-12:] if isinstance(r, dict)]
    streak = 0
    if qs and qs[-1]:
        for q in reversed(qs):
            if q != qs[-1]:
                break
            streak += 1
    return {"pipelines": len(recent),
            "turns": {a: dict(c) for a, c in sorted(turns.items())},
            "missed": dict(missed.most_common(4)),
            "published": published,
            "repeat": streak, "repeat_ok": streak <= REPEAT_MAX}


# ── ③ 자동 최적화 ──────────────────────────────────────────────────────────────────────────────
def plan(items: list, now: float) -> dict:
    """AI 마다 다음 1시간 몫 — {agent: {res, pct, left, per_h, resets, save}}. 장부가 없으면 빈 dict."""
    out = {}
    by_id = {i.get("id"): i for i in items or [] if isinstance(i, dict) and i.get("tracked")}
    for agent, ress in AGENT_RES.items():
        best = None
        for res in ress:
            it = by_id.get(res)
            if not it or not it.get("limit"):
                continue
            limit = float(it["limit"])
            used = float(it.get("used") or 0)
            reset = _parse(it.get("resets_at"))
            fresh = bool(reset and reset.timestamp() <= now)  # 초기화 시각이 지났는데 장부가 아직 옛 날 것 — 새 한도로 본다
            if fresh:
                used = 0.0
            left = max(0.0, limit - used)
            hours = max(1.0, (reset.timestamp() - now) / 3600.0) if reset and not fresh else 24.0
            pct = 0 if fresh else (it.get("pct") if it.get("pct") is not None else round(100 * used / limit))
            row = {"res": res, "pct": pct, "left": int(left), "per_h": round(left / hours, 1),
                   "resets": None if fresh else (reset.astimezone(KST).strftime("%H:%M") if reset else None),
                   "resting": False if fresh else it.get("state") == "resting"}
            if best is None or row["per_h"] > best["per_h"]:
                best = row
        if best:
            best["save"] = bool(best["resting"] or best["left"] <= 0 or (best["pct"] or 0) >= HOT_PCT)
            out[agent] = best
    return out


# ── ④ 자동 협업 ────────────────────────────────────────────────────────────────────────────────
def route(tasks: list, budget: dict) -> tuple[dict, str] | None:
    """아무도 1시간 넘게 안 잡은 owner=any 할 일 하나 → 1시간 몫이 가장 넉넉한 허브 AI. 넘길 데가 없으면 None."""
    rows = [t for t in tasks or [] if isinstance(t, dict) and (t.get("kind") or "task") == "task"
            and t.get("state") == "todo" and t.get("owner") == "any" and str(t.get("title") or "").strip()
            and int(t.get("ago_s") or 0) >= ROUTE_WAIT_S]
    if not rows:
        return None
    rows.sort(key=lambda t: -int(t.get("ago_s") or 0))
    for task in rows:
        ok = [a for a in HUB_AIS if a in budget and not budget[a]["save"] and budget[a]["left"] > 0
              and task.get("by") != a]  # 자기가 올린 일은 solo 가 집지 않는다
        if ok:
            return task, max(ok, key=lambda a: budget[a]["per_h"])
    return None


def agent_line(agent: str, hh: str, ver: dict, budget: dict) -> tuple[str, str]:
    """판에 올릴 그 AI 의 '지금' — (state, doing ≤120자)."""
    c = (ver.get("turns") or {}).get(agent) or {}
    done = int(c.get("done") or 0)
    miss = sum(int(v) for k, v in c.items() if k in MISS_KINDS)
    b = budget.get(agent)
    bits = [f"정각 원탁 {hh}시 — 지난 1시간 냄 {done}"]
    if miss:
        bits.append(f"놓침 {miss}")
    if b:
        if b["save"]:
            bits.append(f"한도 {b['pct']}% 아낌" + (f"(→{b['resets']} 초기화)" if b.get("resets") else ""))
        else:
            bits.append(f"한도 {b['pct']}% · 다음 1시간 몫 {b['per_h']:g}")
    state = "blocked" if b and b["left"] <= 0 else ("working" if done else "idle")
    return state, _clip(" · ".join(bits), 120)


def hub_line(hh: str, ver: dict, budget: dict, shared: int, routed, applied: str | None, reads: dict) -> str:
    """허브(정각 원탁) 한 줄 ≤120자 — 판 · brief 에 그대로 보인다."""
    bits = [f"{hh}:00 파이프라인 {ver.get('pipelines', 0)}건"]
    miss = sum((ver.get("missed") or {}).values())
    if miss:
        bits.append(f"놓침 {miss}")
    bits.append({"same": "게시 ✓", "differs": "게시 어긋남", "unknown": "게시 ?"}[ver.get("published", "unknown")])
    if not ver.get("repeat_ok", True):
        bits.append(f"같은 질문 {ver.get('repeat')}연속")
    save = [NAME[a] for a, b in budget.items() if b.get("save")]
    if save:
        bits.append("아낌 " + "·".join(save))
    if shared:
        bits.append(f"기억 공유 {shared}")
    if routed:
        bits.append(f"넘김 {routed}")
    if applied and applied not in ("none", "same", "skipped"):
        bits.append(f"적용 {applied}")
    bad = [k for k, m in reads.items() if not m.get("ok")]
    if bad:
        bits.append("못 읽음 " + ",".join(bad))
    return _clip(" · ".join(bits), 120)


# ── ⑤ 자동 공용 기억 공유 ──────────────────────────────────────────────────────────────────────
def memory_to_share(rows: list, shared: list, now: float, limit: int = MEM_PER_RUN) -> list[dict]:
    """하루 안에 승격된 합의 가운데 아직 공용 기억에 안 올린 것, 새것부터 limit 건."""
    seen = set(shared or [])
    fresh = []
    for r in rows or []:
        if not isinstance(r, dict) or not r.get("key") or r["key"] in seen or not str(r.get("text") or "").strip():
            continue
        age = _age_s(r.get("promoted_at"), now)
        if age is None or age < 0 or age > MEM_LOOKBACK_S:
            continue
        fresh.append(r)
    fresh.sort(key=lambda r: str(r.get("promoted_at")), reverse=True)
    return fresh[:limit]


def memory_text(row: dict) -> str:
    agents = [NAME.get(a, a) for a in row.get("agents") or []]
    return _clip(f"[4AI 합의 · {'·'.join(agents) or '?'} · {row.get('round') or ''}] {row.get('text')}", 300)


# ── 기록 ──────────────────────────────────────────────────────────────────────────────────────
def _read(root) -> dict:
    try:
        d = json.loads((Path(root) / LAST_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def last(root) -> dict:
    return _read(root)


def _save(root, rec: dict, shared: list) -> None:
    try:
        _atomic_write(Path(root) / LAST_FILE, json.dumps({**rec, "shared_keys": shared[-SHARED_KEEP:]},
                                                         ensure_ascii=False, indent=1) + "\n")
        _append_jsonl(Path(root) / LOG_FILE, rec, cap=HISTORY_MAX)
    except OSError:
        pass


# ── 한 번 돌기 ─────────────────────────────────────────────────────────────────────────────────
def run(root, *, node: str = "h1", now: float | None = None, standby: bool = False,
        read_remote=None, read_board=None, read_status=None, read_usage=None,
        post_board=None, post_note=None, apply=None, deploy_info=None, environ=None) -> dict:
    """정각 원탁 한 번 → 기록 한 줄(dict). 읽기 · 쓰기 함수는 꽂는다(시험은 가짜, ai_hub_cli.py hourly 는 Worker)."""
    env = os.environ if environ is None else environ
    if not enabled(env):
        return {"action": "off"}
    t = time.time() if now is None else float(now)
    root = Path(root)
    at = datetime.fromtimestamp(t, KST)
    hh = at.strftime("%H")
    if standby:
        st = None
        try:
            st = read_status() if read_status else None
        except Exception:  # noqa: BLE001
            st = None
        h1 = ((st or {}).get("nodes") or {}).get("h1") or {}
        age = h1.get("age_s")
        if isinstance(age, (int, float)) and age < STANDBY_AFTER_S:
            return {"action": "skipped", "why": "h1_alive", "h1_age_s": int(age)}

    def local():
        return {"pipelines": _read_jsonl(root / "pipelines.jsonl", cap=200),
                "rounds": _read_jsonl(root / "rounds.jsonl", cap=50),
                "memory": _read_jsonl(root / "memory.jsonl", cap=500),
                "state": _read_json_quiet(root / "state.json")}

    jobs = {"local": local}
    if read_remote:
        jobs["remote"] = read_remote
    if read_board:
        jobs["board"] = read_board
    if read_usage:
        jobs["usage"] = read_usage
    got, reads = gather(jobs)
    loc = got.get("local") or {}
    remote = got.get("remote") if isinstance(got.get("remote"), dict) else {}
    board = got.get("board") if isinstance(got.get("board"), dict) else {}
    usage = got.get("usage") if isinstance(got.get("usage"), dict) else {}

    # ② 검증
    ver = verify(loc.get("pipelines"), loc.get("rounds"), (loc.get("state") or {}).get("round_id"),
                 remote.get("round_id"), t)
    # ③ 최적화
    budget = plan(usage.get("ai") or [], t)
    can_write = writes_enabled(env) and post_board is not None

    # ④ 협업 — 넘기기 하나 + AI 한 줄씩
    routed = None
    pick = route(board.get("tasks") or [], budget) if can_write else None
    if pick:
        task, agent = pick
        ok = _post_ok(post_board, {"action": "update", "id": task["id"], "owner": agent,
                                   "note": f"정각 원탁 {hh}시: 1시간 넘게 아무도 안 잡아 한도 여유가 큰 {NAME[agent]}에게 넘김"})
        if ok:
            routed = f"{task['id']}→{NAME[agent]}"
    # ⑤ 공용 기억
    prev = _read(root)
    shared_keys = [k for k in prev.get("shared_keys") or [] if isinstance(k, str)]
    shared = 0
    if writes_enabled(env) and post_note is not None:
        for row in memory_to_share(loc.get("memory"), shared_keys, t):
            if _post_ok(post_note, {"text": memory_text(row), "type": "state"}):
                shared_keys.append(row["key"])
                shared += 1
            else:
                break  # 중계가 안 받으면 다음 시각에 다시
    # ⑥ 적용
    applied = None
    info = None
    try:
        info = deploy_info() if deploy_info else None
    except Exception:  # noqa: BLE001
        info = None
    if isinstance(info, dict) and info.get("in_sync") is False and apply is not None:
        try:
            applied = str((apply() or {}).get("action") or "ran")
        except Exception as exc:  # noqa: BLE001
            applied = f"error:{type(exc).__name__}"
    line = hub_line(hh, ver, budget, shared, routed, applied, reads)
    said = {}
    if can_write:
        for a in HUB_AIS:
            state, doing = agent_line(a, hh, ver, budget)
            said[a] = _post_ok(post_board, {"action": "status", "as": a, "state": state, "doing": doing})
        said["oracle"] = _post_ok(post_board, {"action": "status", "state": "working", "doing": line})
    rec = {"at": at.isoformat(timespec="minutes"), "node": node, "standby": bool(standby), "line": line,
           "verify": ver, "budget": budget, "routed": routed, "memory_shared": shared, "applied": applied,
           "in_sync": None if not isinstance(info, dict) else info.get("in_sync"),
           "reads": reads, "said": said,
           "took_ms": int((time.time() - t) * 1000) if now is None else None}
    _save(root, rec, shared_keys)
    return {"action": "ran", **rec}


def _read_json_quiet(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _post_ok(fn, body: dict) -> bool:
    try:
        res = fn(body)
    except Exception:  # noqa: BLE001
        return False
    if isinstance(res, tuple):  # bridge._request 꼴 (status, data, err)
        status, data = res[0], res[1] if len(res) > 1 else None
        return 200 <= int(status or 0) < 300 and not (isinstance(data, dict) and data.get("ok") is False)
    return bool(res)
