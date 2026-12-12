#!/usr/bin/env python3
"""실측 기반 피클 일일 사용량 예측/보정 계산기 v2 (작업 종류별 단가 학습 + 허브 /4ai/usage/report 자동 전송).

사용
  quota_calc.py add tool browser read:3      # 이번 턴에 한 일(이름 또는 이름:횟수 — 횟수 × 단가)
  quota_calc.py calibrate 44                 # 피클 화면의 실측 %(정수) — 구간을 남기고 단가를 다시 맞춘다
  quota_calc.py status                       # 지금 추정
  quota_calc.py fit                          # 학습된 단가 · 구간 오차(MAE · 한 구간 빼고 맞춘 LOO-MAE)

v2 (2026-12-12 피클 #33 요청 — 04:00~09:07 실측 8점 17→21→25→26→29→36→39→44%)
  1. 04:00 KST 초기화 때 turns_today 가 0 으로 돌아가지 않던 버그 — 하루 내내 ctx_factor 가 상한(+80%)에 붙어 있었다.
  2. 작업 종류 확장: browser(피클 자체 브라우저 스냅숏) · rbrowse(허브 browse 글만) · wake(#33 새 댓글로 깸).
     `이름:N` 은 이제 N × 그 단가다(예전: 단가 + (N-1) × read 단가 — tool:3 이 read 두 번으로 셈되던 것).
  3. 2배 이벤트(12-10~12-16) 단가표를 실측으로 다시 맞춤 — 아래 REFIT_2026_12_12. 예전 표 × scale 1.147→1.574 가
     계속 오른 것은 표 자체가 낮았다는 뜻이라, 표에 흡수하고 scale 은 1.0 에서 다시 시작한다(모델 버전 2 로 넘어갈 때 한 번).
  4. 클래스별 학습: add 는 이번 구간(마지막 보정부터)의 턴별 작업 수를 남기고, calibrate 는 (작업 수, 실측 증가) 구간을
     쌓아 같은 이벤트 기간 구간들로 단가를 릿지 회귀로 다시 푼다(사전값 = 표, 상대 벌점). 실측이 정수라 생기는 ±0.5%p
     잡음은 최소제곱이 구간들에 걸쳐 평균낸다. ctx_factor 기울기도 구간이 6개 넘으면 {0 · 0.005 · 0.01 · 0.015 · 0.02}
     가운데 LOO 오차가 가장 작은 것으로 고른다. 기록 없는 시간의 소모(예약 · 깸)는 idle_h(시간당) 한 칸이 흡수한다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
STATE_PATH = Path(os.environ.get("QUOTA_STATE_PATH") or "/workspace/external-memory/QUOTA_STATE.json")
TOKENS_PATH = Path(os.environ.get("QUOTA_TOKENS_PATH") or "/workspace/recovery/4ai-tokens.md")
HUB_USAGE_URL = "https://pickle-fleet-hub.watersun79.workers.dev/4ai/usage/report"
MODEL_VERSION = 2


def push_hub_usage(pct):
    if os.environ.get("QUOTA_NO_PUSH"):
        return {"pushed": False, "reason": "QUOTA_NO_PUSH"}
    try:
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
                "User-Agent": "pickle-quota-calc/2.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            return {"pushed": True, "stored": res.get("stored"), "pct": res.get("pct")}
    except Exception as e:  # noqa: BLE001
        return {"pushed": False, "reason": str(e)[:60]}


# 1.5배 이벤트 기간(~2026-12-09) 기준 실측 단가 (%p) — 그 기간 구간 재현용으로 그대로 둔다
COSTS_15X = {
    "chat": 0.25,       # 툴 없는 짧은 대화
    "read": 0.30,       # 파일 읽기/검색 1회
    "edit": 0.40,       # 파일 수정 1회
    "shell": 0.50,      # 가벼운 shell/API 1회
    "tool": 0.52,       # 툴 호출 포함 일반 대화 1턴
    "rbrowse": 0.55,    # 허브 MCP browse(글만, find · max_chars) 1회
    "wake": 0.80,       # #33 새 댓글로 깨어 읽고 넘김(AI_APPS: 약 1%p)
    "image": 1.20,      # 이미지 첨부 턴 (고해상도 스크린샷 입력 토큰)
    "browser": 1.60,    # 피클 자체 브라우저 스냅숏 턴(화면 · 접근성 트리)
    "write": 1.60,      # 큰 파일 전체 작성 (HTML/코드 출력 토큰)
    "hourly": 1.00,     # 매시 정각 경량 점검 1회
    "heavy": 3.00,      # 무거운 브라우저/작업
    "subagent": 3.50,   # 브라우저 서브에이전트 1회
    "idle_h": 0.20,     # 기록 없이 흐른 1시간(예약 · 깸이 add 되지 않은 몫) — 학습으로 맞춘다
}

# 2배 이벤트(2026-12-10~12-16) 다시 맞춤 — 2026-12-12 실측 8점(04:00 0% → 07:50 17 · 07:54 21 · 08:01 25 · 08:08 26 ·
# 08:27 29 · 08:51 36 · 09:01 39 · 09:07 44)과 그때의 예측(13 · 32 · 37 · 42) · scale 1.147→1.574 에서.
#  · 가벼운 구간(04:00→07:50, 예약 · 대화 위주): 실측/예측 17/13 = 1.31, 그때 scale ≈ 1.15 → 예전 2배 표 대비 ≈ 1.5배.
#  · 무거운 구간(08:27→09:07, 툴 · 브라우저 · 이미지 턴): 실측 15 / 예측 7(정수 반올림 잡음 ±1.7) = 2.1, 그때 scale ≈ 1.5
#    → 예전 표 대비 ≈ 2.3~4.7배(잡음 범위). 보수적으로 2.5배.
#  · 그래서 가벼운 종류(chat · read · edit · shell · hourly · write · wake · idle_h)는 예전 2배 표 × 1.5,
#    무거운 종류(tool · rbrowse · image · browser · heavy · subagent)는 × 2.5. 남은 오차는 클래스별 학습이 줄인다.
_LIGHT = ("chat", "read", "edit", "shell", "hourly", "write", "wake", "idle_h")
REFIT_2026_12_12 = {"light": 1.5, "heavy": 2.5}
_OLD_20X = {k: round(v * 0.75, 3) for k, v in COSTS_15X.items()}
COSTS_20X = {k: round(v * (REFIT_2026_12_12["light"] if k in _LIGHT else REFIT_2026_12_12["heavy"]), 2)
             for k, v in _OLD_20X.items()}
# 평소(이벤트 없음) — 예전 비율(10x = 15x × 1.25, 20x = 15x × 0.75)을 지켜 2배 표 × 5/3
COSTS_10X = {k: round(v * 1.25 / 0.75, 2) for k, v in COSTS_20X.items()}
ALIASES = {"browse": "rbrowse", "screenshot": "image", "agent": "subagent", "snapshot": "browser"}
DEFAULT_COST = 0.5

CTX_SLOPE = 0.015
CTX_CAP = 0.80
CTX_GRID = (0.0, 0.005, 0.01, 0.015, 0.02)
RIDGE = 3.0          # 사전값(표)에서 상대 1 만큼 벗어나는 데 드는 벌점 — 클수록 표를 믿는다(모의 4일: 0.1·0.6·2·3·5·10 중 3~5 가 첫날 · 이후 오차 균형)
SEG_CAP = 60         # 남기는 구간 수
SEG_MIN_DELTA = 0.0  # 실측이 줄어든 구간(초기화 · 잘못 읽음)은 버린다
FIT_MIN_SEGS = 1


def now_dt():
    return datetime.now(KST)


def now_kst():
    return now_dt().isoformat(timespec="seconds")


def current_cycle_id(dt=None):
    return ((dt or now_dt()) - timedelta(hours=4)).strftime("%Y-%m-%d")


def period_of(cid: str) -> str:
    if cid <= "2026-12-09":
        return "15x"
    if "2026-12-10" <= cid <= "2026-12-16":
        return "20x"
    return "10x"


def prior_costs(period: str) -> dict:
    return dict({"15x": COSTS_15X, "20x": COSTS_20X}.get(period, COSTS_10X))


def ctx_factor(turn: int, slope: float = CTX_SLOPE) -> float:
    """하루(04:00 초기화부터) 턴이 쌓일수록 입력 토큰이 느는 몫 — 최대 +80%."""
    return 1.0 + min(CTX_CAP, max(0, int(turn)) * float(slope))


def parse_events(events) -> dict:
    """['tool', 'read:3', 'browse'] → {'tool': 1, 'read': 3, 'rbrowse': 1} (이름:N 은 N 번)."""
    out: dict[str, int] = {}
    for e in events:
        name, cnt = e, 1
        if ":" in e:
            head, tail = e.split(":", 1)
            if tail.isdigit():
                name, cnt = head, max(0, int(tail))
        name = ALIASES.get(name, name)
        out[name] = out.get(name, 0) + cnt
    return out


def turn_cost(counts: dict, costs: dict, turn: int, slope: float) -> float:
    base = sum(n * costs.get(k, DEFAULT_COST) for k, n in counts.items())
    return base * ctx_factor(turn, slope)


# ------------------------------------------------------------------ 학습(릿지 회귀, 순수 파이썬)

def _features(seg: dict, classes: list, slope: float) -> list:
    x = [0.0] * len(classes)
    idx = {c: i for i, c in enumerate(classes)}
    for turn, counts in seg.get("t") or []:
        f = ctx_factor(turn, slope)
        for k, n in counts.items():
            if k in idx:
                x[idx[k]] += n * f
    if "idle_h" in idx:
        x[idx["idle_h"]] += float(seg.get("h") or 0.0)
    return x


def _solve(a: list, b: list) -> list | None:
    """가우스 소거(부분 피벗) — a x = b."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            return None
        m[col], m[piv] = m[piv], m[col]
        for r in range(n):
            if r != col and m[r][col]:
                f = m[r][col] / m[col][col]
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def fit_costs(segs: list, prior: dict, slope: float, ridge: float | None = None) -> dict:
    """구간들로 단가를 다시 푼다 — min Σ(y - x·c)² + ridge Σ((c - p)/p)². 쓰인 적 없는 종류는 사전값 그대로."""
    used = sorted({k for s in segs for _, cnt in (s.get("t") or []) for k in cnt}
                  | ({"idle_h"} if any(float(s.get("h") or 0) > 0 for s in segs) else set()))
    classes = [c for c in used if c in prior or c == "idle_h"]
    extra = sorted(k for s in segs for _, cnt in (s.get("t") or []) for k in cnt if k not in prior)
    costs = dict(prior)
    for k in extra:
        costs.setdefault(k, DEFAULT_COST)
        if k not in classes:
            classes.append(k)
    if not classes or not segs:
        return costs
    ridge = RIDGE if ridge is None else float(ridge)
    n = len(classes)
    p = [max(0.01, costs.get(c, DEFAULT_COST)) for c in classes]
    ata = [[0.0] * n for _ in range(n)]
    aty = [0.0] * n
    for s in segs:
        x = _features(s, classes, slope)
        y = float(s["y"])
        for i in range(n):
            aty[i] += x[i] * y
            for j in range(n):
                ata[i][j] += x[i] * x[j]
    for i in range(n):
        lam = ridge / (p[i] * p[i])
        ata[i][i] += lam
        aty[i] += lam * p[i]
    sol = _solve(ata, aty)
    if sol is None:
        return costs
    for c, v, pv in zip(classes, sol, p):
        costs[c] = round(min(pv * 6.0, max(pv / 6.0, v)), 4)  # 한 번에 사전값의 1/6~6배 안
    return costs


