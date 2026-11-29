#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""기억 유지보수 실행기 — 🛡 공용 기억 365일 자동 점검의 **시간 조건 분기**가 부르는 한 명령.

별도 예약 액션을 만들지 않고, 30분 회차 안에서 시각 조건에 걸릴 때만 아래 부분작업을 하나씩 부른다
(사용자 지시 2026-11-30 07:52: "야간 기억 정리, 주간 학습 예약 등록도 다 공용 기억 365일 자동 점검에
다 통합해.").

사용:
  python3 external-memory/tools/maintenance.py daily        # 매일 03:30 — 압축·HOT 상한·일관성 검사·스냅샷 정리
  python3 external-memory/tools/maintenance.py weekly       # 매주 일 04:00 — 학습 3줄 → WARM·self-upgrade-log
  python3 external-memory/tools/maintenance.py monthly      # 매월 1일 — 기록 1건 평균 바이트 → metrics
  python3 external-memory/tools/maintenance.py year-end     # 매년 12/31 — 그 해 동결 + md5 → COLD/YEARS.tsv
  python3 external-memory/tools/maintenance.py year-start   # 매년 1/1 — 프로토콜 감사 5항 + 꺼내기 시험
  python3 external-memory/tools/maintenance.py due          # 지금 무엇이 밀렸는지(쓰지 않음)
  python3 external-memory/tools/maintenance.py run --dry-run

종료 코드: 0 정상 / 1 실패 / 3 실패 3회 연속 이상(사용자에게 한 줄 알림)
상태: external-memory/maintenance-state.json · 이력: external-memory/maintenance-runs.jsonl
경계: 기억 파일·로그만 다룬다. 결제·전화·문자·메일 발송·공개 게시·브라우저 사용 없음.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import hot_build

TOOLS = Path(__file__).resolve().parent
ROOT = C.ROOT
SNAP = C.COLD_DIR / ".snapshots"
STATE = C.EM / "maintenance-state.json"
RUNS = C.EM / "maintenance-runs.jsonl"
SELF_LOG = C.NOTES / "self-upgrade-log.md"
DIAG = C.NOTES / "self-diagnosis.md"
SNAP_KEEP_DAYS = 7
ALERT_AFTER = 3
SNAP_NAME = __import__("re").compile(r"^\d{4}-\d{2}-\d{2}T\d{4}$")
WEEKDAY_KO = ("월", "화", "수", "목", "금", "토", "일")
DAILY_DUE_HOURS = 20          # 03:30 회차가 안 열렸으면 20시간 뒤 회차가 밀린 것을 처리한다
SIM_FAIL = ""                  # 시험용: 이 단계를 실패로 위장


# ---------------------------------------------------------------- 도우미
def py(tool: str, *args: str, timeout: int = 180) -> dict:
    cmd = [sys.executable, str(TOOLS / tool), *args]
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)
        code, out, err = p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        code, out, err = 124, "", f"시간 초과 {timeout}s"
    return {"tool": tool, "args": list(args), "code": code, "out": out, "err": err,
            "secs": round(time.perf_counter() - t0, 3)}


def one_line(res: dict) -> str:
    lines = [ln for ln in (res["out"] or res["err"]).splitlines() if ln.strip()]
    return lines[-1][:240] if lines else "(출력 없음)"


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return {"tasks": {}}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def check_json() -> dict:
    """check.py --json 을 돌려 실패 목록까지 한 결과로 만든다."""
    res = py("check.py", "--json")
    try:
        blob = json.loads(res["out"])
        rows = blob.get("rows", [])
        fails = [r for r in rows if not r.get("ok")]
        res["rows"], res["fails"] = rows, fails
        res["code"] = 0 if not fails else 1
        res["out"] = (f"[check] {len(rows) - len(fails)}/{len(rows)} 통과"
                      + ("" if not fails else " — 실패: "
                         + "; ".join(f"{r['check']}({r['detail']})" for r in fails[:4])))
    except ValueError:
        res["rows"], res["fails"] = [], [{"check": "check.py", "detail": "결과 JSON 파싱 실패"}]
        res["code"] = 1
        res["out"] = "[check] 결과 JSON 을 읽지 못함 — " + one_line(res)
    return res


