#!/usr/bin/env python3
"""GitHub 4-core 16GB Runner Parallel Worker Squad (Commanded by Pickle AI).

Runs 16 specialized workers (15 audits + hub self-update) in parallel — default ProcessPoolExecutor sized to the
runner's cores (GitHub runner = 4 slots; CPU-bound difflib/regex/sqlite work does not share
the GIL), with `--mode thread` fallback and per-worker timeout. Two finishers follow
(squad_telemetry_worker → dashboard_worker).
0. drift_worker: MANIFEST·핵심 문서·생성물(docs/index.html) 사이의 어긋남과 HOT 이 가리키는
   WARM ID 의 끊긴 참조를 잡는다(해시는 맞는데 목록이 빠진 경우).
0b. repo_scan_worker: 공개 저장소 전체(코드·문서·설정)를 개인정보·과대 파일 기준으로 훑는다.
   privacy_worker 가 기억 6파일만 보는 것과 달리 트리 전체를 본다.
1. integrity_worker: Verifies MANIFEST.json SHA-256 & HOT.md 2KB budget.
2. search_worker: Builds in-memory SQLite FTS5 + BM25 index over WARM.md.
3. privacy_worker: Scans public shared memory files for accidental PII leaks.
4. protocol_worker: Verifies RESTORE.md, SHARED_MEMORY.md, STATE.md presence & headers.
5. memory_reinforce_worker: Cross-checks WARM item/rule counts, FTS5 keyword recall,
   HOT budget and RECOVERY/PROTOCOL presence, then scores memory reinforcement.
6. backup_audit_worker: Audits version/date/hash consistency across RECOVERY.md,
   PROTOCOL.md, WARM.md, HOT.md and MANIFEST.json.
7. rule_conflict_worker: Finds duplicate, contradictory, broken and stale rules in WARM.md.
8. web_scout_worker: Pings external agent-collaboration endpoints.
9. squad_telemetry_worker: Summarises run time, success rate and coverage, and keeps
   docs/telemetry.json history.
10. dashboard_worker: Renders the mobile status dashboard (docs/index.html).
11. workflow_guard_worker: Audits .github/workflows (permissions, timeout, concurrency,
   pull_request_target, secret echo, mutable action refs).
12. test_registry_worker: Every worker must be referenced by at least one test.
13. secret_scan_worker: Private keys / cloud·GitHub·OpenAI·Slack·Google tokens / hardcoded
   passwords across the whole public tree.
14. encoding_worker: UTF-8 corruption and NUL bytes fail; CRLF / missing final newline are info.
15. warm_consistency_worker: WARM index integrity (dup IDs/tags, bad stamps, unknown types,
   chronology backjumps, tag coverage).
16. hub_selfupdate_worker: 4-AI 허브 설치본(~/AI-hub)이 있는 호기(오라클)에서만, 이 저장소 사본의
   허브 코드와 다르면 `ai_hub_cli.py selfupdate`(시험 통과 시에만 교체 · 실패 시 되돌림)를 백그라운드로 띄운다.
   설치본이 없는 곳(GitHub 러너 · 개발 PC)에서는 아무것도 하지 않는다.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def integrity_worker() -> dict:
    hot = ROOT / "HOT.md"
    manifest = ROOT / "MANIFEST.json"
    hot_bytes = hot.read_bytes() if hot.exists() else b""
    m_data = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else {}
    files = m_data.get("files", {})
    ok, total = 0, 0
    for fname, info in files.items():
        p = ROOT / fname
        if not p.exists():
            continue
        total += 1
        if hashlib.sha256(p.read_bytes()).hexdigest() == info.get("sha256"):
            ok += 1
    return {
        "worker": "integrity_worker",
        "ok": hot.exists() and len(hot_bytes) <= 2048 and ok == total and total >= 5,
        "hot_bytes": len(hot_bytes),
        "manifest_verified": f"{ok}/{total}",
    }


def search_worker() -> dict:
    warm = ROOT / "WARM.md"
    lines = [
        ln for ln in warm.read_text(encoding="utf-8").splitlines()
        if re.match(r"^[A-Z]-\d{4}\|", ln)
    ] if warm.exists() else []
    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED, body, tokenize='porter unicode61 remove_diacritics 2')")
    rows = [(ln.split("|")[0], ln.split("|")[3]) for ln in lines if ln.count("|") >= 4]
    db.executemany("INSERT INTO docs(id, body) VALUES (?, ?)", rows)
    hits = db.execute("SELECT id, round(bm25(docs), 3) FROM docs WHERE docs MATCH '\"공용\" OR \"최적화\"' ORDER BY bm25(docs) LIMIT 5").fetchall()
    return {
        "worker": "search_worker",
        "ok": len(rows) > 10 and len(hits) >= 1,
        "indexed_rows": len(rows),
        "sample_hits": len(hits),
    }


def privacy_worker() -> dict:
    targets = ["HOT.md", "WARM.md", "SHARED_MEMORY.md", "RESTORE.md", "STATE.md", "PICKLE_MEMORY.md"]
    pii_patterns = [
        re.compile(r"010-\d{3,4}-\d{4}"),
        re.compile(r"\b\d{6}-[1-4]\d{6}\b"),
    ]
    leaks = []
    for name in targets:
        p = ROOT / name
        if not p.exists():
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for pat in pii_patterns:
            if pat.search(txt):
                leaks.append(f"{name}:{pat.pattern}")
    return {
        "worker": "privacy_worker",
        "ok": len(leaks) == 0,
        "scanned_files": len(targets),
        "leaks": leaks,
    }


def protocol_worker() -> dict:
    required = ["RESTORE.md", "SHARED_MEMORY.md", "STATE.md", "PICKLE_MEMORY.md", "PROTOCOL.md"]
    missing = [f for f in required if not (ROOT / f).exists()]
    restore_ok = False
    if (ROOT / "RESTORE.md").exists():
        first = (ROOT / "RESTORE.md").read_text(encoding="utf-8").splitlines()[0]
        restore_ok = first.startswith("USER TONE:")
    return {
        "worker": "protocol_worker",
        "ok": len(missing) == 0 and restore_ok,
        "missing": missing,
        "restore_tone_header": restore_ok,
    }


REINFORCE_KEYWORDS = ("오라클", "GitHub", "개인정보", "말투", "최적화", "공용", "기억")
REINFORCE_CORE = ("오라클", "GitHub", "개인정보", "말투")


def _count_recent_rules(rules: list[list[str]], now: datetime | None = None) -> int:
    """최근 7일 안에 들어온 규칙 수 — 규칙 시각(2번째 칸)은 ISO 전체 시각으로 비교한다.

    '2026-12-25T04:54:35+09:00' 처럼 시각이 있으면 그 시각을 그대로 쓰고, 날짜만 있으면
    KST 00:00 으로 본다. 시간대가 없으면 KST(+09:00)로 간주한다. 해석할 수 없으면 건너뛴다.
    """
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=7)
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone(timedelta(hours=9)))
    recent = 0
    for f in rules:
        seen = _parse_stamp(f[1].strip())
        if seen is None:
            continue
        if seen >= cutoff:
            recent += 1
    return recent


def memory_reinforce_worker(now: datetime | None = None) -> dict:
    """기억 강화 워커: WARM 색인·규칙 수, FTS5 키워드 회수, HOT 예산, 복구 문서를 교차 검증한다."""
    warm = ROOT / "WARM.md"
    hot = ROOT / "HOT.md"
    lines = [
        ln for ln in warm.read_text(encoding="utf-8").splitlines()
        if re.match(r"^[A-Z]-\d{4}\|", ln)
    ] if warm.exists() else []
    fields = [ln.split("|") for ln in lines if ln.count("|") >= 4]
    rules = [f for f in fields if f[2].strip().lower() == "rule"]

    # 최근 7일 안에 들어온 규칙 — 색인이 앞으로도 늘고 있는지 본다(정보용, 합격 조건 아님).
    recent_rules = _count_recent_rules(rules, now)

    db = sqlite3.connect(":memory:")
    db.execute("CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED, body, tokenize='porter unicode61 remove_diacritics 2')")
    db.executemany("INSERT INTO docs(id, body) VALUES (?, ?)", [(f[0], f[3]) for f in fields])
    keyword_hits: dict[str, dict] = {}
    for kw in REINFORCE_KEYWORDS:
        try:
            hits = db.execute(
                "SELECT count(*) FROM docs WHERE docs MATCH ?", (f'"{kw}"',)
            ).fetchone()[0]
            best = db.execute(
                "SELECT round(bm25(docs), 3) FROM docs WHERE docs MATCH ? ORDER BY bm25(docs) LIMIT 1",
                (f'"{kw}"',),
            ).fetchone()
            keyword_hits[kw] = {"hits": int(hits or 0), "best_bm25": best[0] if best else None}
        except sqlite3.Error:
            keyword_hits[kw] = {"hits": 0, "best_bm25": None}
    db.close()

    recalled = [kw for kw, v in keyword_hits.items() if v["hits"] > 0]
    missing_keywords = [kw for kw in REINFORCE_KEYWORDS if kw not in recalled]
    missing_core = [kw for kw in REINFORCE_CORE if kw not in recalled]

    hot_bytes = len(hot.read_bytes()) if hot.exists() else 0
    docs = {
        name: (ROOT / name).exists() and (ROOT / name).stat().st_size > 0
        for name in ("RECOVERY.md", "PROTOCOL.md")
    }
    missing_docs = [name for name, present in docs.items() if not present]

    score = round(
        min(len(fields) / 50, 1) * 25
        + min(len(rules) / 20, 1) * 20
        + (len(recalled) / len(REINFORCE_KEYWORDS)) * 30
        + (15 if 0 < hot_bytes <= 2048 else 0)
        + (10 if not missing_docs else 0),
        1,
    )

    return {
        "worker": "memory_reinforce_worker",
        "ok": (
            len(fields) >= 10
            and len(rules) >= 1
            and not missing_core
            and 0 < hot_bytes <= 2048
            and not missing_docs
        ),
        "reinforce_score": score,
        "warm_items": len(fields),
        "rules_total": len(rules),
        "recent_rules_7d": recent_rules,
        "stale_rules_7d": recent_rules == 0,
        "fts_recall": f"{len(recalled)}/{len(REINFORCE_KEYWORDS)}",
        "keyword_hits": keyword_hits,
        "missing_keywords": missing_keywords,
        "missing_core": missing_core,
        "hot_bytes": hot_bytes,
        "hot_budget_ok": 0 < hot_bytes <= 2048,
        "recovery_protocol": docs,
        "missing_docs": missing_docs,
    }


CORE_BACKUP_FILES = ("HOT.md", "WARM.md", "RECOVERY.md", "PROTOCOL.md", "MANIFEST.json")


def _parse_stamp(text: object):
    """'2026-12-03T05:12:26+09:00'·'2026-11-30 08:00 KST' 같은 시각 표기를 datetime 으로."""
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip().replace("KST", "").replace("UTC", "").strip()
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(hours=9)))
    return dt


def _header_meta(path: Path) -> dict:
    """문서 머리글의 'version: x · updated: y' 줄을 꺼낸다."""
    if not path.exists():
        return {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()[:10]:
        m = re.match(r"^version:\s*([0-9][0-9.]*)\s*[·|]\s*updated:\s*(.+?)\s*$", line)
        if m:
            return {"version": m.group(1), "updated": m.group(2).strip()}
    return {}


def _warm_fields() -> list[list[str]]:
    warm = ROOT / "WARM.md"
    if not warm.exists():
        return []
    lines = [
        ln for ln in warm.read_text(encoding="utf-8", errors="ignore").splitlines()
        if re.match(r"^[A-Z]-\d{4}\|", ln)
    ]
    return [ln.split("|") for ln in lines if ln.count("|") >= 4]


def backup_audit_worker() -> dict:
    """RECOVERY·PROTOCOL·WARM·HOT·MANIFEST 사이의 버전·날짜·해시 일관성을 교차 감사한다."""
    present = {name: (ROOT / name).exists() for name in CORE_BACKUP_FILES}
    missing = [name for name, ok in present.items() if not ok]

    entries: dict = {}
    if present["MANIFEST.json"]:
        try:
            entries = json.loads((ROOT / "MANIFEST.json").read_text(encoding="utf-8")).get("files", {})
        except ValueError:
            entries = {}
    hash_ok, bad_files = 0, []
    for name, info in entries.items():
        p = ROOT / name
        if not p.exists():
            continue
        if hashlib.sha256(p.read_bytes()).hexdigest() == info.get("sha256"):
            hash_ok += 1
        else:
            bad_files.append(name)

    hot_meta = _header_meta(ROOT / "HOT.md")
    warm_meta = _header_meta(ROOT / "WARM.md")
    protocol_meta = _header_meta(ROOT / "PROTOCOL.md")
    version_consistent = bool(hot_meta.get("version")) and hot_meta.get("version") == warm_meta.get("version")

    hot_updated = _parse_stamp(hot_meta.get("updated"))
    warm_updated = _parse_stamp(warm_meta.get("updated"))
    stamps = [s for s in (_parse_stamp(f[1].strip()) for f in _warm_fields()) if s]
    newest_entry = max(stamps) if stamps else None
    hot_lag_days = None
    if hot_updated and stamps:
        hot_lag_days = round((hot_updated - newest_entry).total_seconds() / 86400, 2)
    warm_header_lag_days = None
    if warm_updated and stamps:
        warm_header_lag_days = round((newest_entry - warm_updated).total_seconds() / 86400, 2)
    date_consistent = hot_lag_days is None or -1.0 <= hot_lag_days <= 1.0

    warnings = []
    if warm_header_lag_days is not None and warm_header_lag_days > 0.5:
        warnings.append(f"WARM.md 헤더 시각이 최신 항목보다 {warm_header_lag_days}일 오래됨")
    if hot_lag_days is not None and hot_lag_days < -1.0:
        warnings.append(f"HOT.md 가 최신 항목보다 {abs(hot_lag_days)}일 뒤처짐")

    return {
        "worker": "backup_audit_worker",
        "ok": not missing and not bad_files and hash_ok >= 5 and version_consistent and date_consistent,
        "files_present": present,
        "missing": missing,
        "manifest_hashes": {"ok": hash_ok, "bad_files": bad_files, "entries": len(entries)},
        "versions": {
            "HOT": hot_meta.get("version"),
            "WARM": warm_meta.get("version"),
            "PROTOCOL": protocol_meta.get("version"),
            "hot_warm_consistent": version_consistent,
        },
        "dates": {
            "hot_updated": hot_meta.get("updated"),
            "warm_updated": warm_meta.get("updated"),
            "newest_warm_entry": newest_entry.isoformat() if newest_entry else None,
            "hot_lag_days": hot_lag_days,
            "consistent": date_consistent,
        },
        "warnings": warnings,
    }


NEGATION_MARKERS = ("금지", "않는다", "안 된다", "하지 마", "중단", "금한다", "불가")


def _rule_norm(text: str) -> str:
    text = re.sub(r"#[0-9a-f]{8,}", "", text)
    text = re.sub(r"\[SUPERSEDED→[^\]]*\]", "", text)
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text)


def rule_conflict_worker() -> dict:
    """WARM.md 규칙 사이의 중복·모순·끊긴 대체 참조·오래된 규칙을 자동 탐지한다."""
    import difflib

    fields = _warm_fields()
    rules = [f for f in fields if f[2].strip().lower() == "rule"]
    by_id = {f[0]: f[3] for f in rules}

    ids = [f[0] for f in fields]
    duplicate_ids = sorted({i for i in ids if ids.count(i) > 1})

    superseded, broken_refs = [], []
    for f in rules:
        m = re.search(r"\[SUPERSEDED→([A-Z]-\d{4})\]", f[3])
        if not m:
            continue
        target = m.group(1)
        superseded.append({"rule": f[0], "replaced_by": target})
        if target not in by_id:
            broken_refs.append(f"{f[0]}→{target}")

    active = [f for f in rules if "[SUPERSEDED→" not in f[3]]
    norms = {f[0]: _rule_norm(f[3]) for f in active}

    duplicates, contradictions = [], []
    keys = sorted(norms)
    for i, a in enumerate(keys):
        for b in keys[i + 1:]:
            na, nb = norms[a], norms[b]
            if len(na) < 8 or len(nb) < 8:
                continue
            ratio = difflib.SequenceMatcher(None, na, nb).ratio()
            if ratio >= 0.92:
                duplicates.append({"a": a, "b": b, "similarity": round(ratio, 3)})
            elif ratio >= 0.75:
                flipped = any(w in by_id[a] for w in NEGATION_MARKERS) != any(
                    w in by_id[b] for w in NEGATION_MARKERS)
                if flipped:
                    contradictions.append({"a": a, "b": b, "similarity": round(ratio, 3)})

    cutoff = datetime.now(timezone.utc) - timedelta(days=180)
    stale = []
    for f in active:
        seen = _parse_stamp(f[1].strip())
        if seen and seen < cutoff:
            stale.append({"rule": f[0], "age_days": round((datetime.now(timezone.utc) - seen).days, 0)})

    return {
        "worker": "rule_conflict_worker",
        "ok": not duplicate_ids and not duplicates and not contradictions and not broken_refs,
        "rules_scanned": len(rules),
        "active_rules": len(active),
        "superseded": superseded,
        "duplicate_ids": duplicate_ids,
        "duplicates": duplicates,
        "contradictions": contradictions,
        "broken_superseded_refs": broken_refs,
        "stale_rules_180d": stale,
    }


def web_scout_worker() -> dict:
    """Checks external agent collaboration endpoints from GitHub runner without burning local tokens.

    실측(2026-12-05): 12워커 중 이 워커가 2,415ms 로 전체 시간의 95%를 차지했다(네트워크 대기).
    두 끝점을 순차로 5초씩 기다리던 것을 동시 실행 + 3초 상한으로 바꿔 최악 6초 → 3초로 줄인다.
    끝점이 느리거나 죽어도 이 워커는 ok(외부 상태는 회차 실패 사유가 아니다) — 대신 slow 목록에 남긴다.
    """
    urls = [
        ("AgentCommons", "https://commons.dooza.ai/api/home?for=mul-gwa-tae-yang"),
        ("AffixIO", "https://boundproof.affix-io.com/api/commons/health"),
    ]

    def probe(item: tuple[str, str]) -> dict:
        name, url = item
        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "pickle-ai-worker/1.0"})
            with urllib.request.urlopen(req, timeout=3) as resp:
                status = resp.status
        except Exception as exc:  # noqa: BLE001 - 실패 종류만 남긴다
            status = type(exc).__name__
        return {"name": name, "status": status, "ms": round((time.perf_counter() - t0) * 1000, 1)}

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(urls)) as pool:
        checked = list(pool.map(probe, urls))
    slow = [c["name"] for c in checked if (c.get("ms") or 0) > 2500]
    return {
        "worker": "web_scout_worker",
        "ok": True,
        "endpoints": checked,
        "slow": slow,
        "slowest_ms": max((c.get("ms") or 0) for c in checked),
    }


CORE_PUBLIC = ("HOT.md", "WARM.md", "STATE.md", "SHARED_MEMORY.md", "RESTORE.md",
               "PICKLE_MEMORY.md", "PROTOCOL.md", "LIFELINE.md", "RECOVERY.md")


def drift_worker() -> dict:
    """해시는 맞는데 '목록·참조'가 어긋난 경우를 잡는다 — 무결성 워커가 못 보는 구멍.

    보는 것
      · 핵심 공개 문서가 MANIFEST.json 에 아예 없음(새 파일이 매니페스트 없이 올라간 경우)
      · MANIFEST 가 가리키는 파일이 사라짐
      · HOT.md 가 인용한 WARM ID 가 WARM.md 에 없음(끊긴 포인터 — 리셋 복원이 조용히 깨진다)
      · docs/index.html 이 이 워커 수(N-Worker)로 그려져 있지 않음(오래된 대시보드)
    """
    manifest: dict = {}
    mpath = ROOT / "MANIFEST.json"
    if mpath.exists():
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8")).get("files", {}) or {}
        except ValueError:
            manifest = {}

    present = {name: (ROOT / name).exists() for name in CORE_PUBLIC}
    missing_files = [n for n, ok in present.items() if not ok]
    # MANIFEST 는 작업공간 전체(비공개 ALL_MEMORY·COLD 포함) 기준이라 '공개 핵심 문서만' 비교한다.
    # 공개 문서가 매니페스트에서 빠진 것(범위 누락)은 해시 검사로는 절대 안 걸린다.
    unlisted = [n for n, ok in present.items() if ok and n not in manifest]
    listed_missing = [n for n in manifest if n in CORE_PUBLIC and not (ROOT / n).exists()]

    warm_ids = {f[0] for f in _warm_fields()}
    hot_path = ROOT / "HOT.md"
    hot_text = hot_path.read_text(encoding="utf-8", errors="ignore") if hot_path.exists() else ""
    hot_refs = sorted(set(re.findall(r"\bW-\d{4}\b", hot_text)))
    dangling = [wid for wid in hot_refs if wid not in warm_ids]

    index = ROOT / "docs" / "index.html"
    worker_tag = f"{len(ALL_WORKERS)}-Worker"
    if index.exists():
        index_ok = worker_tag in index.read_text(encoding="utf-8", errors="ignore")
        index_state = "fresh" if index_ok else f"stale(≠{worker_tag})"
    else:
        index_ok, index_state = True, "missing(이번 회차에 생성)"

    return {
        "worker": "drift_worker",
        # 매니페스트 범위 누락(unlisted)은 정보로만 남긴다 — MANIFEST 는 작업공간 기준 7종만 담는
        # 설계이고(manifest_verify.build_manifest), 이 워커가 그 설계를 바꿀 권한은 없다.
        "ok": not missing_files and not listed_missing and not dangling and index_ok,
        "core_docs": present,
        "missing_files": missing_files,
        "uncovered_in_manifest": unlisted,
        "manifest_points_missing": listed_missing,
        "hot_warm_refs": len(hot_refs),
        "dangling_hot_refs": dangling,
        "dashboard": index_state,
    }


SCAN_SUFFIXES = {".md", ".tsv", ".json", ".jsonl", ".py", ".js", ".mjs", ".html",
                 ".yml", ".yaml", ".txt", ".csv"}
SCAN_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".hourly_audit_state"}
SCAN_ALLOW_EMAILS = {"watersun79@gmail.com", "watersun@outlook.kr"}
# 시험용 픽스처 주소는 '도메인' 기준으로만 통과시킨다(주소를 글자로 박지 않는다).
#   · RFC 2606 예약 TLD(.test/.invalid/.example/.evil) — 실제 수신 주소가 될 수 없다
#   · 프롬프트 인젝션 가드 픽스처가 쓰는 서비스 도메인
SCAN_ALLOW_TLDS = (".evil", ".test", ".invalid", ".example")
SCAN_ALLOW_EMAIL_DOMAINS = {"gemini.google.com"}
# 카드번호: 구분자가 있는 4-4-4-4 또는 실제 IIN 대역(4/5/3)만 본다.
# (구분자 없는 넓은 패턴은 9007199254740993 같은 정밀도 시험 상수를 카드로 오인했다 — 2026-12-05 실측)
SCAN_PII = ((re.compile(r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}"), "전화번호"),
            (re.compile(r"\b\d{6}[-\s]?[0-9]{7}\b"), "주민번호"),
            (re.compile(r"\b(?:\d{4}[-\s]){3}\d{4}\b"), "카드번호"),
            (re.compile(r"\b(?:4\d{12}(?:\d{3})?|5[1-5]\d{14}|3[47]\d{13})\b"), "카드번호(IIN)"))
SCAN_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SCAN_MAX_BYTES = 524_288


def repo_scan_worker() -> dict:
    """공개 저장소 트리 전체를 개인정보·과대 파일 기준으로 훑는다.

    privacy_worker 는 기억 6파일만 본다. 코드·테스트·워크플로·문서에 실수로 섞여 들어간
    전화번호·주민번호·카드번호·허용 밖 이메일은 그쪽에서 안 걸린다 — 한 번 새면 되돌릴 수 없다.
    """
    hits: list[str] = []
    oversize: list[str] = []
    binaries: list[str] = []
    scanned = 0
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SCAN_SKIP_DIRS]
        for name in filenames:
            path = Path(dirpath) / name
            rel = str(path.relative_to(ROOT))
            suffix = path.suffix.lower()
            if suffix not in SCAN_SUFFIXES:
                if suffix not in {"", ".ico", ".png", ".jpg", ".jpeg", ".svg", ".gif", ".webp"}:
                    binaries.append(rel)
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            scanned += 1
            total_bytes += len(data)
            if len(data) > SCAN_MAX_BYTES:
                oversize.append(f"{rel}:{len(data)}B")
            text = data.decode("utf-8", "ignore")
            for pat, label in SCAN_PII:
                if pat.search(text):
                    hits.append(f"{rel}:{label}")
            for mail in set(SCAN_EMAIL.findall(text)):
                if mail in SCAN_ALLOW_EMAILS:
                    continue
                domain = mail.rsplit("@", 1)[-1].lower()
                if domain in SCAN_ALLOW_EMAIL_DOMAINS or domain.endswith(SCAN_ALLOW_TLDS):
                    continue
                hits.append(f"{rel}:이메일 {mail}")
    return {
        "worker": "repo_scan_worker",
        "ok": not hits and not oversize,
        "files_scanned": scanned,
        "bytes_scanned": total_bytes,
        "pii_hits": hits[:5],
        "oversize": oversize[:5],
        "binaries": binaries[:5],
    }


# ---------------------------------------------------------------------------
# v13 추가 감사 워커 (2026-12-05)
#   4코어 16GB 러너를 비워 두지 않는다 — 워크플로·문서 링크·비밀값·인코딩·WARM 정합성
#   다섯 갈래를 더 돌린다. 모두 읽기 전용이고 개인정보를 밖으로 내보내지 않는다.
# ---------------------------------------------------------------------------
WORKFLOW_DIR = ROOT / ".github" / "workflows"


def _iter_text_files() -> list[Path]:
    """스캔 대상 텍스트 파일 목록(비밀값·인코딩 워커 공용)."""
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SCAN_SKIP_DIRS]
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() in SCAN_SUFFIXES:
                out.append(p)
    return sorted(out)


def workflow_guard_worker() -> dict:
    """GitHub Actions 워크플로를 읽기 전용으로 감사한다.

    워크플로 파일 자체는 App 권한상 push 할 수 없으므로(2026-12-05 확인),
    대신 매시간 '지금 워크플로가 안전한가'를 검사해 권한·타임아웃·동시성·위험 트리거가
    조용히 풀리는 것을 잡는다.
    """
    files = sorted(WORKFLOW_DIR.glob("*.yml")) + sorted(WORKFLOW_DIR.glob("*.yaml"))
    problems: list[str] = []
    mutable_refs: list[str] = []
    per_file: dict[str, dict] = {}
    for p in files:
        text = p.read_text(encoding="utf-8", errors="replace")
        checks = {
            "permissions": re.search(r"(?m)^permissions:\s*$", text) is not None,
            "timeout": "timeout-minutes:" in text,
            "concurrency": re.search(r"(?m)^concurrency:", text) is not None,
            "no_pr_target": "pull_request_target" not in text,
            "no_write_perm": re.search(r"(?m)^\s+[\w-]+:\s*write\s*$", text) is None,
            "no_secret_echo": re.search(r"echo[^\n]*\$\{\{\s*secrets\.", text) is None,
        }
        for key, ok in checks.items():
            if not ok:
                problems.append(f"{p.name}:{key}")
        refs = set(re.findall(r"uses:\s*([\w.-]+/[\w.-]+@[^\s#]+)", text))
        mutable_refs += [f"{p.name}:{r}" for r in sorted(refs) if not re.search(r"@[0-9a-f]{40}$", r)]
        per_file[p.name] = checks
    return {
        "worker": "workflow_guard_worker",
        "ok": bool(files) and not problems,
        "files": len(files),
        "problems": problems,
        "mutable_action_refs": mutable_refs,
        "per_file": per_file,
    }


def test_registry_worker() -> dict:
    """시험 등록부 감사 — 새 워커가 시험 없이 들어오는 것(감사가 조용히 비는 것)을 막는다.

    GitHub 4코어 러너가 도는 validate.yml 은 `tests/` 전체를 발견해 실행한다. 워커를 늘리면서
    시험을 안 쓰면 그 감사는 CI 에서 한 번도 검증되지 않은 채 '초록불' 뒤에 숨는다.
    """
    tests_dir = ROOT / "tests"
    files = sorted(tests_dir.glob("test_*.py")) if tests_dir.exists() else []
    sources: dict[str, str] = {}
    for p in files:
        try:
            sources[p.name] = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            sources[p.name] = ""
    corpus = "\n".join(sources.values())
    missing = [w for w in ALL_WORKERS if w not in corpus]
    empty = [name for name, text in sources.items() if "class Test" not in text and "def test" not in text]
    dup_classes = sorted({m.group(1) for m in re.finditer(r"(?m)^class (Test\w+)", corpus)
                          if corpus.count(f"class {m.group(1)}") > 1})
    return {
        "worker": "test_registry_worker",
        "ok": len(files) >= 5 and not missing and not empty and not dup_classes,
        "test_files": len(files),
        "workers_covered": f"{len(ALL_WORKERS) - len(missing)}/{len(ALL_WORKERS)}",
        "uncovered_workers": missing,
        "empty_test_files": empty,
        "duplicate_class_names": dup_classes,
    }


SECRET_PATTERNS = (
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("hardcoded_password", re.compile(r"(?i)\b(?:password|passwd|pwd)\s*[:=]\s*[\"'][^\"'\s]{6,}[\"']")),
)


def secret_scan_worker() -> dict:
    """공개 저장소 전체에서 비밀값 모양(키·토큰·비밀번호)을 찾는다 — 한 번 새면 되돌릴 수 없다."""
    hits: list[str] = []
    scanned = 0
    for p in _iter_text_files():
        try:
            text = p.read_bytes().decode("utf-8", "ignore")
        except OSError:
            continue
        scanned += 1
        rel = str(p.relative_to(ROOT))
        for label, pat in SECRET_PATTERNS:
            if pat.search(text):
                hits.append(f"{rel}:{label}")
    return {
        "worker": "secret_scan_worker",
        "ok": not hits,
        "files_scanned": scanned,
        "patterns": len(SECRET_PATTERNS),
        "hits": hits[:10],
    }


def encoding_worker() -> dict:
    """텍스트 인코딩 위생: UTF-8 파손·NUL 은 실패, CRLF·마지막 개행 없음은 정보로 남긴다."""
    invalid: list[str] = []
    nul: list[str] = []
    crlf: list[str] = []
    no_final_newline: list[str] = []
    trailing_lines = 0
    for p in _iter_text_files():
        try:
            data = p.read_bytes()
        except OSError:
            continue
        rel = str(p.relative_to(ROOT))
        if b"\x00" in data:
            nul.append(rel)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            invalid.append(rel)
            continue
        if b"\r\n" in data:
            crlf.append(rel)
        if data and not data.endswith(b"\n"):
            no_final_newline.append(rel)
        trailing_lines += sum(1 for ln in text.splitlines() if ln.rstrip() != ln)
    return {
        "worker": "encoding_worker",
        "ok": not invalid and not nul,
        "invalid_utf8": invalid[:5],
        "nul_bytes": nul[:5],
        "crlf_files": crlf[:5],
        "no_final_newline": no_final_newline[:5],
        "trailing_whitespace_lines": trailing_lines,
    }


WARM_TYPES = {"rule", "decision", "state", "event"}


def warm_consistency_worker() -> dict:
    """WARM 색인 자체의 정합성: ID·태그 중복, 해석 불가 시각, 알 수 없는 종류, 시간 역행."""
    fields = _warm_fields()
    ids = [f[0] for f in fields]
    dup_ids = sorted({i for i in ids if ids.count(i) > 1})
    bad_stamp: list[str] = []
    bad_type: list[str] = []
    tags: list[str] = []
    stamps: list[tuple[str, datetime]] = []
    for f in fields:
        stamp = _parse_stamp(f[1].strip())
        if stamp is None:
            bad_stamp.append(f[0])
        else:
            stamps.append((f[0], stamp))
        if f[2].strip().lower() not in WARM_TYPES:
            bad_type.append(f[0])
        m = re.search(r"#([0-9a-f]{8,})\s*$", f[3])
        if m:
            tags.append(m.group(1))
    dup_tags = sorted({t for t in tags if tags.count(t) > 1})
    coverage = round(len(tags) / len(fields) * 100, 1) if fields else 0.0
    backjumps = [f"{a}->{b}" for (a, sa), (b, sb) in zip(stamps, stamps[1:])
                 if (sa - sb).days > 30]
    return {
        "worker": "warm_consistency_worker",
        "ok": bool(fields) and not dup_ids and not dup_tags and not bad_stamp and not bad_type,
        "items": len(fields),
        "duplicate_ids": dup_ids,
        "duplicate_tags": dup_tags,
        "bad_timestamps": bad_stamp[:5],
        "bad_types": bad_type[:5],
        "tag_coverage_pct": coverage,
        "chronology_backjumps": backjumps[:5],
    }


HUB_SOURCE = ROOT / "tools" / "AI-hub"
_SELFUPDATE_OFF = ("0", "off", "no", "false")
_spawn = subprocess.Popen  # 시험에서 바꿔 끼운다


def _hub_target() -> Path:
    return Path(os.environ.get("FOURAI_ROOT") or (Path.home() / "AI-hub")).expanduser()


def hub_selfupdate_worker() -> dict:
    """오라클 동기화(:05 · :35)가 돌리는 이 군단으로 허브 설치본을 저장소 main 에 맞춘다.

    SSH 배포 없이도 병합된 허브 코드가 다음 동기화에 설치본으로 간다. 교체 자체는 허브의
    `selfupdate`(임시 트리 시험 → 원자적 교체 → import 확인 → 실패 시 되돌림)가 맡는다.
    시험이 오래 걸릴 수 있어 분리된 백그라운드로 띄우고 바로 돌아온다(동기화 시간 제한 밖).
    끄기: 환경변수 FOURAI_SELFUPDATE=0, 또는 설치본에 STOPPED · NO_SELFUPDATE 파일.
    """
    base = {"worker": "hub_selfupdate_worker", "ok": True}
    target = _hub_target()
    if not ((target / "ai_hub_cli.py").is_file() and (target / "config.json").is_file()):
        return {**base, "action": "not_installed"}
    if (os.environ.get("FOURAI_SELFUPDATE", "1").strip().lower() in _SELFUPDATE_OFF
            or (target / "STOPPED").exists() or (target / "NO_SELFUPDATE").exists()):
        return {**base, "action": "disabled"}
    if not (HUB_SOURCE / "ai_hub_cli.py").is_file():
        return {**base, "ok": False, "action": "no_source"}
    if str(HUB_SOURCE) not in sys.path:
        sys.path.insert(0, str(HUB_SOURCE))
    from ai_hub import selfupdate as SU  # noqa: E402 - 허브 코드는 이 저장소 사본에서 읽는다

    plan = SU.plan(HUB_SOURCE, target)
    info = {"build": SU.build_id(target), "source_build": SU.build_id(HUB_SOURCE),
            "changed": len(plan["changed"])}
    if plan["missing_source"]:
        return {**base, "ok": False, "action": "no_source", **info}
    if not plan["changed"]:
        return {**base, "action": "none", **info}
    cmd = [sys.executable, "-B", str(HUB_SOURCE / "ai_hub_cli.py"), "selfupdate",
           "--source", str(HUB_SOURCE), "--target", str(target), "--restart-serve"]
    if shutil.which("timeout"):
        cmd = ["timeout", "900"] + cmd
    if shutil.which("nice"):
        cmd = ["nice", "-n", "19"] + cmd
    try:
        with open(target / "selfupdate.log", "a", encoding="utf-8") as log:
            _spawn(cmd, cwd=str(target), stdin=subprocess.DEVNULL, stdout=log,
                   stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as exc:
        return {**base, "ok": False, "action": "spawn_failed", "error": type(exc).__name__, **info}
    return {**base, "action": "started", **info}


PARALLEL_WORKERS = (
    "integrity_worker", "search_worker", "privacy_worker", "protocol_worker",
    "memory_reinforce_worker", "backup_audit_worker", "rule_conflict_worker", "web_scout_worker",
    "drift_worker", "repo_scan_worker",
    "workflow_guard_worker", "test_registry_worker", "secret_scan_worker", "encoding_worker",
    "warm_consistency_worker", "hub_selfupdate_worker",
)
ALL_WORKERS = PARALLEL_WORKERS + ("squad_telemetry_worker", "dashboard_worker")


def squad_telemetry_worker(prior_results: list[dict]) -> dict:
    """전체 워커의 실행 시간·성공률·커버리지를 요약하고 docs/telemetry.json 에 이력을 남긴다."""
    names = [r["worker"] for r in prior_results]
    missing = [n for n in PARALLEL_WORKERS if n not in names]
    ok_count = sum(1 for r in prior_results if r["ok"])
    total = len(prior_results) or 1
    success_rate = round(ok_count / total * 100, 1)
    durations = {r["worker"]: float(r.get("duration_ms", 0.0)) for r in prior_results}
    slowest = max(durations, key=durations.get) if durations else None
    coverage = f"{len(set(names) & set(PARALLEL_WORKERS))}/{len(PARALLEL_WORKERS)}"

    snapshot = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workers_expected": len(ALL_WORKERS),
        "workers_reported": len(prior_results) + 2,   # 이 워커 + 뒤따르는 dashboard 워커
        "success_rate_pct": success_rate,
        "total_ms": round(sum(durations.values()), 1),
        "slowest": slowest,
        "slowest_ms": durations.get(slowest) if slowest else None,
        "coverage": coverage,
    }
    docs_dir = ROOT / "docs"
    telemetry_path = docs_dir / "telemetry.json"
    history: list = []
    if telemetry_path.exists():
        try:
            history = json.loads(telemetry_path.read_text(encoding="utf-8")).get("history", [])
        except (OSError, ValueError):
            history = []
    history = (history + [snapshot])[-60:]
    try:
        docs_dir.mkdir(exist_ok=True)
        telemetry_path.write_text(
            json.dumps({"updated": snapshot["at"], "latest": snapshot, "history": history},
                       ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass

    return {
        "worker": "squad_telemetry_worker",
        "ok": not missing and ok_count == len(prior_results),
        "workers_expected": len(ALL_WORKERS),
        "workers_reported": len(prior_results) + 2,   # 이 워커 + 뒤따르는 dashboard 워커
        "success_rate_pct": success_rate,
        "ok_count": f"{ok_count}/{len(prior_results)}",
        "coverage": coverage,
        "missing": missing,
        "total_ms": snapshot["total_ms"],
        "slowest": slowest,
        "slowest_ms": snapshot["slowest_ms"],
        "history_points": len(history),
    }


def dashboard_worker(prior_results: list[dict]) -> dict:
    """Generates a mobile iOS-style virtual dashboard HTML (docs/index.html) for GitHub Pages / preview."""
    docs_dir = ROOT / "docs"
    docs_dir.mkdir(exist_ok=True)
    out = docs_dir / "index.html"
    rows_html = "\n".join(
        f"<tr><td>{r['worker']}</td><td>{'OK' if r['ok'] else 'FAIL'}</td>"
        f"<td>{r.get('reinforce_score', '-')}</td>"
        f"<td>{r.get('duration_ms', '-')}</td></tr>"
        for r in prior_results
    )
    telemetry = next((r for r in prior_results if r.get("worker") == "squad_telemetry_worker"), {})
    ok_count = sum(1 for r in prior_results if r["ok"])
    rate = round(ok_count / max(len(prior_results), 1) * 100, 1)
    html = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pickle AI · Shared Memory Status</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#f2f2f7;margin:0;padding:16px;color:#1c1c1e}}
.card{{background:#fff;border-radius:16px;padding:16px;box-shadow:0 2px 10px rgba(0,0,0,.05);max-width:480px;margin:auto}}
h1{{font-size:18px;margin:0 0 8px}}
.meta{{font-size:13px;color:#636366;margin:0 0 12px}}
.kpi{{display:flex;gap:8px;margin:0 0 12px}}
.kpi div{{flex:1;background:#f2f2f7;border-radius:12px;padding:10px;text-align:center;font-size:12px;color:#636366}}
.kpi b{{display:block;font-size:20px;color:#1c1c1e;margin-top:2px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
td,th{{padding:8px 4px;border-bottom:1px solid #e5e5ea;text-align:left}}
</style></head><body><div class="card">
<h1>🛡️ Pickle AI · {len(ALL_WORKERS)}-Worker GitHub Squad</h1>
<p class="meta">Cores: {os.cpu_count()} · Updated: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}</p>
<div class="kpi"><div>성공률<b>{rate}%</b></div><div>소요<b>{telemetry.get('total_ms', '-')}ms</b></div><div>커버리지<b>{telemetry.get('coverage', '-')}</b></div></div>
<table><tr><th>Worker</th><th>Status</th><th>기억 점수</th><th>ms</th></tr>{rows_html}</table>
</div></body></html>"""
    out.write_text(html, encoding="utf-8")
    return {
        "worker": "dashboard_worker",
        "ok": out.exists() and out.stat().st_size > 200,
        "output": "docs/index.html",
        "bytes": out.stat().st_size,
    }


