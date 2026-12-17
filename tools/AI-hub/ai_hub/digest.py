# -*- coding: utf-8 -*-
"""하루 요약(digest) — 오라클이 어제 하루를 스스로 집계해 둔다. 피클이 매시 조회하지 않아도 되게.

왜
  2026-12-08: 피클 AI 가 매시 get_4ai_state(전체 상태 ~32KB)와 get_fleet_status 를 불러 감시했다.
  하루 24번 × 수천 토큰. 감시는 오라클의 허브 의사(doctor)가 30분마다 이미 하고 있으니, 피클은 문제가 생길 때
  (Slack) 와 하루 한 번(02:00 KST 일괄 작업 때) 이 요약만 읽으면 된다.

무엇을 세나(어제 00:00~24:00 KST)
  · 끝난 파이프라인 수, 차례별 결과: done · quota_paced · quota_exhausted · daily_cap · overdue(30분 시한) · bridge_error · other
  · claude · chatgpt 차례의 시간대별(0~23시) 제출 수와 시한 초과 수 — Fire 분배를 사람이 손으로 세지 않게
  · 회차 수와 평균 보상(rounds.jsonl)
  · 그날 허브 의사가 본 경고 · 위급 코드
  · (있으면) 오라클 claude_fire_watcher 가 남긴 fire-stats.json: {"day", "fired", "blocked", "by_hour", "prev"}
    — "prev" 는 날이 바뀔 때 옮겨 둔 어제 것(같은 모양). 요약은 day 또는 prev.day 가 어제인 쪽을 읽는다.

기록
  파이프라인이 끝날 때마다 pipelines.jsonl 에 짧은 한 줄(PipelineStore.save 가 남긴다).
  요약은 <허브 루트>/daily.json, 공개 상태 hub.daily(하루에 한 번만 바뀐다). 개인정보 · 비밀값 없음.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
BUILD_AFTER_MIN = 90  # 01:30 KST 뒤 첫 의사 회차에 어제 요약을 만든다(피클 02:00 일괄 작업 전)
DAILY = "daily.json"
PIPELINES = "pipelines.jsonl"
FIRE_STATS = "fire-stats.json"
HOURLY_AGENTS = ("chatgpt", "claude")
_KINDS = ("quota_paced", "quota_exhausted", "daily_cap", "overdue", "bridge_error", "no_fire", "backoff",
          "routine_off", "routine_dormant")


def _kst(iso) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=KST)
    return t.astimezone(KST)


def _rows(path: Path) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    out.append(row)
    except OSError:
        pass
    return out


def pipeline_line(p: dict) -> dict:
    """끝난 파이프라인 한 줄 — 차례 결과만(질문 · 제출 · 주장은 넣지 않는다)."""
    return {"id": p.get("id"), "completed_at": p.get("completed_at"),
            "turns": [{"agent": t.get("agent"), "status": t.get("status"),
                       "completed_at": t.get("completed_at"),
                       "reason": str(t.get("skip_reason") or "")[:60]} for t in p.get("turns") or []]}


def kind(turn: dict) -> str:
    if turn.get("status") != "skipped":
        return "done"
    reason = turn.get("reason") or ""
    for k in _KINDS:
        if reason.startswith(k):
            return k
    return "other"


def build(root, day: date) -> dict:
    """그날(KST) 요약 — 없는 자료는 0 · 생략."""
    root = Path(root)
    seen, agents = set(), {}
    hourly = {a: {"done": [0] * 24, "overdue": [0] * 24} for a in HOURLY_AGENTS}
    pipelines = 0
    for row in _rows(root / PIPELINES):
        end = _kst(row.get("completed_at"))
        if not end or end.date() != day or row.get("id") in seen:
            continue
        seen.add(row.get("id"))
        pipelines += 1
        for turn in row.get("turns") or []:
            a, k = turn.get("agent") or "?", kind(turn)
            agents.setdefault(a, {})
            agents[a][k] = agents[a].get(k, 0) + 1
            at = _kst(turn.get("completed_at"))
            if a in hourly and at and at.date() == day and k in ("done", "overdue"):
                hourly[a][k][at.hour] += 1
    rewards = [float(r["reward"]) for r in _rows(root / "rounds.jsonl")
               if (_kst(r.get("at")) or datetime.min.replace(tzinfo=KST)).date() == day
               and isinstance(r.get("reward"), (int, float)) and not r.get("simulation")]
    out = {"day": day.isoformat(), "pipelines": pipelines, "turns": agents,
           "hourly": {a: h for a, h in hourly.items() if any(h["done"]) or any(h["overdue"])},
           "rounds": len(rewards), "reward_avg": round(sum(rewards) / len(rewards), 2) if rewards else None}
    try:
        fire = json.loads((root / FIRE_STATS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        fire = None
    # 감시는 00:00 KST 에 새 날로 넘기며 어제 것을 "prev" 에 남긴다(요약은 01:30 뒤에 만들어지므로).
    for f in (fire, (fire or {}).get("prev") if isinstance(fire, dict) else None):
        if isinstance(f, dict) and f.get("day") == out["day"]:
            out["fire"] = {k: f[k] for k in ("fired", "blocked", "by_hour") if k in f}
            break
    return out


def due(now: float, mark_day: str | None) -> date | None:
    """만들 차례면 어제 날짜(KST), 아니면 None."""
    t = datetime.fromtimestamp(now, KST)
    if t.hour * 60 + t.minute < BUILD_AFTER_MIN:
        return None
    yesterday = t.date() - timedelta(days=1)
    return None if mark_day == yesterday.isoformat() else yesterday


def read(root) -> dict:
    try:
        data = json.loads((Path(root) / DAILY).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write(root, digest: dict) -> None:
    path = Path(root) / DAILY
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(digest, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def text(d: dict, node: str) -> str:
    """Slack 용 몇 줄."""
    lines = [f"[4-AI 허브 · {node}] {d.get('day')} 하루 요약 — 파이프라인 {d.get('pipelines', 0)} · "
             f"회차 {d.get('rounds', 0)} · 평균 보상 {d.get('reward_avg')}"]
    for a, ks in sorted((d.get("turns") or {}).items()):
        lines.append(f"• {a}: " + " · ".join(f"{k} {v}" for k, v in sorted(ks.items())))
    for a, h in sorted((d.get("hourly") or {}).items()):
        lines.append(f"• {a} 시간대별 제출: " + ",".join(str(x) for x in h["done"]))
    if d.get("fire"):
        f = d["fire"]
        lines.append(f"• Fire {f.get('fired')} · 상한 차단 {f.get('blocked')}")
    if d.get("doctor"):
        lines.append("• 의사 코드: " + ", ".join(d["doctor"][:8]))
    return "\n".join(lines)
