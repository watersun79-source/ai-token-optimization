#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""자기 변경 게이트 — 내가 나를 고쳤을 때 "남길 것인가, 버릴 것인가"를 정하는 실행 가능한 심사.

왜 필요한가 (2026-12-01 사용자 지시: "AI 지능화, 확장해, 자기 개선")
 - 지금까지 자기 개선은 `notes/self-upgrade-log.md`에 기록만 했다. 기록은 회고이고 판정이 아니다.
   그래서 행동을 바꾸는 수정이 조용히 남을 수 있었다.
 - TeSearch(arXiv 2610.15964): 저장소 자체 테스트는 행동을 바꾸는 수정의 25.3%만 걸러낸다.
   작고 강한 게이트를 따로 두면 59.9%를 걸러내고 판정은 3.5초(모델 호출 0회)다.
 - Falsifiable Release Gates(arXiv 2607.13070): 게이트는 문서가 아니라 pass/fail을 내는 코드이고,
   보호 대상보다 **먼저** 선언된다. 그래서 개선 주체는 기준을 옮길 수 없다 → `gates.json` 잠금.
 - VERSE(arXiv 2610.02616): 한 번 통과는 운일 수 있다 → 같은 심사를 두 번 돌려 결과가 같을 때만 통과.
 - Agent Kalki: 거절된 후보도 실패 단계와 함께 보관하고, 게이트는 일정에 따라 전체에 다시 돌린다.

사용:
  python3 external-memory/tools/gate.py                     # 표, 하드 게이트 실패 시 exit 1
  python3 external-memory/tools/gate.py --json
  python3 external-memory/tools/gate.py --verify            # 두 번 돌려 재현성까지(VERSE)
  python3 external-memory/tools/gate.py --sequential        # 병렬/순차 실측 비교용
  python3 external-memory/tools/gate.py --record rejected --reason "check.py 실패"
  python3 external-memory/tools/gate.py --init-lock         # 게이트 정의 잠금 최초 생성(사용자 지시 시 1회)
  python3 external-memory/tools/gate.py --relock --reason "사용자 지시 2026-12-01 …"
  python3 external-memory/tools/gate.py --refresh-protected --reason "플랫폼이 memory/USER.md 정상 갱신"

종료 코드: 0 전건 통과 / 1 하드 게이트 실패 / 2 내부 오류
경계: 읽기 전용. 파일을 고치지 않는다(`--record`의 아카이브 append와 `--init-lock`/`--relock`만 예외).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import py_compile
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

TOOLS = Path(__file__).resolve().parent
ROOT = C.ROOT
GATES = TOOLS / "gates.json"
LOCK = C.EM / "state" / "gates.lock.json"
ARCHIVE = C.NOTES / "self-change-archive.jsonl"
ACTION = ROOT / "scheduled-actions/🔥-새벽-3시-집중-최적화/action.md"
CHECK = ROOT / "external-memory/shield-archive/check.sh"
PUBLIC_FILES = ("SHARED_MEMORY.md", "PICKLE_MEMORY.md", "HOT.md", "WARM.md", "STATE.md",
                "RESTORE.md", "PROTOCOL.md", "LIFELINE.md", "RECOVERY.md")
# 실명·지역은 이 파일도 공개되므로 유니코드 이스케이프로 둔다(2026-12-06 사용자 선택: 공개 문서에서 이름·지역·IP만 가리기).
HIDDEN_TERMS = ("\ud3b8\ub4dd\uc8fc", "\ub4dd\uc8fc", "\ub098\uc8fc", "\uacf5\uc0b0\uba74")
PROTECTED = ("memory/USER.md", "memory/MEMORY.md")
GATE_TIMEOUT = 20.0


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint_file(path: Path) -> str:
    """보호 파일 지문 — 셸이 읽을 수 없는 플랫폼 기억(memory/USER.md)도 감시하려면 stat 으로 충분하다."""
    try:
        st = path.stat()
        return f"stat:{st.st_size}:{int(st.st_mtime)}"
    except PermissionError:
        return "unreadable"
    except OSError:
        return "missing"


