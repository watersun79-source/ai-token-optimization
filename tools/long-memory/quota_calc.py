#!/usr/bin/env python3
"""실측 기반 일일 사용량 예측/보정 계산기 (1.5배 이벤트·소수점 누적 + 허브 /4ai/usage/report 자동 전송)."""
import argparse, json, re, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
STATE_PATH = Path("/workspace/external-memory/QUOTA_STATE.json")
TOKENS_PATH = Path("/workspace/recovery/4ai-tokens.md")
HUB_USAGE_URL = "https://pickle-fleet-hub.watersun79.workers.dev/4ai/usage/report"

def push_hub_usage(pct, state=None):
    """허브 /4ai/usage/report 로 오늘 사용량 %를 알린다.

    T228(2026-12-20): 같은 사이클에서 같은 %p 는 다시 보내지 않는다. 예전에는 턴마다 불러
    1시간 20회 속도 제한(429)에 걸렸고, 라운드 정수 %p 가 그대로 오를 때만 보내면 충분하다.
    """
    try:
        d = state if isinstance(state, dict) else {}
        prev = d.get("hub_push") if isinstance(d.get("hub_push"), dict) else {}
        if prev.get("pct") == pct and prev.get("cycle") == d.get("cycle_id"):
            return {"pushed": False, "reason": "unchanged", "pct": pct}
        if not TOKENS_PATH.exists():
            return {"pushed": False, "reason": "no_tokens_file"}
        m = re.search(r'"pickle"\s*:\s*"([a-f0-9]+)"', TOKENS_PATH.read_text(encoding="utf-8"))
        if not m:
            return {"pushed": False, "reason": "no_pickle_token"}
        req = urllib.request.Request(
            HUB_USAGE_URL,
            data=json.dumps({"pct": pct}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {m.group(1)}",
                "Content-Type": "application/json",
                "User-Agent": "pickle-quota-calc/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            res = json.loads(resp.read().decode("utf-8"))
        if d:
            d["hub_push"] = {"pct": pct, "cycle": d.get("cycle_id"), "at": now_kst()}
            try:
                STATE_PATH.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except Exception:
                pass
        return {"pushed": True, "stored": res.get("stored"), "pct": res.get("pct")}
    except Exception as e:
        return {"pushed": False, "reason": str(e)[:60]}

# 1.5배 이벤트 기간(~2026-12-09) 기준 실측 단가 (%p)
COSTS_15X = {
    "chat": 0.40,       # 툴 없는 짧은 대화
    "chat_light": 0.50, # 가벼운 대화
    "light": 0.60,      # 가벼운 조회/답변
    "read": 0.35,       # 파일 읽기/검색 1회
    "edit": 0.50,       # 파일 수정 1회
    "shell": 0.60,      # 가벼운 shell/API 1회
    "tool": 0.75,       # 툴 호출 포함 일반 대화 1턴
    "work": 1.00,       # 일반 작업 1턴
    "chat_docs": 1.10,  # 문서 포함 대화
    "docs": 1.20,       # 문서·패치·인계 작업
    "image": 1.60,      # 이미지 첨부 턴 (고해상도 스크린샷 입력 토큰)
    "write": 1.60,      # 큰 파일 전체 작성 (HTML/코드 출력 토큰)
    "browser_task": 1.80, # 브라우저 조작 작업
    "hourly": 1.00,     # 매시 정각 경량 점검 1회 (12:40~18:07 실측 검증)
    "heavy": 3.00,      # 무거운 브라우저/작업
    "subagent": 3.50,   # 브라우저 서브에이전트 1회 (12-09 2회 실측 보정)
}
COSTS_10X = {k: round(v * 1.00, 2) for k, v in COSTS_15X.items()}  # 2026-12-17 실측 보정(1.25→1.00)
COSTS_20X = {k: round(v * 0.90, 2) for k, v in COSTS_15X.items()}  # 2026-12-22 T270 보정(0.75→0.90, 4~5%p 지연 해소)

def now_dt():
    return datetime.now(KST)

def now_kst():
    return now_dt().isoformat(timespec="seconds")

def current_cycle_id():
    return (now_dt() - timedelta(hours=4)).strftime("%Y-%m-%d")

def load_state():
    if STATE_PATH.exists():
        d = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    else:
        d = {"used_pct": 0, "exact_pct": 0.0, "event_15x": True}
    cid = current_cycle_id()
    if d.get("cycle_id") and d["cycle_id"] != cid:
        # 04:00 KST 자동 초기화 반영
        d["exact_pct"] = 0.0
        d["used_pct"] = 0
        d["last_cal_pct"] = 0.0
        d["pred_since_cal"] = 0.0
        d["events_since_cal"] = {}
        d["turns_today"] = 0
        d["calibrated_at"] = now_kst()
    d.setdefault("cycle_id", cid)
    d["cycle_id"] = cid
    d.setdefault("scale", 1.00)
    d.setdefault("cost_mult", {})
    d.setdefault("events_since_cal", {})
    d.setdefault("last_cal_pct", float(d.get("exact_pct", d.get("used_pct", 0))))
    d.setdefault("pred_since_cal", 0.0)
    return d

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
    cid = d["cycle_id"]
    is_15x = cid <= "2026-12-09"
    is_20x = ("2026-12-10" <= cid <= "2026-12-16") or ("2026-12-20" <= cid <= "2026-12-23")
    d["event_15x"] = is_15x
    d["event_20x"] = is_20x
    costs = COSTS_20X if is_20x else (COSTS_15X if is_15x else COSTS_10X)

    if args.cmd == "calibrate":
        actual = float(args.pct)
        pred_delta = float(d.get("pred_since_cal", 0.0))
        last_cal = float(d.get("last_cal_pct", actual))
        ev_map = d.get("events_since_cal") or {}
        if pred_delta >= 0.3 and actual >= last_cal:
            actual_delta = actual - last_cal
            ratio = max(0.50, min(2.50, actual_delta / pred_delta))
            # 소표본 완화(2026-12-19): 예측 누적이 작은 창(12-18 14:46 calibrate 44 — 직전 보정 68분 뒤,
            # 예측 1.02%p 대 실제 +3%p)에서는 기록 안 된 대화 턴이 끼어 비율이 2.5 로 튀어 hourly 배율이
            # 1.9배로 부풀었다. 누적 6%p 이상이면 그대로, 그보다 작으면 표본 크기에 비례해서만 반영한다.
            ratio = 1.0 + (ratio - 1.0) * min(1.0, pred_delta / 6.0)
            cm = d.setdefault("cost_mult", {})
            if ev_map:
                total_w = sum(ev_map.values()) or 1.0
                for k, w in ev_map.items():
                    share = min(1.0, w / total_w)
                    old_m = float(cm.get(k, 1.0))
                    # 해당 작업이 차지한 비중만큼만 개별 단가 배율을 학습
                    target_m = old_m * ratio
                    new_m = old_m * (1.0 - 0.60 * share) + target_m * (0.60 * share)
                    cm[k] = round(max(0.40, min(3.00, new_m)), 3)
                d["scale"] = 1.0
            else:
                old_scale = float(d.get("scale", 1.00))
                d["scale"] = round(max(0.75, min(2.00, old_scale * 0.50 + ratio * 0.50)), 3)
        d["exact_pct"] = actual
        d["last_cal_pct"] = actual
        d["pred_since_cal"] = 0.0
        d["events_since_cal"] = {}
        d["calibrated_at"] = now_kst()
        d = save_state(d)
        hub = push_hub_usage(d["used_pct"], d)
    elif args.cmd == "add":
        scale = float(d.get("scale", 1.00))
        cm = d.setdefault("cost_mult", {})
        ev_map = d.setdefault("events_since_cal", {})
        turns = int(d.get("turns_today", 0)) + 1
        d["turns_today"] = turns
        # 대화가 길어질수록(턴 누적) 입력 토큰 증가분 반영 (감시 턴 누적 과대 반영 방지: 최대 +25%)
        ctx_factor = 1.0 + min(0.25, turns * 0.004)
        raw_delta = 0.0
        for e in args.events:
            name = e.split(":", 1)[0] if ":" in e and e.split(":", 1)[1].isdigit() else e
            mult = float(cm.get(name, 1.0))
            if ":" in e and e.split(":", 1)[1].isdigit():
                _, cnt = e.split(":", 1)
                base = costs.get(name, 0.5)
                part = (base + max(0, int(cnt) - 1) * round(costs.get("read", 0.3), 2)) * mult
            else:
                part = costs.get(name, 0.5) * mult
            part_ctx = round(part * ctx_factor, 3)
            raw_delta += part_ctx
            ev_map[name] = round(float(ev_map.get(name, 0.0)) + part_ctx, 3)
        raw_delta = round(raw_delta, 3)
        delta = round(raw_delta * scale, 2)
        d["exact_pct"] = float(d.get("exact_pct", d["used_pct"])) + delta
        d["pred_since_cal"] = round(float(d.get("pred_since_cal", 0.0)) + raw_delta, 2)
        d = save_state(d)
        hub = push_hub_usage(d["used_pct"], d)
    else:
        hub = None
    out = {"used_pct": d["used_pct"], "exact_pct": d["exact_pct"], "scale": d.get("scale", 1.10), "event_15x": d["event_15x"]}
    if hub is not None:
        out["hub"] = hub
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
