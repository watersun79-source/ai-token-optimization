#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""1년 후 꺼내기 시험 — HOT 에 없는 내용을 색인만 보고 COLD 원문에서 찾아낸다.

사용:
  python3 external-memory/tools/retrieval_test.py            # 기본 케이스
  python3 external-memory/tools/retrieval_test.py --json

케이스 형식(JSON 배열): [{"label":..,"needle":..,"expect":..,"verify":"content|exists"}]
  needle = 색인에서 찾을 검색어. expect = 원문에 반드시 있어야 하는 문장(정답 확인).
  verify=exists 면 파일 존재만 확인한다(본문 읽기 권한이 없는 memory/ 쪽 일지).
  needle 이 HOT 에 이미 있으면 '시험 무효(HOT에 있음)'로 표시한다 — HOT 만으로 답할 수 있으면 시험이 아니다.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import query

DEFAULT_CASES = Path(__file__).resolve().parent / "retrieval-cases.json"


def run_case(case: dict, hot_text: str) -> dict:
    t0 = time.perf_counter()
    needle, expect = case["needle"], case.get("expect") or case["needle"]
    mode = case.get("verify", "content")
    if needle in hot_text:
        return {"label": case["label"], "ok": None, "why": "시험 무효 — HOT 에 이미 있음",
                "secs": round(time.perf_counter() - t0, 3)}

    hits = []
    for f in query.shards():
        hits.extend(query.scan(f, needle))
    hits.sort(key=lambda h: h["ts"], reverse=True)
    tried = []
    for h in hits[:6]:
        where = h["where"]
        tried.append(f"{h['id']}→{where}")
        path, _anchor, _problem = query.resolve(where)
        if path is None:
            continue
        if mode == "exists":
            if path.exists() and expect in where:
                return {"label": case["label"], "ok": True, "id": h["id"], "where": where,
                        "file": str(path.relative_to(C.ROOT)), "hits": len(hits), "tried": tried,
                        "verified": "파일 존재(본문은 read_file로 확인)",
                        "secs": round(time.perf_counter() - t0, 3)}
            continue
        try:
            body = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if expect in body:
            return {"label": case["label"], "ok": True, "id": h["id"], "where": where,
                    "file": str(path.relative_to(C.ROOT)), "hits": len(hits), "tried": tried,
                    "verified": "본문 문장 일치", "secs": round(time.perf_counter() - t0, 3)}
    return {"label": case["label"], "ok": False, "why": "색인→원문에서 정답을 못 찾음",
            "hits": len(hits), "tried": tried, "secs": round(time.perf_counter() - t0, 3)}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(DEFAULT_CASES))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv[1:])
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    hot_text = C.HOT.read_text(encoding="utf-8") if C.HOT.exists() else ""
    t0 = time.perf_counter()
    results = [run_case(c, hot_text) for c in cases]
    total = time.perf_counter() - t0
    passed = sum(1 for r in results if r["ok"] is True)
    valid = sum(1 for r in results if r["ok"] is not None)
    out = {"results": results, "passed": passed, "valid_cases": valid, "total_secs": round(total, 3),
           "max_case_secs": max((r["secs"] for r in results), default=0)}
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "OK  " if r["ok"] is True else ("SKIP" if r["ok"] is None else "FAIL")
            print(f" {mark} {r['label']:<30s} {r['secs']:.3f}s  {r.get('where') or r.get('why', '')}")
        print(f"[retrieval] {passed}/{valid} 통과 (무효 {len(results) - valid}) · "
              f"총 {total:.3f}s · 최대 {out['max_case_secs']:.3f}s")
    return 0 if valid and passed == valid else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