def load_gates() -> list[dict]:
    if not GATES.exists():
        raise SystemExit(f"게이트 정의가 없다: {GATES.relative_to(ROOT)}")
    blob = json.loads(GATES.read_text(encoding="utf-8"))
    return blob.get("gates", [])


def load_lock() -> dict:
    if LOCK.exists():
        try:
            return json.loads(LOCK.read_text(encoding="utf-8"))
        except ValueError:
            return {}
    return {}


# ---------------------------------------------------------------- 게이트 본문
def g_defs_locked(ctx: dict) -> tuple[bool, str]:
    """게이트 정의(gates.json)가 잠금 이후 바뀌지 않았는가 — 기준을 옮기지 못하게 한다."""
    now = sha256_file(GATES)
    locked = (load_lock() or {}).get("gates_sha256")
    if not locked:
        return False, "잠금 없음 — `--init-lock` 1회 필요(사용자 지시 시)"
    if now != locked:
        return False, f"게이트 정의가 바뀜 {locked[:8]}…→{now[:8]}… — 사용자 지시 없이는 `--relock` 금지"
    return True, f"{now[:12]}… 9항 고정"


def g_syntax(ctx: dict) -> tuple[bool, str]:
    """도구·예약 스크립트 전체가 파이썬으로 읽히는가(구문, 메모리 컴파일+병렬 읽기)."""
    files = sorted(TOOLS.glob("*.py")) + sorted(
        p for p in (ROOT / "scheduled-actions").rglob("*.py") if "__pycache__" not in str(p))

    def compile_one(path: Path) -> str | None:
        try:
            compile(path.read_bytes(), str(path), "exec")
            return None
        except SyntaxError as exc:
            return f"{path.relative_to(ROOT)}: {exc.msg} (L{exc.lineno})"

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, max(1, len(files)))) as pool:
        results = list(pool.map(compile_one, files))
    bad = [r for r in results if r is not None]
    if bad:
        return False, "; ".join(bad[:3])
    return True, f"{len(files)}개 파일 구문 정상"


