# -*- coding: utf-8 -*-
"""한도 장부 — 무료 AI·서버마다 한도, 쓴 양, 초기화 시각, 상태(green·yellow·red)를 한 장에.

쓰는 법
  · 부르기 '전에' use() 로 한 칸을 먼저 잡는다. 자리가 없으면 False — 다음 AI·서버로 넘긴다.
  · pick() 은 후보 중 자리가 남은 첫 곳을 고른다(소비하지 않는다).
  · status() 는 장부 전체. yellow(경고선) 이상은 알림 대상이다.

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

WINDOWS = ("day_utc", "day_pt", "week_utc", "month_utc")
DEFAULT_WARN = 0.8


def _dt(window: str, t: float) -> datetime:
    return datetime.fromtimestamp(t, _PACIFIC if window == "day_pt" else timezone.utc)


def window_key(window: str, t: float) -> str:
    d = _dt(window, t)
    if window in ("day_utc", "day_pt"):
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
    if window in ("day_utc", "day_pt"):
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


def _info(resource: str, spec: dict, used: float, t: float) -> dict:
    limit = float(spec["limit"])
    return {
        "resource": resource,
        "used": used,
        "limit": limit,
        "state": _state(used, limit, float(spec.get("warn", DEFAULT_WARN))),
        "window": spec["window"],
        "resets_at": datetime.fromtimestamp(reset_at(spec["window"], t), timezone.utc).isoformat(timespec="seconds"),
    }


def use(conn, limits: dict, resource: str, amount: float = 1, *, now: float | None = None) -> tuple[bool, dict]:
    """자리가 있으면 amount 만큼 잡고 True. 없으면 아무것도 바꾸지 않고 False."""
    spec = limits[resource]
    t = clock(now)
    key = window_key(spec["window"], t)
    with tx(conn):
        used = _used(conn, resource, key)
        if used + amount > float(spec["limit"]):
            return False, _info(resource, spec, used, t)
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
    return _used(conn, resource, window_key(spec["window"], t)) + amount <= float(spec["limit"])


def pick(conn, limits: dict, candidates, amount: float = 1, *, now: float | None = None) -> str | None:
    """후보 중 자리가 남은 첫 곳. 하나도 없으면 None."""
    for name in candidates:
        if room(conn, limits, name, amount, now=now):
            return name
    return None


def status(conn, limits: dict, *, now: float | None = None) -> list[dict]:
    t = clock(now)
    return [_info(name, spec, _used(conn, name, window_key(spec["window"], t)), t)
            for name, spec in sorted(limits.items())]