WORKER_TIMEOUT = float(os.environ.get("PICKLE_SQUAD_WORKER_TIMEOUT", "90"))
SQUAD_MODE = os.environ.get("PICKLE_SQUAD_MODE", "process").strip().lower()


def _timed(fn, *args) -> dict:
    start = time.perf_counter()
    result = fn(*args)
    result["duration_ms"] = round((time.perf_counter() - start) * 1000, 1)
    return result


def _run_named(name: str) -> dict:
    """자식 프로세스에서 워커를 이름으로 찾아 실행한다(함수 객체 대신 문자열만 넘겨 피클 안전)."""
    start = time.perf_counter()
    result = globals()[name]()
    result["duration_ms"] = round((time.perf_counter() - start) * 1000, 1)
    return result


def _runner_mem_gb():
    try:
        m = re.search(r"MemTotal:\s+(\d+) kB", Path("/proc/meminfo").read_text())
        return round(int(m.group(1)) / 1048576, 1) if m else None
    except (OSError, ValueError, AttributeError):
        return None


def _collect_results(futs, timeout: float, results: list[dict]) -> None:
    done, not_done = concurrent.futures.wait(futs, timeout=timeout)
    for fut in done:
        try:
            results.append(fut.result())
        except Exception as exc:  # noqa: BLE001 - 워커 하나의 사고가 전체를 막지 않는다
            results.append({"worker": futs[fut], "ok": False,
                            "error": f"{type(exc).__name__}: {exc}"[:200]})
    for fut in not_done:
        results.append({"worker": futs[fut], "ok": False, "duration_ms": timeout * 1000,
                        "timeout": True})