def g_memory(ctx: dict) -> tuple[bool, str]:
    """HOT·WARM·COLD 일관성 15항(check.py) — 기억이 깨진 상태로는 어떤 변경도 남기지 않는다."""
    p = subprocess.run([sys.executable, str(TOOLS / "check.py"), "--json"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=GATE_TIMEOUT)
    try:
        blob = json.loads(p.stdout)
    except ValueError:
        return False, f"check.py 결과를 읽지 못함(exit {p.returncode})"
    rows = blob.get("rows", [])
    fails = [r for r in rows if not r.get("ok")]
    ctx["check_rows"] = len(rows)
    if fails:
        return False, f"{len(rows) - len(fails)}/{len(rows)} 통과 — 실패: " + \
            "; ".join(f"{r['check']}({str(r.get('detail'))[:40]})" for r in fails[:3])
    return True, f"{len(rows)}/{len(rows)} 통과"


def g_hot(ctx: dict) -> tuple[bool, str]:
    """세션 첫 읽기(HOT)가 예산 안이고 첫 줄이 말투 정본인가 — 리셋 복원의 첫 관문."""
    if not C.HOT.exists():
        return False, "HOT.md 없음"
    raw = C.HOT.read_text(encoding="utf-8")
    size = C.nbytes(raw)
    first = raw.splitlines()[0] if raw.strip() else ""
    if size > C.HOT_MAX_BYTES:
        return False, f"{size:,}B > 상한 {C.HOT_MAX_BYTES:,}B"
    if not first.startswith("USER TONE:"):
        return False, f"첫 줄이 말투 정본이 아님: {first[:40]!r}"
    return True, f"{size:,}B / {C.HOT_MAX_BYTES:,}B · 첫 줄 말투 정본"


def g_due(ctx: dict) -> tuple[bool, str]:
    """유지보수 실행기가 살아 있는가 — 회차가 부르는 진입점이라 죽으면 자동화가 멈춘다."""
    p = subprocess.run([sys.executable, str(TOOLS / "maintenance.py"), "due"],
                       cwd=str(ROOT), capture_output=True, text=True, timeout=GATE_TIMEOUT)
    if p.returncode != 0 or "밀린 작업:" not in p.stdout:
        return False, f"exit {p.returncode} · {(p.stdout or p.stderr).strip()[:80]}"
    return True, p.stdout.strip().splitlines()[-1][:90]


def g_contract(ctx: dict) -> tuple[bool, str]:
    """🛡 코어의 계약(종료 코드·되돌림 경로·주기)이 그대로인가 — 자동화의 뼈대를 지킨다."""
    missing = []
    if not CHECK.exists():
        missing.append("check.sh 없음")
    else:
        text = CHECK.read_text(encoding="utf-8", errors="replace")
        for token in ("rebaseline", "issue33-ack", "maintenance.py", "pending", "FULL_SWEEP_HOUR_KST"):
            if token not in text:
                missing.append(f"check.sh:{token}")
    if not ACTION.exists():
        missing.append("action.md 없음")
    else:
        body = ACTION.read_text(encoding="utf-8")
        front = body[:600]
        if "kind: scheduled-action" not in front:
            missing.append("action.md 머리:kind: scheduled-action")
        # 주기 계약(2026-12-01 사용자 지시 30분→1시간): 24줄 시각 헤더(at: "00:00"·at: "06:00")를
        # 1줄 `repeat: interval / every: "1h"` 로 바꿨다. 두 형태 중 하나면 계약은 살아 있다.
        # 06:00 전체 대조 분기는 머리에서 본문·check.sh(FULL_SWEEP_HOUR_KST)로 옮겨졌으므로
        # 그쪽에서 확인한다(계약의 뜻 — 매시간 점검 + 하루 1회 06:00 전체 대조 — 은 그대로).
        legacy_header = 'at: "00:00"' in front and 'at: "06:00"' in front
        hourly_header = 'every: "1h"' in front and "repeat: interval" in front
        daily_header = 'repeat: daily' in front and ('at: "06:00"' in front or 'at: "02:00"' in front)
        # 2026-12-13: 🔥 집중 최적화를 `every: 5m` + check.sh 시계 판정(02:00 정상 창·04:05 보정 창)으로 바꿨다.
        # 주기 계약의 뜻(하루 한 번, 정해진 시각)은 check.sh 가 지키므로 이 형태도 계약으로 인정한다.
        five_min_header = ('every: "5m"' in front and "repeat: interval" in front and "check.sh" in body)
        if not (legacy_header or hourly_header or daily_header or five_min_header):
            missing.append('action.md 머리:주기(24줄 시각 헤더, every: "1h", every: "5m"+check.sh, 또는 daily 02:00/06:00)')
        for token in ("maintenance.py improve",):
            if token not in body:
                missing.append(f"action.md:{token}")
    if missing:
        return False, "빠짐: " + ", ".join(missing[:4])
    return True, "check.sh 4항 · action.md 주기·자기 개선 절"


def public_ipv4(text: str) -> list[str]:
    """공인으로 보이는 IPv4(첫 옥텟 ≥100). 런타임 버전 문자열(17.0.21.1)은 걸리지 않는다."""
    out = []
    for m in re.finditer(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])", text):
        octets = [int(x) for x in m.groups()]
        if octets[0] >= 100 and octets[0] != 127 and all(o <= 255 for o in octets):
            out.append(m.group(0))
    return out


