# -*- coding: utf-8 -*-
"""한도 장부 — 무료 AI·서버마다 한도, 쓴 양, 초기화 시각, 상태(green·yellow·red)를 한 장에.

쓰는 법
  · 부르기 '전에' use() 로 한 칸을 먼저 잡는다. 자리가 없으면 False — 다음 AI·서버로 넘긴다.
  · pick() 은 후보 중 자리가 남은 첫 곳을 고른다(소비하지 않는다).
  · status() 는 장부 전체. yellow(경고선) 이상은 알림 대상이다.
  · 제공자가 429(한도 초과)를 돌려주면 mark_limited() — 그 자원을 잠시 쉬게 한다(cooldown).
    장부의 숫자는 어림이고 429 가 진실이다. 쉬는 동안 room()·pick()·use() 는 그 자원을 고르지 않는다.
    하루 한도(PerDay)면 그 창이 끝날 때까지, 분당 한도면 알려 준 초만큼, 모르면 2·4·8…분으로 늘린다.
    성공하면 clear_limited() 로 바로 푼다.

갱신은 코드가 한다 — 토큰이 들지 않는다. 한도 수치는 quotas.json 에 두고, 실제 계정 화면과 다르면
그 파일만 고친다(보고된 수치보다 조금 낮게 잡아 여유를 둔다).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .store import clock, tx

try:  # 서버에 시간대 자료가 없으면 태평양 표준시로 근사한다.
    from zoneinfo import ZoneInfo
    _PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover - 환경에 따라
    _PACIFIC = timezone(timedelta(hours=-8))

WINDOWS = ("day_utc", "day_pt", "day_kst", "week_utc", "month_utc")
_KST = timezone(timedelta(hours=9))  # 한국은 서머타임이 없다
DEFAULT_WARN = 0.8
COOLDOWN_BASE_S = 120  # 이유를 모르는 429 의 첫 쉼. 연속이면 두 배씩(창 끝을 넘지 않는다).


def _dt(window: str, t: float) -> datetime:
    tz = {"day_pt": _PACIFIC, "day_kst": _KST}.get(window, timezone.utc)
    return datetime.fromtimestamp(t, tz)


def window_key(window: str, t: float) -> str:
    d = _dt(window, t)
    if window in ("day_utc", "day_pt", "day_kst"):
        return d.strftime("%Y-%m-%d")
    if window == "week_utc":
        year, week, _ = d.isocalendar()
        return f"{year}-W{week:02d}"
    if window == "month_utc":
        return d.strftime("%Y-%m")
    raise ValueError(f"unknown window: {window}")


def reset_at(window: str, t: float) -> float:
    """다음 초기화 시각(epoch 초)."""
    d = _dt(window, t)
    start = d.replace(hour=0, minute=0, second=0, microsecond=0)
    if window in ("day_utc", "day_pt", "day_kst"):
        nxt = start + timedelta(days=1)
    elif window == "week_utc":
        nxt = start - timedelta(days=start.weekday()) + timedelta(days=7)
    elif window == "month_utc":
        nxt = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
    else:
        raise ValueError(f"unknown window: {window}")
    return nxt.timestamp()


def load_limits(path: str | Path) -> dict[str, dict]:
    """quotas.json 의 resources 를 읽고 형식을 확인한다."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    limits = data.get("resources", {})
    for name, spec in limits.items():
        if spec.get("window") not in WINDOWS:
            raise ValueError(f"{name}: window 는 {WINDOWS} 중 하나")
        if not isinstance(spec.get("limit"), (int, float)) or spec["limit"] <= 0:
            raise ValueError(f"{name}: limit 은 양수")
    return limits


def _used(conn, resource: str, key: str) -> float:
    row = conn.execute("SELECT used FROM quota WHERE resource=? AND window_key=?", (resource, key)).fetchone()
    return float(row["used"]) if row else 0.0


def _state(used: float, limit: float, warn: float) -> str:
    if used >= limit:
        return "red"
    if used >= limit * warn:
        return "yellow"
    return "green"


def _info(resource: str, spec: dict, used: float, t: float, cooling_s: float = 0.0) -> dict:
    limit = float(spec["limit"])
    info = {
        "resource": resource,
        "used": used,
        "limit": limit,
        "state": "red" if cooling_s > 0 else _state(used, limit, float(spec.get("warn", DEFAULT_WARN))),
        "window": spec["window"],
        "resets_at": datetime.fromtimestamp(reset_at(spec["window"], t), timezone.utc).isoformat(timespec="seconds"),
    }
    if cooling_s > 0:
        info["cooling_s"] = int(cooling_s)
    return info


def _cooling(conn, resource: str, t: float) -> float:
    row = conn.execute("SELECT until FROM cooldown WHERE resource=?", (resource,)).fetchone()
    return max(0.0, float(row["until"]) - t) if row else 0.0


