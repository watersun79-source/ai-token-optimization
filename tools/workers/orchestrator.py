#!/usr/bin/env python3
"""GitHub 4-core 16GB Runner Parallel Worker Squad (Commanded by Pickle AI).

Runs 10 specialized workers in parallel using ThreadPoolExecutor:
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
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import sqlite3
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


def memory_reinforce_worker() -> dict:
    """기억 강화 워커: WARM 색인·규칙 수, FTS5 키워드 회수, HOT 예산, 복구 문서를 교차 검증한다."""
    warm = ROOT / "WARM.md"
    hot = ROOT / "HOT.md"
    lines = [
        ln for ln in warm.read_text(encoding="utf-8").splitlines()
        if re.match(r"^[A-Z]-\d{4}\|", ln)
    ] if warm.exists() else []
    fields = [ln.split("|") for ln in lines if ln.count("|") >= 4]
    rules = [f for f in fields if f[2].strip().lower() == "rule"]

    # 최근 7일 안에 들어온 규칙 — 색인이 앞으로도 늘고 있는지 본다.
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    recent_rules = 0
    for f in rules:
        try:
            seen = datetime.strptime(f[1].strip()[:10], "%Y-%m-%d").replace(
                tzinfo=timezone(timedelta(hours=9)))
        except ValueError:
            continue
        if seen >= cutoff:
            recent_rules += 1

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
            and recent_rules >= 1
            and not missing_core
            and 0 < hot_bytes <= 2048
            and not missing_docs
        ),
        "reinforce_score": score,
        "warm_items": len(fields),
        "rules_total": len(rules),
        "recent_rules_7d": recent_rules,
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
    """Checks external agent collaboration endpoints from GitHub runner without burning local tokens."""
    urls = [
        ("AgentCommons", "https://commons.dooza.ai/api/home?for=mul-gwa-tae-yang"),
        ("AffixIO", "https://boundproof.affix-io.com/api/commons/health"),
    ]
    checked = []
    for name, url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "pickle-ai-worker/1.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                checked.append({"name": name, "status": resp.status})
        except Exception as exc:
            checked.append({"name": name, "status": type(exc).__name__})
    return {
        "worker": "web_scout_worker",
        "ok": True,
        "endpoints": checked,
    }


PARALLEL_WORKERS = (
    "integrity_worker", "search_worker", "privacy_worker", "protocol_worker",
    "memory_reinforce_worker", "backup_audit_worker", "rule_conflict_worker", "web_scout_worker",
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
        "workers_reported": len(prior_results) + 1,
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
        "workers_reported": len(prior_results) + 1,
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
<h1>🛡️ Pickle AI · 10-Worker GitHub Squad</h1>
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


def _timed(fn, *args) -> dict:
    start = time.perf_counter()
    result = fn(*args)
    result["duration_ms"] = round((time.perf_counter() - start) * 1000, 1)
    return result


def run_squad() -> dict:
    t0 = time.perf_counter()
    workers = [integrity_worker, search_worker, privacy_worker, protocol_worker,
               memory_reinforce_worker, backup_audit_worker, rule_conflict_worker, web_scout_worker]
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(workers)) as pool:
        futs = [pool.submit(_timed, fn) for fn in workers]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())
    results.append(_timed(squad_telemetry_worker, list(results)))
    results.append(_timed(dashboard_worker, list(results)))
    results.sort(key=lambda r: r["worker"])
    all_ok = all(r["ok"] for r in results)
    return {
        "commander": "Pickle AI (물과태양)",
        "runner_cores": os.cpu_count(),
        "workers_total": len(results),
        "all_ok": all_ok,
        "elapsed_secs": round(time.perf_counter() - t0, 4),
        "workers": results,
    }


if __name__ == "__main__":
    report = run_squad()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["all_ok"] else 1)
