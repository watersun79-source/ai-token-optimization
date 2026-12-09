#!/usr/bin/env python3
"""실측 기반 일일 사용량 예측/보정 계산기 (1.5배 이벤트·소수점 누적)."""
import argparse, json
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
STATE_PATH = Path("/workspace/external-memory/QUOTA_STATE.json")

# 1.5배 이벤트 기간(~2026-12-09) 기준 실측 단가 (%p)
COSTS_15X = {
    "chat": 0.15,       # 툴 없는 짧은 대화
    "read": 0.30,       # 파일 읽기/검색 1회
    "edit": 0.40,       # 파일 수정 1회
    "shell": 0.50,      # 가벼운 shell/API 1회
    "image": 0.60,      # 이미지 첨부 턴
    "hourly": 1.00,     # 매시 정각 경량 점검 1회 (12:40~18:07 실측 검증)
    "heavy": 3.00,      # 무거운 브라우저/작업
    "subagent": 3.50,   # 브라우저 서브에이전트 1회 (12-09 2회 실측 보정)
}
COSTS_10X = {k: round(v * 1.5, 2) for k, v in COSTS_15X.items()}

def now_kst():
    return datetime.now(KST).isoformat(timespec="seconds")

def load_state():
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"used_pct": 0, "exact_pct": 0.0, "event_15x": True}

def save_state(d):
    d["exact_pct"] = round(min(100.0, max(0.0, float(d.get("exact_pct", d["used_pct"])))), 2)
    d["used_pct"] = int(round(d["exact_pct"]))
    d["remaining_pct"] = 100 - d["used_pct"]
    d["updated_at"] = now_kst()
    STATE_PATH.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return d

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("pct", type=float)
    a = sub.add_parser("add")
    a.add_argument("events", nargs="+")
    sub.add_parser("status")
    args = ap.parse_args()

    d = load_state()
    is_15x = datetime.now(KST).strftime("%Y-%m-%d") <= "2026-12-09"
    d["event_15x"] = is_15x
    costs = COSTS_15X if is_15x else COSTS_10X

    if args.cmd == "calibrate":
        d["exact_pct"] = float(args.pct)
        d["calibrated_at"] = now_kst()
        d = save_state(d)
    elif args.cmd == "add":
        delta = sum(costs.get(e, 0.5) for e in args.events)
        d["exact_pct"] = float(d.get("exact_pct", d["used_pct"])) + delta
        d = save_state(d)
    print(json.dumps({"used_pct": d["used_pct"], "exact_pct": d["exact_pct"], "event_15x": d["event_15x"]}, ensure_ascii=False))

if __name__ == "__main__":
    main()