def prune_snapshots(now: datetime, dry_run: bool = False) -> dict:
    """일일 스냅샷은 7일만 보존. YEAR-YYYY(연말 동결)는 지우지 않는다."""
    cutoff = (now - timedelta(days=SNAP_KEEP_DAYS)).replace(tzinfo=None)
    removed, kept = [], []
    if not SNAP.exists():
        return {"removed": removed, "kept": kept}
    for d in sorted(p for p in SNAP.iterdir() if p.is_dir() and SNAP_NAME.match(p.name)):
        try:
            stamp = datetime.strptime(d.name, "%Y-%m-%dT%H%M")
        except ValueError:
            continue
        if stamp < cutoff:
            if not dry_run:
                shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
        else:
            kept.append(d.name)
    return {"removed": removed, "kept": kept}


def record_diag(lines: list[str]) -> None:
    if not lines:
        return
    DIAG.parent.mkdir(parents=True, exist_ok=True)
    with DIAG.open("a", encoding="utf-8") as fh:
        fh.write(f"- {C.ts_iso()} 유지보수 실패: " + "; ".join(lines) + "\n")


# ---------------------------------------------------------------- 분기별 작업
def task_daily(dry: bool) -> list[dict]:
    steps = []
    if SIM_FAIL == "compact":
        steps.append({"step": "compact", "code": 1, "secs": 0.0,
                      "out": "[simulate-fail] compact 단계 위장"})
    else:
        steps.append({"step": "compact", **py("compact.py")})
    steps.append({"step": "hot-check", **py("hot_build.py", "--check")})
    if SIM_FAIL == "check":
        steps.append({"step": "check", "code": 1, "secs": 0.0,
                      "out": "[simulate-fail] check 단계 위장"})
    else:
        steps.append({"step": "check", **check_json()})
    snap = prune_snapshots(C.now_kst(), dry_run=dry)
    steps.append({"step": "snapshot-prune", "code": 0, "secs": 0.0, "out":
                  f"삭제 {len(snap['removed'])}개 · 보존 {len(snap['kept'])}개(7일)"})
    return steps


def task_weekly(dry: bool) -> list[dict]:
    steps = []
    if SIM_FAIL == "learn":
        steps.append({"step": "learn", "code": 1, "secs": 0.0,
                      "out": "[simulate-fail] learn 단계 위장"})
    else:
        steps.append({"step": "learn", **py("compact.py", "--learn")})
    day = C.now_kst().strftime("%Y-%m-%d")
    lines = [e["text"] for e in C.warm_all_entries()
             if e["where"].startswith("notes/self-upgrade-log.md") and e["ts"][:10] == day][-3:]
    steps.append({"step": "log-append", "code": 0 if lines else 1, "secs": 0.0,
                  "out": append_weekly_log(lines, dry=dry)})
    steps.append({"step": "hot-check", **py("hot_build.py", "--check")})
    steps.append({"step": "check", **check_json()})
    return steps


def append_weekly_log(lines: list[str], dry: bool = False) -> str:
    now = C.now_kst()
    head = f"## 주간 학습 {now:%Y-%m-%d} ({WEEKDAY_KO[now.weekday()]}) — 자동 기록(🛡 회차 분기)"
    text = SELF_LOG.read_text(encoding="utf-8") if SELF_LOG.exists() else "# self-upgrade-log\n"
    if head in text:
        return "이미 기록됨(같은 날 재실행)"
    block = ["", head]
    block += [f"- {i}) {t}" for i, t in enumerate(lines[:3], 1)]
    if not lines:
        block.append("- (학습 3줄을 색인에서 찾지 못함 — `compact.py --learn` 출력 확인)")
    block.append("- 되돌리기: 이 블록만 지운다(다른 블록은 건드리지 않는다).")
    if dry:
        return f"[dry-run] {len(lines[:3])}줄 append 예정 — {head}"
    with SELF_LOG.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(block) + "\n")
    return f"{len(lines[:3])}줄을 notes/self-upgrade-log.md 에 append"


