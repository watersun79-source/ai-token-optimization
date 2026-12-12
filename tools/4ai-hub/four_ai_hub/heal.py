# -*- coding: utf-8 -*-
"""자가 치유 — 되풀이되는 장애를 태깅하고, 사람이 보기 전에 1차 복구를 하고, 그 이력을 남긴다.

무늬(pattern)        잡는 곳                                   1차 복구(remedy)
  kv_quota           의사: Worker /health kv_last_error.quota  게시 줄이기(publish_lean 24시간: 바뀌어도 20분에 한 번만 게시)
  worker_dead|hung|stale  지키미(gemini_watch)                 상주 워커 다시 띄우기(restart_worker)
  mirror_lag         의사: 공개 상태가 묵음(state_stale) · 1호기  그 자리에서 강제 게시(force_publish)
  steal_throttle     회차: /proc/stat 의 steal 몫 ≥ 60%          느림 모드 30분(slow_mode: 자동 배포 시험을 미룸, 최대 2시간)
  orphan_procs       회차 · 미러: 주인 잃은 브라우저 · 멈춘 시험(four_ai_hub.reaper)  치우기(reap: SIGKILL)
  bridge_timeout     파이프라인: chatgpt 중계 시간 초과 · 502/504  중계 쉬기(bridge_backoff 10→20→40분 … 2시간: 그동안 chatgpt
                     차례를 부르지 않고 바로 넘긴다 — 몫 · 회차 시간을 태우지 않음)

태깅
  같은 무늬가 7일 안에 2번 넘게 나오면 '되풀이(recurring)'. kv_quota 가 되풀이면 게시 줄이기를 미리 켠다.

기록
  <허브 루트>/heal.jsonl(한 줄 한 사건, 상한) · heal-state.json(무늬별 시각 · 켜진 깃발).
  같은 무늬 · 같은 복구가 1시간 안에 또 나오면 새 줄 대신 횟수만 올린다(이력이 같은 일로 넘치지 않게).
  공개 상태 hub.heal = {count_24h, last_at(무늬별 마지막 시각), recurring, flags, last[5]} — 사건이 있을 때만 바뀐다. /4ai/brief 의 auto_healed.
  사건마다 피클 인수인계 큐(four_ai_hub.handoff)에도 한 줄.
끄기: FOURAI_HEAL=0 (태깅 · 기록은 하고 복구만 하지 않는다).
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

LOG = "heal.jsonl"
STATE = "heal-state.json"
LOG_CAP = 2000
MERGE_S = 3600
RECUR_WINDOW_S = 7 * 86400
RECUR_N = 2
LEAN_S = 24 * 3600
LEAN_MIN_PUBLISH_S = 20 * 60
SLOW_S = 30 * 60
SLOW_MAX_DEFER_S = 2 * 3600
STEAL_PCT = 60.0
STEAL_MIN_TICKS = 300           # 3초(100Hz) 넘게 잰 표본만
BACKOFF_BASE_S = 600
BACKOFF_MAX_S = 7200
TRANSIENT = ("timeouterror", "timeout", "urlerror", "remotedisconnected", "connectionreseterror",
             "http_502:ai_error", "http_504", "http_524", "http_522")
PATTERNS = {
    "kv_quota": "publish_lean", "worker_dead": "restart_worker", "worker_hung": "restart_worker",
    "worker_stale": "restart_worker", "mirror_lag": "force_publish", "steal_throttle": "slow_mode",
    "bridge_timeout": "bridge_backoff", "orphan_procs": "reap",
}
_OFF = ("0", "false", "no", "off")


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_HEAL", "1")).strip().lower() not in _OFF


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def _ts(iso) -> float | None:
    try:
        v = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).timestamp()


def _read_state(root) -> dict:
    try:
        d = json.loads((Path(root) / STATE).read_text(encoding="utf-8"))
        if isinstance(d, dict):
            d.setdefault("seen", {})
            d.setdefault("flags", {})
            return d
    except (OSError, ValueError):
        pass
    return {"seen": {}, "flags": {}}


def _write_state(root, d: dict) -> None:
    path = Path(root) / STATE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _rows(root) -> list[dict]:
    out = []
    try:
        with open(Path(root) / LOG, encoding="utf-8") as fh:
            for line in fh:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict):
                    out.append(r)
    except OSError:
        pass
    return out


def _write_rows(root, rows: list[dict]) -> None:
    path = Path(root) / LOG
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows[-LOG_CAP:]),
                   encoding="utf-8")
    os.replace(tmp, path)


def count(root, code: str, now: float | None = None, window_s: float = RECUR_WINDOW_S) -> int:
    t = time.time() if now is None else float(now)
    return sum(1 for x in _read_state(root)["seen"].get(code, []) if 0 <= t - float(x) <= window_s)


def recurring(root, code: str, now: float | None = None) -> bool:
    return count(root, code, now) >= RECUR_N


def record(root, code: str, action: str, ok: bool, detail: str = "", node: str = "",
           now: float | None = None) -> dict:
    """사건 하나를 태깅 · 기록하고 피클 큐에 한 줄. 같은 무늬 · 복구가 1시간 안이면 횟수만 올린다."""
    t = time.time() if now is None else float(now)
    node = node or os.environ.get("FOURAI_NODE", "")
    st = _read_state(root)
    seen = [x for x in st["seen"].get(code, []) if 0 <= t - float(x) <= RECUR_WINDOW_S] + [t]
    st["seen"][code] = seen[-50:]
    _write_state(root, st)
    rows = _rows(root)
    last = rows[-1] if rows else {}
    detail = " ".join(str(detail or "").split())[:120]
    if (last.get("code") == code and last.get("action") == action and last.get("ok") == bool(ok)
            and 0 <= t - (_ts(last.get("at")) or 0) <= MERGE_S):
        last["n"] = int(last.get("n") or 1) + 1
        last["last"] = _iso(t)
        row = last
    else:
        row = {"at": _iso(t), "code": code, "action": action, "ok": bool(ok), "detail": detail,
               "node": node, "n": 1}
        rows.append(row)
        try:
            from . import handoff
            handoff.push(root, "heal", f"heal:{code}:{action}",
                         f"{code} → {action} {'ok' if ok else 'FAILED'}"
                         + (f" ({detail})" if detail else "") + (" · recurring" if len(seen) >= RECUR_N else ""),
                         level="info" if ok else "warn", node=node, now=t)
        except Exception:  # noqa: BLE001
            pass
    _write_rows(root, rows)
    return row


def set_flag(root, name: str, seconds: float, why: str, now: float | None = None) -> None:
    t = time.time() if now is None else float(now)
    st = _read_state(root)
    cur = st["flags"].get(name) or {}
    since = cur.get("since") if float(cur.get("until") or 0) > t else t
    st["flags"][name] = {"until": t + float(seconds), "since": since, "why": str(why)[:40]}
    _write_state(root, st)


def flag(root, name: str, now: float | None = None) -> dict | None:
    """켜져 있으면 {until, since, why}, 아니면 None."""
    t = time.time() if now is None else float(now)
    f = _read_state(root)["flags"].get(name)
    return f if isinstance(f, dict) and float(f.get("until") or 0) > t else None


# ------------------------------------------------------------------ 무늬별 1차 복구

def on_kv_quota(root, node: str = "", now: float | None = None) -> dict | None:
    """KV 무료 쓰기 소진 — 다음 24시간 게시를 줄인다(바뀌어도 20분에 한 번). 이미 켜져 있으면 다시 적지 않는다."""
    t = time.time() if now is None else float(now)
    if flag(root, "publish_lean", t):
        return None
    if enabled():
        set_flag(root, "publish_lean", LEAN_S, "kv_quota", now=t)
    return record(root, "kv_quota", PATTERNS["kv_quota"], ok=enabled(), detail="publish every 20m for 24h",
                  node=node, now=t)


def publish_allowed(root, last_ok_age_s: float | None, now: float | None = None) -> bool:
    """게시 줄이기가 켜져 있으면 마지막 성공 게시 뒤 20분이 지나야 다시 올린다."""
    if not flag(root, "publish_lean", now):
        return True
    return last_ok_age_s is None or last_ok_age_s >= LEAN_MIN_PUBLISH_S


def on_worker_restart(root, verdict: str, ok: bool, detail: str = "", node: str = "",
                      now: float | None = None) -> dict:
    return record(root, f"worker_{verdict}", "restart_worker", ok=ok, detail=detail, node=node, now=now)


def on_state_stale(root, publish, node: str = "", now: float | None = None) -> dict | None:
    """공개 상태가 묵었다 — 1호기가 그 자리에서 강제로 게시한다(publish(force=True) 결과의 ok)."""
    if not enabled():
        return record(root, "mirror_lag", "force_publish", ok=False, detail="FOURAI_HEAL=0", node=node, now=now)
    try:
        res = publish() or {}
    except Exception as exc:  # noqa: BLE001
        res = {"ok": False, "error": type(exc).__name__}
    return record(root, "mirror_lag", "force_publish", ok=bool(res.get("ok")),
                  detail=str(res.get("error") or res.get("status") or ""), node=node, now=now)


def cpu_ticks(proc_stat: str | None = None) -> tuple[int, int] | None:
    """(steal, total) — guest 는 user 에 이미 들어 있어 뺀다. FOURAI_PROC_STAT 로 바꿀 수 있다(시험)."""
    proc_stat = proc_stat or os.environ.get("FOURAI_PROC_STAT") or "/proc/stat"
    try:
        with open(proc_stat) as fh:
            vals = [int(x) for x in fh.readline().split()[1:9]]
        return (vals[7] if len(vals) > 7 else 0), sum(vals)
    except (OSError, ValueError):
        return None


def on_steal(root, before, after, node: str = "", now: float | None = None) -> dict | None:
    """회차 동안 하이퍼바이저가 가져간 몫이 STEAL_PCT 넘으면 느림 모드 30분(이미 켜져 있으면 늘리기만)."""
    if not before or not after:
        return None
    ds, dt = after[0] - before[0], after[1] - before[1]
    if dt < STEAL_MIN_TICKS or ds < 0:
        return None
    pct = 100.0 * ds / dt
    if pct < STEAL_PCT:
        return None
    t = time.time() if now is None else float(now)
    was = flag(root, "slow_mode", t)
    if enabled():
        set_flag(root, "slow_mode", SLOW_S, f"steal={pct:.0f}%", now=t)
    if was:
        return None
    return record(root, "steal_throttle", PATTERNS["steal_throttle"], ok=enabled(),
                  detail=f"steal {pct:.0f}% — defer selfupdate tests" + _top_names(), node=node, now=t)


def _top_names() -> str:
    """CPU 를 많이 쓴 같은 사용자 프로세스 셋(이름 · 평균 %) — steal 원인을 기록에서 바로 보게."""
    try:
        from . import reaper as R
        rows = R.top(R.read_procs(), R.uptime_s())
    except Exception:  # noqa: BLE001
        return ""
    return (" · top " + ", ".join(f"{r['name']} {r['pct']:.0f}%" for r in rows)) if rows else ""


def defer_selfupdate(root, now: float | None = None) -> bool:
    """느림 모드면 자동 배포 시험을 미룬다 — 단 느림 모드가 2시간 넘게 이어지면 더는 미루지 않는다."""
    t = time.time() if now is None else float(now)
    f = flag(root, "slow_mode", t)
    return bool(f) and t - float(f.get("since") or t) < SLOW_MAX_DEFER_S


def is_transient(err) -> bool:
    e = str(err or "").lower()
    if e.startswith("bridge_error:"):
        e = e[len("bridge_error:"):]
    return any(e.startswith(k) for k in TRANSIENT)


def on_bridge_timeout(root, err: str, node: str = "", now: float | None = None) -> dict | None:
    """chatgpt 중계가 일시 장애 — 다음 회차들이 그 중계를 10→20→40분 … 2시간 부르지 않게(몫 · 회차 시간 0).

    쉬는 동안 run_pipeline 은 chatgpt 차례를 backoff 로 바로 넘긴다(30분 시한을 기다리지 않는다).
    """
    t = time.time() if now is None else float(now)
    n = count(root, "bridge_timeout", t, window_s=6 * 3600)
    secs = min(BACKOFF_MAX_S, BACKOFF_BASE_S * (2 ** n))
    if enabled():
        set_flag(root, "bridge_backoff", secs, str(err or "")[:40], now=t)
    code = str(err or "").split(":", 1)[-1][:40] if str(err or "").startswith("bridge_error:") else str(err or "")[:40]
    return record(root, "bridge_timeout", f"bridge_backoff:{int(secs // 60)}m", ok=enabled(), detail=code,
                  node=node, now=t)


def backing_off(root, now: float | None = None) -> bool:
    return flag(root, "bridge_backoff", now) is not None


def from_watch(root, out: dict, node: str = "", now: float | None = None) -> dict | None:
    """상주 워커 지키미(gemini_watch.ensure) 결과 → 다시 띄웠으면 worker_dead · worker_hung · worker_stale 로 기록."""
    if not isinstance(out, dict) or out.get("action") not in ("restarted", "start_failed"):
        return None
    verdict = str(out.get("verdict") or "dead")
    return on_worker_restart(root, verdict, ok=out["action"] == "restarted",
                             detail=str(out.get("stopped") or ""), node=node, now=now)


def from_findings(root, findings, node: str, publish=None, now: float | None = None) -> list[dict]:
    """의사 진단 → 1차 복구. kv_quota 는 어느 호기든 게시 줄이기, state_stale 은 1호기만 강제 게시."""
    out = []
    codes = {f.get("code") for f in findings or [] if isinstance(f, dict)}
    try:
        if "kv_quota" in codes:
            r = on_kv_quota(root, node=node, now=now)
            if r:
                out.append(r)
        if "state_stale" in codes and node == "h1" and publish is not None:
            r = on_state_stale(root, publish, node=node, now=now)
            if r:
                out.append(r)
    except Exception:  # noqa: BLE001 - 치유가 의사를 막지 않는다
        pass
    return out


# ------------------------------------------------------------------ 공개

def public(root, now: float | None = None) -> dict | None:
    """hub.heal — 지난 24시간 무늬별 수 · 되풀이 무늬 · 켜진 깃발 · 마지막 5건. 사건이 없으면 None."""
    t = time.time() if now is None else float(now)
    rows = _rows(root)
    st = _read_state(root)
    if not rows and not st["flags"]:
        return None
    day = [r for r in rows if 0 <= t - (_ts(r.get("last") or r.get("at")) or 0) <= 86400]
    counts: dict = {}
    last_at: dict = {}
    for r in day:
        c = r.get("code")
        counts[c] = counts.get(c, 0) + int(r.get("n") or 1)
        seen = r.get("last") or r.get("at")
        if seen and (c not in last_at or (_ts(seen) or 0) > (_ts(last_at[c]) or 0)):
            last_at[c] = seen
    flags = {k: _iso(float(v["until"])) for k, v in sorted(st["flags"].items())
             if isinstance(v, dict) and float(v.get("until") or 0) > t}
    rec = sorted(c for c in st["seen"] if count(root, c, t) >= RECUR_N)
    return {"count_24h": counts, "last_at": last_at, "recurring": rec, "flags": flags,
            "last": [{"at": r.get("at"), "code": r.get("code"), "action": r.get("action"), "ok": r.get("ok"),
                      "n": r.get("n", 1)} for r in rows[-5:]][::-1]}


