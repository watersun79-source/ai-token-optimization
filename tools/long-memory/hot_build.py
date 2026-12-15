#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HOT.md 생성기 — WARM 색인에서 세션 첫 읽기 한 장(≤2,048B)을 뽑는다.

사용:
  python3 external-memory/tools/hot_build.py            # HOT.md 다시 쓰기
  python3 external-memory/tools/hot_build.py --check    # 쓰지 않고 바이트만 검사(exit 1=초과)

HOT 은 손으로 고치지 않는다. WARM 에 항목이 늘면 여기서 다시 뽑는다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

VERSION = "1.6.0"
STATE_CHARS = 56
RULE_CHARS = 38


def clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def mmdd(ts: str) -> str:
    digits = "".join(ch for ch in ts[:10] if ch.isdigit())
    return f"{digits[4:6]}-{digits[6:8]}" if len(digits) >= 8 else "----"


def render(state_chars=STATE_CHARS, rule_chars=RULE_CHARS) -> str:
    every = C.warm_all_entries()
    entries = [e for e in every if "[SUPERSEDED" not in e.get("text", "")]
    tone = C.tone_line()
    states = [e for e in entries if e["type"] == "state"][-3:]
    recent = [e for e in entries if e["type"] in ("rule", "decision")][-5:]
    # 2026-12-16 수리: HOT 은 WARM 색인에서 뽑은 것이라 담긴 내용이 색인보다 앞설 수 없다.
    #   생성 시각(ts_iso)을 적으면 새 항목이 없는 날에도 HOT 만 하루씩 앞서
    #   hot_lag_days > 1.0 이 되어 backup_audit·squad_telemetry·github_worker_squad·
    #   hot_warm_version 4건이 매일 04:04 재생성 때마다 깨졌다(12-15·12-16 반복).
    #   그래서 '담고 있는 최신 항목 시각'을 적는다 — 색인에 새 항목이 들어오면 그때 앞으로 간다.
    stamps = [e.get("ts", "") for e in every if e.get("ts")]
    stamp = max(stamps) if stamps else C.ts_iso()
    out = [
        tone,
        f"version: {VERSION} · updated: {stamp}",
        "# HOT — 세션 첫 읽기 (상한 2,048B)",
        "읽기: 이 파일에서 멈춘다. 더 필요하면 WARM.md 색인에서 ID로 꺼낸다.",
        f"## 지금 ({len(states)}줄)",
    ]
    for s in states:
        out.append(f"- [{mmdd(s['ts'])}] {clip(s['text'], state_chars)}")
    out.append(f"## 최근 지시 {len(recent)}")
    for r in recent:
        hhmm = r["ts"][11:16]
        out.append(f"- {r['id']} {mmdd(r['ts'])} {hhmm} {clip(r['text'], rule_chars)}")
    out += [
        "## 원문 정본 (요약 아님)",
        "- 사용자 선언: SHARED_MEMORY.md §0 (원문·추가 지시 누적)",
        "- 말투 전문: SHARED_MEMORY.md 「사용자 말투 선호」 · RESTORE.md §1",
        "## 포인터",
        "- 색인: WARM.md (한 줄=한 항목, ID로 COLD 지목) · 조회 query.py",
        "- 전문: RESTORE.md §2 순서 · 기준본 SHARED_MEMORY.md",
        "- COLD: memory/episodes·memory/history (통째 읽기 금지, 검색만)",
        "- 외부 AI 접속: AI_FAST_CONNECT.md",
    ]
    return "\n".join(out) + "\n"


def build() -> tuple[int, str]:
    """상한에 들어올 때까지 줄임 한도를 좁혀 다시 뽑는다. 못 들어가면 (초과,본문)."""
    state_chars, rule_chars = STATE_CHARS, RULE_CHARS
    for _ in range(6):
        text = render(state_chars, rule_chars)
        size = C.nbytes(text)
        if size <= C.HOT_MAX_BYTES:
            return size, text
        state_chars = max(24, state_chars - 6)
        rule_chars = max(18, rule_chars - 4)
    return C.nbytes(text), text


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv[1:])
    size, text = build()
    if args.check:
        state = "OK" if size <= C.HOT_MAX_BYTES else "초과"
        print(f"HOT {size:,}B / {C.HOT_MAX_BYTES:,}B — {state}")
        return 0 if size <= C.HOT_MAX_BYTES else 1
    if size > C.HOT_MAX_BYTES:
        print(f"HOT {size:,}B — 상한 {C.HOT_MAX_BYTES:,}B 초과: WARM 줄임 필요", file=sys.stderr)
        return 1
    C.HOT.write_text(text, encoding="utf-8")
    print(f"HOT.md {size:,}B · 상한 {C.HOT_MAX_BYTES:,}B · 여유 {C.HOT_MAX_BYTES - size:,}B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