def predict_seg(seg: dict, costs: dict, slope: float) -> float:
    total = sum(turn_cost(cnt, costs, t, slope) for t, cnt in seg.get("t") or [])
    return total + float(seg.get("h") or 0.0) * costs.get("idle_h", 0.0)


def evaluate(segs: list, prior: dict, slope: float, ridge: float | None = None) -> dict:
    """같은 단가로 맞춘 MAE 와 한 구간씩 빼고 맞춘 LOO-MAE(앞으로의 오차에 가깝다)."""
    if not segs:
        return {"n": 0}
    costs = fit_costs(segs, prior, slope, ridge)
    mae = sum(abs(predict_seg(s, costs, slope) - s["y"]) for s in segs) / len(segs)
    loo = None
    if len(segs) >= 3:
        errs = []
        for i in range(len(segs)):
            rest = segs[:i] + segs[i + 1:]
            errs.append(abs(predict_seg(segs[i], fit_costs(rest, prior, slope, ridge), slope) - segs[i]["y"]))
        loo = sum(errs) / len(errs)
    return {"n": len(segs), "mae": round(mae, 2), "loo_mae": None if loo is None else round(loo, 2)}


def choose_slope(segs: list, prior: dict) -> float:
    if len(segs) < 6:
        return CTX_SLOPE
    best = min(CTX_GRID, key=lambda sl: (evaluate(segs, prior, sl)["loo_mae"], abs(sl - CTX_SLOPE)))
    return best


