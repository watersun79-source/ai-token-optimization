#!/usr/bin/env python3
"""GitHub 4-core 16GB Runner Parallel Worker Squad (Commanded by Pickle AI).

Runs 4 specialized lightweight workers in parallel using ThreadPoolExecutor:
1. integrity_worker: Verifies MANIFEST.json SHA-256 & HOT.md 2KB budget.
2. search_worker: Builds in-memory SQLite FTS5 + BM25 index over WARM.md.
3. privacy_worker: Scans public shared memory files for accidental PII leaks.
4. protocol_worker: Verifies RESTORE.md, SHARED_MEMORY.md, STATE.md presence & headers.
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


def dashboard_worker(prior_results: list[dict]) -> dict:
    """Generates a mobile iOS-style virtual dashboard HTML (docs/index.html) for GitHub Pages / preview."""
    docs_dir = ROOT / "docs"
    docs_dir.mkdir(exist_ok=True)
    out = docs_dir / "index.html"
    rows_html = "\n".join(
        f"<tr><td>{r['worker']}</td><td>{'OK' if r['ok'] else 'FAIL'}</td></tr>"
        for r in prior_results
    )
    html = f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pickle AI · Shared Memory Status</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#f2f2f7;margin:0;padding:16px;color:#1c1c1e}}
.card{{background:#fff;border-radius:16px;padding:16px;box-shadow:0 2px 10px rgba(0,0,0,.05);max-width:480px;margin:auto}}
h1{{font-size:18px;margin:0 0 8px}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
td,th{{padding:8px 4px;border-bottom:1px solid #e5e5ea;text-align:left}}
</style></head><body><div class="card">
<h1>🛡️ Pickle AI · 4-Core GitHub Squad</h1>
<p>Cores: {os.cpu_count()} · Updated: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}</p>
<table><tr><th>Worker</th><th>Status</th></tr>{rows_html}</table>
</div></body></html>"""
    out.write_text(html, encoding="utf-8")
    return {
        "worker": "dashboard_worker",
        "ok": out.exists() and out.stat().st_size > 200,
        "output": "docs/index.html",
        "bytes": out.stat().st_size,
    }


def run_squad() -> dict:
    t0 = time.perf_counter()
    workers = [integrity_worker, search_worker, privacy_worker, protocol_worker, web_scout_worker]
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(fn) for fn in workers]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())
    results.append(dashboard_worker(results))
    results.sort(key=lambda r: r["worker"])
    all_ok = all(r["ok"] for r in results)
    return {
        "commander": "Pickle AI (물과태양)",
        "runner_cores": os.cpu_count(),
        "all_ok": all_ok,
        "elapsed_secs": round(time.perf_counter() - t0, 4),
        "workers": results,
    }


if __name__ == "__main__":
    report = run_squad()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["all_ok"] else 1)