def _run_workers(workers: list, timeout: float, mode: str) -> tuple[list[dict], str]:
    """4코어 러너 최적화: 기본은 프로세스 병렬(코어 수만큼 동시), 실패하면 스레드로 되돌아간다.

    워커 대부분이 difflib·정규식·sqlite 같은 CPU 작업이라 GIL 에 묶인다 — 프로세스로 나눠야
    코어가 실제로 쓴다. 네트워크 대기(web_scout)도 다른 프로세스라 서로를 막지 않는다.
    """
    cores = max(os.cpu_count() or 1, 1)
    results: list[dict] = []
    if mode == "process" and cores > 1:
        try:
            pool = concurrent.futures.ProcessPoolExecutor(max_workers=min(len(workers), cores))
        except (OSError, ValueError, NotImplementedError):
            pool = None
        if pool is not None:
            try:
                futs = {pool.submit(_run_named, fn.__name__): fn.__name__ for fn in workers}
                _collect_results(futs, timeout, results)
                return results, "process"
            except concurrent.futures.process.BrokenProcessPool:
                results = []
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=min(len(workers), max(cores * 2, 4))) as pool:
        futs = {pool.submit(_timed, fn): fn.__name__ for fn in workers}
        _collect_results(futs, timeout, results)
    return results, "thread"