def g_privacy(ctx: dict) -> tuple[bool, str]:
    """공개로 나가는 겹에 개인정보 패턴이 없는가 — 한 번 새면 되돌릴 수 없다.
    전화번호·주민번호·카드번호는 무조건 실패, 이메일은 gates.json allow(복원 식별자)만 통과."""
    import re
    allow = set(((json.loads(GATES.read_text(encoding="utf-8")) or {}).get("allow") or {})
                .get("public-privacy") or [])
    hard = ((r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}", "전화번호"),
            (r"\b\d{6}[-\s]?\d{7}\b", "주민번호"),
            (r"\b(?:\d{4}[-\s]?){3}\d{4}\b", "카드/계좌번호"))
    hits, emails = [], set()
    for name in PUBLIC_FILES:
        path = C.EM / name
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern, label in hard:
            if re.search(pattern, text):
                hits.append(f"{name}:{label}")
        for term in HIDDEN_TERMS:
            if term in text:
                hits.append(f"{name}:이름·지역 표기")
                break
        if public_ipv4(text):
            hits.append(f"{name}:공인 IP")
        emails |= set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))
    new_mail = sorted(e for e in emails if e not in allow)
    if new_mail:
        hits.append("새 이메일 " + ", ".join(new_mail[:3]))
    if hits:
        return False, "; ".join(hits[:4])
    return True, f"{len(PUBLIC_FILES)}개 공개 겹 · 개인정보 0건 · 허용 식별자 {len(emails)}개"


def g_protected(ctx: dict) -> tuple[bool, str]:
    """손대지 않기로 한 파일(플랫폼 기억)이 그대로인가 — 소프트 게이트(알림용).
    셸에서는 내용을 읽을 수 없으므로(PermissionError) 크기·mtime 지문으로만 본다."""
    lock = load_lock()
    recorded = lock.get("protected") or {}
    if not recorded:
        return True, "기록 없음(첫 잠금에서 기록된다)"
    changed = []
    for rel, digest in recorded.items():
        now = fingerprint_file(ROOT / rel)
        if now != digest:
            changed.append(f"{rel}:{digest}→{now}")
    if changed:
        return False, ", ".join(changed[:3]) + " — 우리가 고쳤는지 확인"
    return True, f"{len(recorded)}개 보호 파일 그대로(stat 지문)"


def g_archive(ctx: dict) -> tuple[bool, str]:
    """변경 아카이브 형식 — 남긴 변경마다 되돌리는 방법이 있는가(소프트 게이트)."""
    if not ARCHIVE.exists():
        return True, "아직 기록 없음"
    bad, n = [], 0
    for i, line in enumerate(ARCHIVE.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        n += 1
        try:
            row = json.loads(line)
        except ValueError:
            bad.append(f"L{i} JSON 아님")
            continue
        if not row.get("verdict"):
            bad.append(f"L{i} verdict 없음")
        if row.get("verdict") == "accepted" and not (row.get("revert") or "").strip():
            bad.append(f"L{i} accepted인데 revert 없음")
    if bad:
        return False, "; ".join(bad[:3])
    return True, f"{n}건 형식 정상"


REGISTRY = {
    "defs-locked": g_defs_locked,
    "syntax": g_syntax,
    "memory-consistency": g_memory,
    "hot-budget": g_hot,
    "maintenance-due": g_due,
    "check-contract": g_contract,
    "public-privacy": g_privacy,
    "protected-files": g_protected,
    "archive-schema": g_archive,
}


# ---------------------------------------------------------------- 실행
def run_one(gate: dict, ctx: dict) -> dict:
    fn = REGISTRY.get(gate["id"])
    t0 = time.perf_counter()
    if fn is None:
        ok, detail = False, "게이트 본문 없음(정의만 있음)"
    else:
        try:
            ok, detail = fn(ctx)
        except Exception as exc:                     # 게이트 하나가 죽어도 나머지는 계속
            ok, detail = False, f"{type(exc).__name__}: {exc}"[:120]
    return {"id": gate["id"], "title": gate["title"], "severity": gate.get("severity", "hard"),
            "ok": bool(ok), "detail": detail, "secs": round(time.perf_counter() - t0, 3)}


def run_suite(sequential: bool = False) -> dict:
    gates = load_gates()
    ctx: dict = {}
    t0 = time.perf_counter()
    if sequential:
        rows = [run_one(g, ctx) for g in gates]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(9, max(4, len(gates)))) as pool:
            rows = list(pool.map(lambda g: run_one(g, ctx), gates))
    hard_fail = [r for r in rows if r["severity"] == "hard" and not r["ok"]]
    soft_fail = [r for r in rows if r["severity"] != "hard" and not r["ok"]]
    return {"ok": not hard_fail, "rows": rows, "hard_fail": [r["id"] for r in hard_fail],
            "soft_fail": [r["id"] for r in soft_fail],
            "pass": len(rows) - len(hard_fail) - len(soft_fail), "total": len(rows),
            "secs": round(time.perf_counter() - t0, 3),
            "gates_sha256": sha256_file(GATES), "at": C.ts_iso()}