def task_monthly(dry: bool) -> list[dict]:
    entries = C.warm_all_entries()
    sizes = [C.nbytes(C.entry_line(e)) for e in entries] or [0]
    avg = sum(sizes) / len(sizes)
    now = C.now_kst()
    since = (now - timedelta(days=30)).strftime("%Y-%m-%dT%H:%M")
    recent = [e for e in entries if e["ts"][:16] >= since]
    per_day = max(0.1, len(recent) / 30.0)
    year = int(avg * per_day * 365)
    row = {"kind": "growth_estimate", "ts": C.ts_iso(), "entries": len(entries),
           "avg_bytes_per_entry": round(avg, 1), "entries_warm": len(entries),
           "records_last_30d": len(recent), "records_per_day": round(per_day, 2),
           "est_bytes_per_year_measured": year,
           "est_bytes_per_year_10day": int(avg * 10 * 365),
           "est_bytes_50y_measured": year * 50, "est_bytes_50y_10day": int(avg * 10 * 365 * 50),
           "hot_bytes": C.nbytes(C.HOT.read_text(encoding="utf-8")) if C.HOT.exists() else 0}
    if not dry:
        with C.METRICS.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return [{"step": "growth-metric", "code": 0, "secs": 0.0,
             "out": f"기록 1건 평균 {avg:.0f}B · 최근 30일 {len(recent)}건({per_day:.2f}/일) · "
                    f"연 {row['est_bytes_per_year_measured']:,}B(실측) · 50년 {row['est_bytes_50y_measured']:,}B"
                    + (" [dry-run]" if dry else " → metrics.jsonl")}]


def task_year_end(dry: bool) -> list[dict]:
    res = py("year_freeze.py", *(["--dry-run"] if dry else []))
    return [{"step": "year-freeze", **res}]


AUDIT_ITEMS = (
    "HOT ≤2,048B·첫 줄 말투 정본",
    "WARM 형식 4종·ID 중복 없음·개인정보 없음",
    "색인→원문 전건 도달",
    "평문 전용(바이너리·압축 전용 없음)·연 단위 분할·YEARS.tsv",
    "겹 ≥3 생존·열쇠 백업 위치 문서",
)


def task_year_start(dry: bool) -> list[dict]:
    """프로토콜 감사 5항 + 장기 꺼내기 시험."""
    steps: list[dict] = []
    chk = check_json()
    rows = {r.get("check", ""): r for r in chk.get("rows", [])}
    hot_ok = any(k.startswith("HOT 존재") and r.get("ok") for k, r in rows.items()) and \
        any(k.startswith("HOT 첫 줄") and r.get("ok") for k, r in rows.items())
    warm_ok = all(any(k.startswith(p) and r.get("ok") for k, r in rows.items())
                  for p in ("WARM ID 중복", "WARM 형식", "WARM 개인정보"))
    ptr_ok = any(k.startswith("색인 → 원문") and r.get("ok") for k, r in rows.items())

    binaries = [str(p.relative_to(ROOT)) for p in (C.EM).rglob("*")
                if p.is_file() and p.suffix.lower() not in
                {".md", ".tsv", ".json", ".jsonl", ".py", ".txt", ".cpython", ".pyc", ""}
                and "__pycache__" not in str(p)]
    years_tsv = (C.COLD_DIR / "YEARS.tsv")
    shards = sorted(C.WARM_DIR.rglob("*.tsv")) if C.WARM_DIR.exists() else []
    year_files = all(__import__("re").match(r"WARM-\d{4}\.tsv$", p.name) for p in shards)
    plain_ok = not binaries and (year_files or not shards) and \
        (years_tsv.exists() or not list(SNAP.glob("YEAR-*")))

    state = load_state()
    layers = 0
    lens = C.ROOT / "scheduled-actions/🛡-공용-기억-365일-자동-점검/state/internet-memory-state.json"
    for src in (lens,):
        try:
            layers = int(json.loads(src.read_text(encoding="utf-8")).get("layers_total", 0))
        except (OSError, ValueError):
            layers = int(state.get("layers_alive", 0))
    keys_doc = (ROOT / "scheduled-actions/🛡-공용-기억-365일-자동-점검/state/internet-memory-keys.json")
    layers_ok = bool(layers) and int(layers) >= 3 and keys_doc.exists()

    audit = [hot_ok, warm_ok, ptr_ok, plain_ok, layers_ok]
    for name, ok in zip(AUDIT_ITEMS, audit):
        steps.append({"step": f"audit:{name[:18]}", "code": 0 if ok else 1, "secs": 0.0,
                      "out": "통과" if ok else "실패"})
    if not plain_ok:
        steps.append({"step": "audit-detail", "code": 1, "secs": 0.0,
                      "out": f"바이너리 {binaries[:3]} · 연단위파일 {year_files} · YEARS.tsv {years_tsv.exists()}"})
    if not layers_ok:
        steps.append({"step": "audit-detail", "code": 1, "secs": 0.0,
                     "out": f"기록된 생존 겹 {layers}개 · 열쇠 파일 {keys_doc.exists()} — 겹 생존은 06:00 하트비트가 실측한다"})
    args = [] if dry else ["--write-history"]
    steps.append({"step": "longterm-test", **py("longterm_test.py", *args)})
    return steps