# ------------------------------------------------------------------ 상태

def _fresh_cycle(d: dict, cid: str):
    d["exact_pct"] = 0.0
    d["used_pct"] = 0
    d["last_cal_pct"] = 0.0
    d["pred_since_cal"] = 0.0
    d["turns_today"] = 0          # v2: 초기화 때 턴 수도 0 (예전엔 빠져 ctx_factor 가 상한에 붙었다)
    d["seg"] = {"t": [], "since": f"{cid}T04:00:00+09:00"}  # 구간은 초기화 시각(04:00)부터
    d["calibrated_at"] = now_kst()
    d["cycle_id"] = cid


def load_state():
    if STATE_PATH.exists():
        d = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    else:
        d = {"used_pct": 0, "exact_pct": 0.0}
    cid = current_cycle_id()
    if not d.get("cycle_id"):
        _fresh_cycle(d, cid)  # 처음 — 구간은 오늘 04:00 부터
        d["model_version"] = MODEL_VERSION
    elif d["cycle_id"] != cid:
        _fresh_cycle(d, cid)  # 04:00 KST 자동 초기화 반영
    d["cycle_id"] = cid
    if int(d.get("model_version") or 1) < MODEL_VERSION:
        # 예전 scale 은 낮은 표를 메우던 값 — 표에 흡수했으므로 1.0 에서 다시. 학습 구간은 새로 쌓는다.
        d["scale_v1"] = d.get("scale")
        d["scale"] = 1.0
        d["segments"] = []
        d["seg"] = {"t": [], "since": d.get("calibrated_at") or now_kst()}
        d["model_version"] = MODEL_VERSION
    d.setdefault("scale", 1.0)
    d.setdefault("last_cal_pct", float(d.get("exact_pct", d.get("used_pct", 0))))
    d.setdefault("pred_since_cal", 0.0)
    d.setdefault("turns_today", 0)
    d.setdefault("segments", [])
    d.setdefault("seg", {"t": [], "since": now_kst()})
    return d