def signature(blob: dict) -> dict:
    """재현성 비교용 지문 — 시간·소요는 뺀다."""
    return {r["id"]: r["ok"] for r in blob["rows"]}


def print_table(blob: dict) -> None:
    for r in blob["rows"]:
        mark = "OK  " if r["ok"] else ("FAIL" if r["severity"] == "hard" else "WARN")
        print(f" {mark} {r['id']:<20s} {r['secs']:5.2f}s  {r['detail']}")
    print(f"[gate] {blob['pass']}/{blob['total']} 통과 · {blob['secs']}s"
          + ("" if not blob["hard_fail"] else f" · 하드 실패: {', '.join(blob['hard_fail'])}")
          + ("" if not blob["soft_fail"] else f" · 경고: {', '.join(blob['soft_fail'])}"))


def record(verdict: str, reason: str, blob: dict | None, extra: dict | None = None) -> dict:
    row = {"ts": C.ts_iso(), "verdict": verdict, "reason": reason.strip(),
           "gates_sha256": (blob or {}).get("gates_sha256") or (sha256_file(GATES) if GATES.exists() else ""),
           "gate_ok": (blob or {}).get("ok"), "failed": (blob or {}).get("hard_fail", []),
           "soft_fail": (blob or {}).get("soft_fail", []), "secs": (blob or {}).get("secs"),
           "actor": "물과태양(🛡 회차)"}
    row["revert"] = (extra or {}).get("revert", "")
    if extra:
        row.update({k: v for k, v in extra.items() if k != "revert"})
    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    with ARCHIVE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def init_lock(relock: bool = False, reason: str = "") -> int:
    if LOCK.exists() and not relock:
        print(f"이미 잠겨 있다: {LOCK.relative_to(ROOT)} — 다시 잠그려면 --relock", file=sys.stderr)
        return 1
    if relock and not reason.strip():
        print("--relock 에는 --reason(사용자 지시 원문)이 필요하다", file=sys.stderr)
        return 1
    protected = {}
    for rel in PROTECTED:
        protected[rel] = fingerprint_file(ROOT / rel)
    lock = {"version": 1, "locked_at": C.ts_iso(), "gates_sha256": sha256_file(GATES),
            "protected": protected, "relock_reason": reason.strip()}
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    LOCK.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[gate] 잠금 {'갱신' if relock else '생성'}: gates {lock['gates_sha256'][:12]}… · "
          f"보호 파일 {len(protected)}개 · {LOCK.relative_to(ROOT)}")
    return 0