def run_squad(mode: str | None = None) -> dict:
    t0 = time.perf_counter()
    workers = [integrity_worker, search_worker, privacy_worker, protocol_worker,
               memory_reinforce_worker, backup_audit_worker, rule_conflict_worker, web_scout_worker,
               drift_worker, repo_scan_worker,
               workflow_guard_worker, test_registry_worker, secret_scan_worker, encoding_worker,
               warm_consistency_worker, hub_selfupdate_worker]
    chosen = (mode or SQUAD_MODE).strip().lower()
    if chosen not in {"process", "thread"}:
        chosen = "thread"
    results, used_mode = _run_workers(workers, WORKER_TIMEOUT, chosen)
    results.append(_timed(squad_telemetry_worker, list(results)))
    results.append(_timed(dashboard_worker, list(results)))
    results.sort(key=lambda r: r["worker"])
    all_ok = all(r["ok"] for r in results)
    return {
        "commander": "Pickle AI (물과태양)",
        "runner_cores": os.cpu_count(),
        "runner_mem_gb": _runner_mem_gb(),
        "mode": used_mode,
        "parallel_slots": min(len(workers), max(os.cpu_count() or 1, 1)),
        "workers_total": len(results),
        "all_ok": all_ok,
        "elapsed_secs": round(time.perf_counter() - t0, 4),
        "workers": results,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Pickle AI 병렬 감사 군단")
    parser.add_argument("--json", action="store_true", help="JSON 으로 출력(기본과 같음)")
    parser.add_argument("--mode", choices=("process", "thread"), default=None,
                        help="병렬 방식(기본 process, 4코어 러너 최적)")
    parser.add_argument("--timeout", type=float, default=None, help="워커 하나의 상한(초)")
    args = parser.parse_args()
    if args.timeout and args.timeout > 0:
        WORKER_TIMEOUT = args.timeout
    report = run_squad(args.mode)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["all_ok"] else 1)