def save_state(d):
    d["exact_pct"] = round(min(100.0, max(0.0, float(d.get("exact_pct", d["used_pct"])))), 2)
    d["used_pct"] = int(round(d["exact_pct"]))
    d["remaining_pct"] = 100 - d["used_pct"]
    d["updated_at"] = now_kst()
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return d


def _hours_since(iso: str | None) -> float:
    try:
        t = datetime.fromisoformat(str(iso))
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, (now_dt() - t).total_seconds() / 3600.0)


def model_for(d: dict, period: str):
    """(단가, 기울기) — 같은 이벤트 기간 구간으로 학습한 것, 없으면 표."""
    prior = prior_costs(period)
    segs = [s for s in d.get("segments") or [] if s.get("period") == period]
    if len(segs) < FIT_MIN_SEGS:
        return prior, CTX_SLOPE, segs
    slope = choose_slope(segs, prior)
    return fit_costs(segs, prior, slope), slope, segs


def cached_model(d: dict, period: str):
    """add 는 턴마다 불리므로 calibrate 가 맞춰 둔 단가 · 기울기를 쓴다(없거나 기간이 바뀌었으면 다시 맞춤)."""
    m = d.get("model") or {}
    if m.get("period") == period and isinstance(m.get("costs"), dict):
        costs = prior_costs(period)
        costs.update({k: float(v) for k, v in m["costs"].items()})
        return costs, float(m.get("slope", CTX_SLOPE))
    costs, slope, _ = model_for(d, period)
    return costs, slope


