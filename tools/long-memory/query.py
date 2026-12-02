#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""색인 조회 — WARM(shard 포함)을 병렬로 훑고, 이긴 항목의 COLD 원문까지 병렬로 꺼낸다.

사용:
  python3 external-memory/tools/query.py "종료되기 전까지"          # 색인만(기본)
  python3 external-memory/tools/query.py "말투" --cold             # 색인 + 원문 줄까지
  python3 external-memory/tools/query.py "ALL_MEMORY" --json
  python3 external-memory/tools/query.py "말투" --max-secs 2       # 속도 상한(넘으면 경고)

목표: 색인 조회 2초 이내. shard 가 늘어도 병렬이라 조회 시간이 선형으로 늘지 않는다.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C


def shards() -> list[Path]:
    files = [C.WARM] if C.WARM.exists() else []
    if C.WARM_DIR.exists():
        # 50~100년 보존 구조: warm/<10년대>s/WARM-<연>.tsv (하위 폴더까지 훑는다)
        files.extend(sorted(C.WARM_DIR.rglob("*.tsv")))
    if C.COLD_DIR.exists():
        files.extend(sorted(C.COLD_DIR.glob("*.tsv")))
    return files


def scan(path: Path, needle: str, use_regex: bool = False, include_superseded: bool = False) -> list[dict]:
    hits = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return hits
    pat = re.compile(needle, re.IGNORECASE) if use_regex else None
    for line in text.splitlines():
        matched = bool(pat.search(line)) if pat else (needle in line)
        if line.count("|") >= 4 and re.match(r"^[A-Z]-\d{4}\|", line) and matched:
            p = line.split("|")
            if not include_superseded and "[SUPERSEDED" in p[3]:
                continue
            hits.append({"id": p[0], "ts": p[1], "type": p[2], "text": p[3], "where": p[4],
                         "shard": path.name})
    return hits


def resolve(where: str) -> tuple[Path | None, str, str]:
    """where → (실제 파일, anchor, 문제). """
    if not where or where == "-":
        return None, "", "위치 없음"
    target, _, anchor = where.partition("#")
    path = C.ROOT / target
    if not path.exists():
        alt = C.EM / target
        path = alt if alt.exists() else path
    if not path.exists():
        return None, anchor, f"파일 없음: {target}"
    return path, anchor, ""


def lines_for(where: str, needle: str, limit: int = 3, use_regex: bool = False) -> dict:
    path, anchor, problem = resolve(where)
    if path is None:
        return {"where": where, "ok": False, "error": problem, "lines": []}
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        return {"where": where, "ok": False, "error": str(exc), "lines": []}
    start = 0
    if anchor.startswith("§"):
        pat = f"## {anchor[1:]}."
        start = next((i for i, ln in enumerate(lines) if ln.startswith(pat)), 0)
    elif anchor.startswith("L"):
        start = max(0, int(re.sub(r"\D", "", anchor) or 1) - 2)
    elif anchor:
        key = anchor.strip("[]")
        start = next((i for i, ln in enumerate(lines) if key and key in ln), 0)
    pat = re.compile(needle, re.IGNORECASE) if use_regex else None
    found = [f"{i + 1}: {ln.strip()[:160]}" for i, ln in enumerate(lines)
             if (pat.search(ln) if pat else (needle in ln))][:limit]
    if not found:
        found = [f"{start + 1}: {ln.strip()[:160]}" for ln in lines[start:start + limit]]
    return {"where": where, "ok": True, "file": str(path.relative_to(C.ROOT)),
            "anchor_line": start + 1, "matches": len(found), "lines": found}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("needle")
    ap.add_argument("--cold", action="store_true", help="색인 항목의 원문 줄까지 꺼낸다")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-secs", type=float, default=C.INDEX_QUERY_MAX_SECS)
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--regex", action="store_true", help="정규식(대소문자 무시)으로 검색한다")
    ap.add_argument("--include-superseded", action="store_true", help="대체된 옛 규칙([SUPERSEDED])도 함께 조회")
    args = ap.parse_args(argv[1:])

    t0 = time.perf_counter()
    files = shards()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(2, min(16, len(files) + 2))) as pool:
        futures = [pool.submit(scan, f, args.needle, args.regex, args.include_superseded) for f in files]
        hits: list[dict] = []
        for fut in concurrent.futures.as_completed(futures):
            hits.extend(fut.result())
    # TypeRetrieve(arXiv 2608.22752): rule 타입을 결과 상단에 고정해 규칙 누락 방지
    hits.sort(key=lambda h: (h["type"] == "rule", h["ts"]), reverse=True)
    hits = hits[: args.limit]
    cold = []
    if args.cold and hits:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(hits))) as pool:
            cold = list(pool.map(lambda h: lines_for(h["where"], args.needle, use_regex=args.regex), hits))
    secs = time.perf_counter() - t0

    result = {"resultType": "complete" if hits else "not_found",
              "_meta": {"tool": "query.py", "protocol": "mcp-2026-07-28", "secs": round(secs, 3),
                        "shards": len(files), "over_limit": secs > args.max_secs},
              "needle": args.needle, "shards": [f.name for f in files], "hits": hits,
              "cold": cold, "secs": round(secs, 3), "limit_secs": args.max_secs,
              "over_limit": secs > args.max_secs}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(f"[query] '{args.needle}' · shard {len(files)}개 · {len(hits)}건 · {secs:.3f}s"
          + (f"  ⚠ 상한 {args.max_secs}s 초과" if result["over_limit"] else ""))
    for h in hits:
        print(f"  {h['id']} {h['ts'][:16]} {h['type']:8s} {h['text'][:90]}")
        print(f"       → {h['where']}")
    for c in cold:
        if not c["ok"]:
            print(f"  [원문 실패] {c['where']}: {c['error']}")
            continue
        print(f"  [원문] {c['file']}#{c['where'].split('#')[-1]}")
        for ln in c["lines"]:
            print(f"    {ln}")
    return 0 if hits else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