TASKS = {"daily": task_daily, "weekly": task_weekly, "monthly": task_monthly,
         "year-end": task_year_end, "year-start": task_year_start}


# ---------------------------------------------------------------- 밀린 작업 판정
def due(now: datetime | None = None) -> list[str]:
    now = now or C.now_kst()
    st = load_state().get("tasks", {})
    out = []
    last = st.get("daily", {}).get("last_ok") or st.get("daily", {}).get("last_run")
    if not last or (now - datetime.fromisoformat(last)) > timedelta(hours=DAILY_DUE_HOURS):
        out.append("daily")
    lw = st.get("weekly", {})
    llast = lw.get("last_ok") or lw.get("last_run")
    if not llast or (now - datetime.fromisoformat(llast)) > timedelta(days=7):
        out.append("weekly")
    lm = st.get("monthly", {}).get("last_ok") or st.get("monthly", {}).get("last_run")
    if not lm or datetime.fromisoformat(lm).strftime("%Y-%m") != now.strftime("%Y-%m"):
        out.append("monthly")
    if (now.month, now.day) == (12, 31):
        ly = st.get("year-end", {}).get("last_ok") or ""
        if not ly.startswith(str(now.year)):
            out.append("year-end")
    if (now.month, now.day) == (1, 1):
        ly = st.get("year-start", {}).get("last_ok") or ""
        if not ly.startswith(str(now.year)):
            out.append("year-start")
    return out


# ---------------------------------------------------------------- main
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("task", choices=[*TASKS, "due", "run"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--state", default="", help="시험용: 상태 파일 경로 변경")
    ap.add_argument("--simulate-fail", default="", help="시험용: 이 단계를 실패로 위장")
    args = ap.parse_args(argv[1:])
    global STATE, SIM_FAIL
    if args.state:
        STATE = Path(args.state)
    SIM_FAIL = args.simulate_fail

    now = C.now_kst()
    if args.task == "due":
        pending = due(now)
        print(f"[maintenance] {now:%Y-%m-%d %H:%M} 밀린 작업: {', '.join(pending) if pending else '없음'}")
        for name in pending:
            print(f"  → python3 external-memory/tools/maintenance.py {name}")
        return 0

    if args.task == "run":
        pending = due(now)
        if not pending:
            print("[maintenance] 밀린 작업 없음 — 아무것도 하지 않는다")
            return 0
        if args.dry_run:
            print(f"[dry-run] 수행 예정: {', '.join(pending)}")
            return 0
        rc = 0
        for name in pending:
            rc = max(rc, run_task(name, now, dry=False))
        return rc

    if args.dry_run:
        print(f"[dry-run] {args.task} — 쓰지 않음")
    return run_task(args.task, now, dry=args.dry_run)


def run_task(name: str, now: datetime, dry: bool) -> int:
    steps = TASKS[name](dry)
    ok = all(s.get("code") == 0 for s in steps)
    st = load_state()
    t = st.setdefault("tasks", {}).setdefault(name, {"streak": 0})
    t["last_run"] = now.isoformat(timespec="seconds")
    t["ok"] = ok
    if ok:
        t["last_ok"] = t["last_run"]
        t["streak"] = 0
    else:
        t["streak"] = int(t.get("streak", 0)) + 1
    t["failed_steps"] = [s["step"] for s in steps if s.get("code") != 0]
    t["last_secs"] = round(sum(s.get("secs", 0) for s in steps), 3)
    if not dry:
        save_state(st)
        with RUNS.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": t["last_run"], "task": name, "ok": ok,
                                 "streak": t["streak"], "failed": t["failed_steps"],
                                 "secs": t["last_secs"]}, ensure_ascii=False) + "\n")

    for s in steps:
        print(f" {'OK  ' if s.get('code') == 0 else 'FAIL'} {s['step']:<26s} {s.get('secs', 0):6.2f}s  "
              f"{one_line(s)}")
    streak = t["streak"]
    print(f"[maintenance:{name}] {'정상' if ok else f'실패 {streak}회 연속'} · "
          f"{t['last_secs']}s · 상태 maintenance-state.json")
    if not ok:
        record_diag([f"{name}:{x}" for x in t["failed_steps"]])
    if t["streak"] >= ALERT_AFTER:
        print(f"[maintenance:{name}] 알림 필요: {t['streak']}회 연속 실패 — {t['failed_steps']} "
              f"(이력 maintenance-runs.jsonl)")
        return 3
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