def refresh_protected(reason: str) -> int:
    """보호 파일 지문만 다시 기록한다 — 게이트 정의(gates_sha256)는 그대로 둔다.

    왜 필요한가: `protected-files` 는 소프트 게이트이고, 플랫폼이 `memory/USER.md`·`memory/MEMORY.md`
    를 정상적으로 다시 쓰면 지문이 영구히 어긋나 경고가 늘 켜진다(2026-12-05 실측: 3,738B→11,367B).
    늘 켜진 경고는 신호가 아니다. 그래서 "우리가 고친 것이 아님"을 확인한 뒤 새 기준으로 다시 세우는
    경로를 따로 둔다. 사유(`--reason`)가 필수이고, 이전·이후 지문과 사유를 lock 에 감사 흔적으로 남긴다.
    게이트 정의(gates_sha256)는 건드리지 않으므로 `--relock` 과 권한이 다르다.
    """
    if not reason.strip():
        print("--refresh-protected 에는 --reason(왜 바뀌었는지)이 필요하다", file=sys.stderr)
        return 1
    lock = load_lock()
    if not lock.get("gates_sha256"):
        print("잠금이 없다 — `--init-lock` 이 먼저다", file=sys.stderr)
        return 1
    before = dict(lock.get("protected") or {})
    after = {rel: fingerprint_file(ROOT / rel) for rel in PROTECTED}
    trail = list(lock.get("protected_history") or [])
    trail = (trail + [{"at": C.ts_iso(), "reason": reason.strip(),
                       "before": before, "after": after}])[-20:]
    lock["protected"] = after
    lock["protected_history"] = trail
    LOCK.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    changed = [f"{k}:{before.get(k)}→{v}" for k, v in after.items() if before.get(k) != v]
    print(f"[gate] 보호 지문 갱신: {len(after)}개 · 바뀐 것 {len(changed)}개"
          + (f" — {', '.join(changed[:3])}" if changed else ""))
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--verify", action="store_true", help="두 번 돌려 재현성까지 판정(VERSE)")
    ap.add_argument("--sequential", action="store_true", help="병렬 대신 순차(실측 비교)")
    ap.add_argument("--record", default="", choices=["", "accepted", "rejected"])
    ap.add_argument("--reason", default="")
    ap.add_argument("--revert", default="")
    ap.add_argument("--init-lock", action="store_true")
    ap.add_argument("--relock", action="store_true")
    ap.add_argument("--refresh-protected", action="store_true",
                    help="보호 파일 지문만 갱신(게이트 정의·잠금은 그대로, --reason 필수)")
    args = ap.parse_args(argv[1:])

    if args.init_lock or args.relock:
        return init_lock(relock=args.relock, reason=args.reason)
    if args.refresh_protected:
        return refresh_protected(args.reason)

    try:
        blob = run_suite(sequential=args.sequential)
    except (OSError, ValueError) as exc:
        print(f"[gate] 내부 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.verify:
        second = run_suite(sequential=args.sequential)
        same = signature(blob) == signature(second)
        blob["reproducible"] = same
        blob["pass2"] = second["pass"]
        blob["secs_total"] = round(blob["secs"] + second["secs"], 3)
        if not same:
            diff = [k for k, v in signature(blob).items() if signature(second).get(k) != v]
            blob["repro_diff"] = diff
            blob["ok"] = False
            if "reproducible" not in blob["hard_fail"]:
                blob["hard_fail"].append("reproducible")

    if args.record:
        row = record(args.record, args.reason, blob, {"revert": args.revert})
        print(f"[gate] 아카이브 기록: {row['verdict']} · {row['reason'][:60]} → "
              f"{ARCHIVE.relative_to(ROOT)}")

    if args.json:
        print(json.dumps(blob, ensure_ascii=False, indent=2))
    else:
        print_table(blob)
        if args.verify:
            print(f"[gate] 재현성: {'같음(2회)' if blob.get('reproducible') else '다름 — 판정 보류'}"
                  f" · 합계 {blob.get('secs_total')}s")
    return 0 if blob["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