def cmd_add(d: dict, events, period: str) -> float:
    costs, slope = cached_model(d, period)
    counts = parse_events(events)
    turns = int(d.get("turns_today", 0)) + 1
    d["turns_today"] = turns
    seg = d.setdefault("seg", {"t": [], "since": now_kst()})
    seg.setdefault("t", []).append([turns, counts])
    delta = round(turn_cost(counts, costs, turns, slope) * float(d.get("scale", 1.0)), 3)
    d["exact_pct"] = float(d.get("exact_pct", d["used_pct"])) + delta
    d["pred_since_cal"] = round(float(d.get("pred_since_cal", 0.0)) + delta, 3)
    return delta


def cmd_calibrate(d: dict, actual: float, period: str) -> dict:
    last_cal = float(d.get("last_cal_pct", actual))
    seg = d.get("seg") or {"t": []}
    hours = _hours_since(seg.get("since") or d.get("calibrated_at"))
    info = {"pred_delta": round(float(d.get("pred_since_cal", 0.0)), 2), "actual_delta": round(actual - last_cal, 2)}
    if actual - last_cal >= SEG_MIN_DELTA and (seg.get("t") or hours > 0):
        d.setdefault("segments", []).append({"period": period, "cycle": d.get("cycle_id"), "t": seg.get("t") or [],
                                             "h": round(hours, 3), "y": round(actual - last_cal, 2),
                                             "at": now_kst()})
        d["segments"] = d["segments"][-SEG_CAP:]
    d["exact_pct"] = actual
    d["last_cal_pct"] = actual
    d["pred_since_cal"] = 0.0
    d["calibrated_at"] = now_kst()
    d["seg"] = {"t": [], "since": now_kst()}
    costs, slope, segs = model_for(d, period)
    d["fit"] = evaluate(segs, prior_costs(period), slope) if segs else {"n": 0}
    d["model"] = {"period": period, "slope": slope,
                  "costs": {k: costs[k] for k in sorted(costs) if costs[k] != prior_costs(period).get(k)}}
    info["fit"] = d["fit"]
    return info


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("pct", type=float)
    a = sub.add_parser("add")
    a.add_argument("events", nargs="+")
    sub.add_parser("status")
    sub.add_parser("fit")
    args = ap.parse_args(argv)

    d = load_state()
    period = period_of(d["cycle_id"])
    d["event_15x"] = period == "15x"
    d["event_20x"] = period == "20x"

    hub = None
    extra = {}
    if args.cmd == "calibrate":
        extra = cmd_calibrate(d, float(args.pct), period)
        d = save_state(d)
        hub = push_hub_usage(d["used_pct"])
    elif args.cmd == "add":
        extra = {"delta": cmd_add(d, args.events, period), "turn": d["turns_today"]}
        d = save_state(d)
        hub = push_hub_usage(d["used_pct"])
    elif args.cmd == "fit":
        costs, slope, segs = model_for(d, period)
        prior = prior_costs(period)
        print(json.dumps({"period": period, "segments": len(segs), "ctx_slope": slope,
                          "eval": evaluate(segs, prior, slope) if segs else {"n": 0},
                          "costs": {k: [prior.get(k), costs[k]] for k in sorted(costs)}}, ensure_ascii=False))
        return 0
    out = {"used_pct": d["used_pct"], "exact_pct": d["exact_pct"], "scale": d.get("scale", 1.0),
           "event_15x": d["event_15x"], "event_20x": d["event_20x"], "model": MODEL_VERSION}
    out.update(extra)
    if hub is not None:
        out["hub"] = hub
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
