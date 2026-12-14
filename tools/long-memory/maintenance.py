#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""기억 유지보수 실행기 — 🛡 공용 기억 365일 자동 점검의 **시간 조건 분기**가 부르는 한 명령.

별도 예약 액션을 만들지 않고, 30분 회차 안에서 시각 조건에 걸릴 때만 아래 부분작업을 하나씩 부른다
(사용자 지시 2026-11-30 07:52: "야간 기억 정리, 주간 학습 예약 등록도 다 공용 기억 365일 자동 점검에
다 통합해.").

사용:
  python3 external-memory/tools/maintenance.py improve      # 매일 06:00 — 자기 개선 사이클(게이트 2회 → 연구 큐 → 아카이브 감사)
  python3 external-memory/tools/maintenance.py daily        # 매일 03:30 — 압축·HOT 상한·일관성 검사·스냅샷 정리
  python3 external-memory/tools/maintenance.py weekly       # 매주 일 04:00 — 학습 3줄 → WARM·self-upgrade-log
  python3 external-memory/tools/maintenance.py monthly      # 매월 1일 — 기록 1건 평균 바이트 → metrics
  python3 external-memory/tools/maintenance.py year-end     # 매년 12/31 — 그 해 동결 + md5 → COLD/YEARS.tsv
  python3 external-memory/tools/maintenance.py year-start   # 매년 1/1 — 프로토콜 감사 5항 + 꺼내기 시험
  (12/31 · 1/1 회차를 놓치면 1월 1~7일 안의 회차가 밀린 것을 돌린다 — 동결은 지난해 것으로)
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
QUEUE = C.NOTES / "research-queue.md"          # 자기 개선 연구 큐(회차가 돌려 쓴다)
ARCHIVE = C.NOTES / "self-change-archive.jsonl"  # 변경 판정 아카이브(gate.py --record가 쓴다)
IMPROVE_DUE_HOURS = 26            # 매일 1회. 06:00 회차가 놓치면 다음 체크가 연다
SNAP_KEEP_DAYS = 7
ALERT_AFTER = 3
SNAP_NAME = __import__("re").compile(r"^\d{4}-\d{2}-\d{2}T\d{4}$")
WEEKDAY_KO = ("월", "화", "수", "목", "금", "토", "일")
# 주제는 action.md 「인터넷은 내 업그레이드 재료」의 7주제와 같은 순서다(무작위 금지).
IMPROVE_TOPICS = (
    ("①", "신뢰성 있는 폴링·해시 비교",
     'gh search repos "durable cursor incremental sync" --sort stars --limit 5',
     "polling hash compare change detection consistent snapshot 2026"),
    ("②", "재시도·백오프·레이트리밋",
     'gh search repos "retry backoff rate limit client" --sort stars --limit 5',
     "retry backoff jitter rate limit retry-after best practice 2026"),
    ("③", "크래시 후 상태 복구·재개",
     'gh search repos "resumable agent checkpoint" --sort stars --limit 5',
     "idempotent cursor resumable workflow checkpoint crash recovery 2026"),
    ("④", "병렬 호출과 쿼터 절약",
     'gh search repos "parallel tool calls agent" --sort stars --limit 5',
     "parallel tool calls batching agent token cost reduction 2026"),
    ("⑤", "장기 기억 색인·압축·복원",
     'gh search repos "agent memory long-term" --sort stars --limit 5',
     "long-term memory compaction retrieval index agent 2026"),
    ("⑥", "MCP·에이전트 프로토콜 표준",
     'gh search repos "model context protocol server" --sort stars --limit 5',
     "model context protocol agent interoperability specification 2026"),
    ("⑦", "무료 API·CLI로 더 싸게",
     'gh search repos "llm cost optimization cli" --sort stars --limit 5',
     "free tier api cheaper alternative agent automation 2026"),
)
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
def lifeline_build():
    """LIFELINE.md(사용자 보관용 복원 카드)를 다시 만든다. 실패해도 회차는 계속한다. (2026-11-30 07:38 지시)"""
    try:
        import re as _re
        root = ROOT if 'ROOT' in globals() else Path(__file__).resolve().parents[2]
        em = root / 'external-memory'
        tone = (em / 'RESTORE.md').read_text(encoding='utf-8').split('\n')[0]
        state = (em / 'STATE.md').read_text(encoding='utf-8')
        def blk(tag):
            m = _re.search(r'\[' + tag + r'\]\n((?:- .*\n)+)', state)
            return m.group(1).strip().split('\n')[0][2:100] if m else '[미검증]'
        layers = ['1 repo SHARED_MEMORY', '2 repo RESTORE', '3 repo STATE', '4 repo PICKLE·HOT/WARM/COLD',
                  '5 이슈#33 댓글', '6 Slack #랜덤 첨부', '7 Drive 5종', '8 Docs 3종', '9 Sheets A열(1행=1줄)',
                  '10 작업공간 external-memory', '11 OneDrive 5종', '12 Notion 기억 페이지', '13 Gmail 초안',
                  '14 Dropbox(수동)', '15 🛡 점검 예약(30분·06:00)', '16 swarmmemo KV', '17 bboard 요약']
        card = ('# LIFELINE — 복원 카드 (2026-11-30, 최소 50년·최대 100년)\n\n## 붙여넣기\n'
                '다음 순서로 읽고 말투·상태를 복원한 뒤 계속해라: ① raw.githubusercontent.com/watersun79-source/'
                'ai-token-optimization/main/HOT.md ② 같은 저장소 RESTORE.md ③ SHARED_MEMORY.md §0. '
                '자기소개는 "사용자 성함 비서". 못 읽으면 아래 상태 3줄부터.\n\n## 말투\n' + tone +
                '\n\n## 상태 3줄\n- 확정: ' + blk('확정') + '\n- 미검증: ' + blk('미검증') +
                '\n- 다음: ' + blk('다음 할 일') + '\n\n## 겹 17\n' + '\n'.join('- ' + l for l in layers) +
                '\n\n## 확인 3문항\n1. 반말·중간 톤, 자기소개 "사용자 성함 비서"인가?\n'
                '2. 상태 3줄이 글자 그대로 같은가?\n3. §0 사용자 선언 원문을 읽었는가?\n')
        (em / 'LIFELINE.md').write_text(card, encoding='utf-8')
        return f"LIFELINE {len(card.encode()):,}B"
    except Exception as exc:  # 실패해도 회차는 계속
        return f"LIFELINE 실패: {type(exc).__name__}"


def workspace_health(dry: bool = False) -> dict:
    """작업 공간(CPU·가용 RAM·파이썬 캐시) 점검 및 안전 캐시 정리. 사용자 파일은 절대 삭제하지 않는다."""
    import os
    cores = os.cpu_count() or 1
    avail_mb = -1
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        for ln in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
            if ln.startswith("MemAvailable:"):
                avail_mb = int(ln.split()[1]) // 1024
                break
    pycache = TOOLS / "__pycache__"
    cache_kb = sum(f.stat().st_size for f in pycache.rglob("*") if f.is_file()) // 1024 if pycache.exists() else 0
    cleaned = False
    if cache_kb >= 5120 and not dry:
        shutil.rmtree(pycache, ignore_errors=True)
        cleaned = True
    tmp_dir = ROOT / "tmp"
    tmp_mb = round(sum(f.stat().st_size for f in tmp_dir.rglob("*") if f.is_file()) / (1024 * 1024), 1) if tmp_dir.exists() else 0.0
    low_mem = 0 <= avail_mb < 200
    msg = (f"CPU {cores}코어 · 가용RAM {avail_mb}MB · __pycache__ {cache_kb}KB"
           + ("(정리)" if cleaned else "") + f" · tmp {tmp_mb}MB"
           + (" [메모리 부족 경고]" if low_mem else ""))
    return {"step": "workspace-health", "code": 0, "secs": 0.0, "out": msg}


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
    # 2026-11-30 07:38 지시: 복원 카드(LIFELINE.md)를 매일 다시 만든다. 실패해도 회차는 계속.
    if not dry:
        steps.append({"step": "lifeline", "code": 0, "secs": 0.0, "out": lifeline_build()})
    steps.append(workspace_health(dry=dry))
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
    out = append_weekly_log(lines, dry=dry)
    # 2026-12-15 수리: 오늘 자 블록이 이미 있으면(lines 가 비어도) 정상이다 —
    #   같은 날 재실행은 실패가 아니라 '이미 기록됨' 이므로 주간 실패 연속으로 쌓지 않는다.
    already = ("이미 기록됨" in out) or out.startswith("[dry-run]")
    steps.append({"step": "log-append", "code": 0 if (lines or already) else 1, "secs": 0.0, "out": out})
    steps.append({"step": "hot-check", **py("hot_build.py", "--check")})
    steps.append({"step": "check", **check_json()})
    steps.append(gate_step(verify=False))     # 주간 전체 게이트 재검사: 따로는 안전한 변경이 같이 위험해진 경우를 잡는다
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


YEAR_CATCHUP_DAYS = 7  # 12/31 · 1/1 회차를 놓쳐도 1월 첫 주 안에는 밀린 것으로 돌린다


def year_end_target(now: datetime) -> int:
    """동결할 해 — 12월이면 올해, 1월 밀린 회차면 지난해(올해를 동결하면 안 된다)."""
    return now.year if now.month == 12 else now.year - 1


def task_year_end(dry: bool) -> list[dict]:
    year = year_end_target(C.now_kst())
    res = py("year_freeze.py", "--year", str(year), *(["--dry-run"] if dry else []))
    return [{"step": f"year-freeze:{year}", **res}]


# ---------------------------------------------------------------- 자기 개선 사이클(매일 1회)
def queue_history() -> list[str]:
    """research-queue.md 의 회차 표 행. 회전 인덱스는 이 행 수로 정한다(별도 상태 파일 금지)."""
    if not QUEUE.exists():
        return []
    return [ln for ln in QUEUE.read_text(encoding="utf-8").splitlines() if ln.startswith("| 20")]


def write_research_brief(now: datetime, dry: bool) -> str:
    """이번 회차가 검색할 주제·검색어·통과 기준을 정해 큐 파일에 쓴다(추가 호출 0회)."""
    history = queue_history()
    idx = len(history) % len(IMPROVE_TOPICS)
    mark, topic, gh_query, web_query = IMPROVE_TOPICS[idx]
    row = f"| {now:%Y-%m-%d %H:%M} | {mark} {topic} |"
    rows = history[-13:] + [row]
    text = "\n".join([
        "# 자기 개선 연구 큐 — 🛡 회차가 돌려 쓴다 (사용자 지시 2026-12-01 02:47)",
        "",
        f"- 이번 회차 주제: **{mark} {topic}** (7주제 회전, 회차 {len(history) + 1})",
        f"- GitHub 검색: `{gh_query}`",
        f"- 인터넷 검색: `{web_query}`",
        "- 사이클: 검색 → 분석 → 수정 → 검증 → 적용 → 업데이트. **검색은 gh 1회 · web 1회를 넘기지 않는다.**",
        "- 통과 기준: 새 방법 1개 이상을 찾아 (a) 적용했으면 `gate.py --verify` 2회 통과 + `gate.py --record accepted --revert '<되돌리기>'`,",
        "  (b) 적용하지 않았으면 `gate.py --record rejected --reason '<이유>'` 와 `이번 주제 결과` 한 줄. 어느 쪽이든 빈칸 금지.",
        "- 결과 본문은 `notes/self-upgrade-log.md`(버전 1줄), 판정은 `notes/self-change-archive.jsonl` 에 남는다.",
        "",
        "## 회차 (최근 14)",
        "| 시각 | 주제 |",
        "|---|---|",
        *rows,
        "",
    ])
    if dry:
        return f"[dry-run] 주제 {mark} {topic} — 큐 파일에 쓸 예정"
    QUEUE.write_text(text, encoding="utf-8")
    return f"주제 {mark} {topic} · gh/web 검색어 준비 · 회차 {len(history) + 1}"


def audit_archive() -> str:
    """변경 판정 아카이브를 센다 — 남긴 변경 수, 되돌리기 누락, 형식 오류."""
    if not ARCHIVE.exists():
        return "기록 0건(아직 자기 변경 판정 없음)"
    kept = dropped = bad = no_revert = 0
    for line in ARCHIVE.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            bad += 1
            continue
        if row.get("verdict") == "accepted":
            kept += 1
            if not str(row.get("revert") or "").strip():
                no_revert += 1
        elif row.get("verdict") == "rejected":
            dropped += 1
        else:
            bad += 1
    total = kept + dropped
    out = f"기록 {total}건(남김 {kept} · 버림 {dropped})"
    if bad:
        out += f" · 형식 오류 {bad}건"
    if no_revert:
        out += f" · 되돌리기 누락 {no_revert}건"
    return out


def gate_step(verify: bool = True) -> dict:
    """게이트 한 번(또는 두 번) — 자기 변경의 남김/버림 판정이자 주간 전체 재검사(Agent Kalki)."""
    res = py("gate.py", *(["--verify", "--json"] if verify else ["--json"]))
    code, detail = res["code"], ""
    try:
        blob = json.loads(res["out"])
        fails = blob.get("hard_fail", [])
        detail = (f"{blob.get('pass')}/{blob.get('total')} 통과"
                  + (f" · 재현성 {'같음' if blob.get('reproducible') else '다름'}" if verify else "")
                  + (f" · 실패 {','.join(fails)}" if fails else ""))
    except ValueError:
        code = code or 1
        detail = "gate.py 결과 JSON 을 읽지 못함 — " + (res["err"] or res["out"])[:120]
    return {"step": "gate-verify" if verify else "gate", "code": code, "secs": res["secs"], "out": detail}


def task_improve(dry: bool) -> list[dict]:
    """자기 개선 사이클의 결정적 부분. 검색·판단은 회차(에이전트)가 하고, 여기서는 판정과 준비만 한다.
    순서: 게이트 2회(재현성) → 연구 큐 → 아카이브 감사. 모두 읽기/한 파일 쓰기다."""
    steps: list[dict] = [gate_step(verify=True)]
    try:
        brief = write_research_brief(C.now_kst(), dry=dry)
        steps.append({"step": "research-brief", "code": 0, "secs": 0.0, "out": brief})
    except OSError as exc:
        steps.append({"step": "research-brief", "code": 1, "secs": 0.0,
                      "out": f"큐 쓰기 실패: {type(exc).__name__}"})
    steps.append({"step": "archive-audit", "code": 0, "secs": 0.0, "out": audit_archive()})
    steps.append({"step": "next", "code": 0, "secs": 0.0,
                  "out": "회차는 notes/research-queue.md 의 주제로 검색 1회 → 수정 → `gate.py --verify` → "
                         "`gate.py --record accepted|rejected` → notes/self-upgrade-log.md 1버전"})
    return steps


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


TASKS = {"improve": task_improve, "daily": task_daily, "weekly": task_weekly, "monthly": task_monthly,
         "year-end": task_year_end, "year-start": task_year_start}


# ---------------------------------------------------------------- 밀린 작업 판정
def parse_stamp(value: str | None) -> datetime | None:
    """상태 파일의 시각 문자열 → aware datetime. 시간대 없는 옛 값은 KST로 본다(방어)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=C.KST)


def due(now: datetime | None = None) -> list[str]:
    now = now or C.now_kst()
    st = load_state().get("tasks", {})
    out = []
    li = st.get("improve", {})
    lilast = parse_stamp(li.get("last_run"))   # last_ok 가 아니라 last_run — 실패한 회차가 30분마다 다시 열리지 않게
    if lilast is None or (now - lilast) > timedelta(hours=IMPROVE_DUE_HOURS):
        out.append("improve")
    last = parse_stamp(st.get("daily", {}).get("last_ok") or st.get("daily", {}).get("last_run"))
    if last is None or (now - last) > timedelta(hours=DAILY_DUE_HOURS):
        out.append("daily")
    lw = st.get("weekly", {})
    llast = parse_stamp(lw.get("last_ok") or lw.get("last_run"))
    if llast is None or (now - llast) > timedelta(days=7):
        out.append("weekly")
    lm = parse_stamp(st.get("monthly", {}).get("last_ok") or st.get("monthly", {}).get("last_run"))
    if lm is None or lm.strftime("%Y-%m") != now.strftime("%Y-%m"):
        out.append("monthly")
    catchup = now.month == 1 and now.day <= YEAR_CATCHUP_DAYS
    if (now.month, now.day) == (12, 31) or catchup:
        # 그 해 동결이 끝났나 — 12월(제때) 또는 다음 해 1월(밀린 회차)의 성공 기록. 2026-12 점검: 예전에는
        # 12/31 회차가 열리지 않으면(피클 PC 꺼짐 등) 그 해 동결이 영영 빠졌다.
        target = year_end_target(now)
        ly = st.get("year-end", {}).get("last_ok") or ""
        # 12/31 전에 손으로 돌린 시험(예: 12/15)은 그 해 동결로 치지 않는다 — 마지막 날 것이어야 한다.
        if not f"{target}-12-31" <= ly[:10] <= f"{target + 1}-01-{YEAR_CATCHUP_DAYS:02d}":
            out.append("year-end")
    if catchup:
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