def use(conn, limits: dict, resource: str, amount: float = 1, *, now: float | None = None) -> tuple[bool, dict]:
    """자리가 있으면 amount 만큼 잡고 True. 없으면 아무것도 바꾸지 않고 False."""
    spec = limits[resource]
    t = clock(now)
    key = window_key(spec["window"], t)
    with tx(conn):
        used = _used(conn, resource, key)
        if used + amount > float(spec["limit"]) or _cooling(conn, resource, t) > 0:
            return False, _info(resource, spec, used, t, _cooling(conn, resource, t))
        conn.execute("INSERT INTO quota (resource, window_key, used) VALUES (?,?,?) "
                     "ON CONFLICT(resource, window_key) DO UPDATE SET used = used + excluded.used",
                     (resource, key, amount))
    return True, _info(resource, spec, used + amount, t)


def record(conn, limits: dict, resource: str, amount: float, *, now: float | None = None) -> dict:
    """한도와 상관없이 실제로 쓴 양을 더한다(제공자가 사후에 알려 준 사용량 등)."""
    spec = limits[resource]
    t = clock(now)
    key = window_key(spec["window"], t)
    with tx(conn):
        conn.execute("INSERT INTO quota (resource, window_key, used) VALUES (?,?,?) "
                     "ON CONFLICT(resource, window_key) DO UPDATE SET used = used + excluded.used",
                     (resource, key, amount))
        used = _used(conn, resource, key)
    return _info(resource, spec, used, t)


def room(conn, limits: dict, resource: str, amount: float = 1, *, now: float | None = None) -> bool:
    spec = limits.get(resource)
    if spec is None:
        return False
    t = clock(now)
    if _cooling(conn, resource, t) > 0:
        return False
    return _used(conn, resource, window_key(spec["window"], t)) + amount <= float(spec["limit"])


def mark_limited(conn, limits: dict, resource: str, *, seconds: float | None = None,
                 whole_window: bool = False, reason: str = "", now: float | None = None) -> dict:
    """제공자의 한도 초과(429)를 적는다. 쉼이 끝나는 시각(until)과 연속 횟수(strikes)를 돌려준다.

    whole_window: 하루 한도처럼 창이 끝나야 풀리는 것 — 창 끝까지 쉰다.
    seconds: 제공자가 알려 준 대기 시간(분당 한도 등).
    둘 다 없으면 COOLDOWN_BASE_S·2^(strikes-1). 어느 쪽이든 창 끝(초기화)을 넘기지 않는다.
    """
    spec = limits[resource]
    t = clock(now)
    key = window_key(spec["window"], t)
    end = reset_at(spec["window"], t)
    with tx(conn):
        row = conn.execute("SELECT window_key, strikes FROM cooldown WHERE resource=?", (resource,)).fetchone()
        strikes = (int(row["strikes"]) if row and row["window_key"] == key else 0) + 1
        if whole_window:
            until = end
        elif seconds is not None:
            until = t + max(1.0, float(seconds))
        else:
            until = t + COOLDOWN_BASE_S * (2 ** min(strikes - 1, 12))
        until = min(until, end)
        conn.execute("INSERT INTO cooldown (resource, window_key, until, strikes, reason, updated_at) "
                     "VALUES (?,?,?,?,?,?) ON CONFLICT(resource) DO UPDATE SET window_key=excluded.window_key, "
                     "until=excluded.until, strikes=excluded.strikes, reason=excluded.reason, "
                     "updated_at=excluded.updated_at",
                     (resource, key, until, strikes, reason[:80], t))
    return {"resource": resource, "until": until, "cooling_s": int(until - t), "strikes": strikes,
            "whole_window": whole_window}


def clear_limited(conn, resource: str) -> None:
    """성공하면 쉼과 연속 횟수를 지운다."""
    with tx(conn):
        conn.execute("DELETE FROM cooldown WHERE resource=?", (resource,))


def cooling(conn, limits: dict, resource: str, *, now: float | None = None) -> float:
    """쉼이 남은 초(0 이면 쓸 수 있다). 장부에 없는 자원은 0."""
    if resource not in limits:
        return 0.0
    return _cooling(conn, resource, clock(now))


def pick(conn, limits: dict, candidates, amount: float = 1, *, now: float | None = None) -> str | None:
    """후보 중 자리가 남은 첫 곳. 하나도 없으면 None."""
    for name in candidates:
        if room(conn, limits, name, amount, now=now):
            return name
    return None


def status(conn, limits: dict, *, now: float | None = None) -> list[dict]:
    t = clock(now)
    return [_info(name, spec, _used(conn, name, window_key(spec["window"], t)), t, _cooling(conn, name, t))
            for name, spec in sorted(limits.items())]
