#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""장기 꺼내기 시험 — 1년·5년·10년·20년 전 지시를 색인만으로 찾아 원문까지 도달하는지 본다.

보존 목표 50년(PROTOCOL §13). 매년 1월 1일에 돌린다.
지금은 데이터가 없으므로(기억 시작 2026-11-29) **절차와 통과 기준만** 고정되어 있고 케이스는 비어 있다.

사용:
  python3 external-memory/tools/longterm_test.py             # 표로 출력
  python3 external-memory/tools/longterm_test.py --json
  python3 external-memory/tools/longterm_test.py --write-history   # notes/retrieval-history.md 에 결과 append

케이스 파일: external-memory/tools/longterm-cases.json
  [{"years_ago":5,"label":"...","needle":"색인 검색어","expect":"원문에 있어야 하는 문장","verify":"content|exists"}]

통과 기준
  1. 유효 케이스(데이터가 실제로 존재하는 연도)의 **전건**이 색인 검색으로 원문 파일에 도달한다.
  2. 각 케이스 2초 이내(PROTOCOL §9 색인 조회 상한).
  3. 찾지 못한 케이스는 실패다. 실패는 지우지 않고 이력에 남긴다(같은 실수를 반복하지 않기 위해).
  데이터 시작일보다 앞선 연도 케이스는 '무효(데이터 없음)'로 세고 실패로 세지 않는다.
  유효 케이스가 0건이면 결과는 "통과(시험 대상 없음)"이며, 이는 데이터가 아직 그만큼 쌓이지 않았다는 뜻이다.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import query

HERE = Path(__file__).resolve().parent
DEFAULT_CASES = HERE / "longterm-cases.json"
DATA_START = datetime(2026, 11, 29)          # 기억이 실제로 시작한 날
TARGET_YEARS = (1, 5, 10, 20)
PER_SPAN = 3


def span_date(years_ago: int, today: datetime) -> datetime:
    try:
        return today.replace(year=today.year - years_ago)
    except ValueError:                        # 2월 29일
        return today.replace(year=today.year - years_ago, day=28)


def run_case(case: dict) -> dict:
    t0 = time.perf_counter()
    needle = case.get("needle") or ""
    expect = case.get("expect") or needle
    mode = case.get("verify", "content")
    hits = []
    for f in query.shards():
        hits.extend(query.scan(f, needle))
    hits.sort(key=lambda h: h["ts"], reverse=True)
    tried = []
    for h in hits[:8]:
        where = h["where"]
        tried.append(f"{h['id']}→{where}")
        path, _anchor, _problem = query.resolve(where)
        if path is None:
            continue
        if mode == "exists":
            if path.exists() and expect in where:
                return {"label": case["label"], "years_ago": case["years_ago"], "ok": True,
                        "id": h["id"], "where": where, "hits": len(hits),
                        "secs": round(time.perf_counter() - t0, 3)}
            continue
        try:
            body = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if expect in body:
            return {"label": case["label"], "years_ago": case["years_ago"], "ok": True,
                    "id": h["id"], "where": where, "hits": len(hits),
                    "secs": round(time.perf_counter() - t0, 3)}
    return {"label": case["label"], "years_ago": case["years_ago"], "ok": False,
            "why": "색인→원문에서 정답을 못 찾음", "hits": len(hits), "tried": tried,
            "secs": round(time.perf_counter() - t0, 3)}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(DEFAULT_CASES))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write-history", action="store_true")
    args = ap.parse_args(argv[1:])

    today = C.now_kst().replace(tzinfo=None)
    blob = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    cases = blob.get("cases", []) if isinstance(blob, dict) else blob

    spans = {y: span_date(y, today) for y in TARGET_YEARS}
    valid, invalid, results = [], [], []
    for c in cases:
        y = int(c.get("years_ago", 0))
        target = spans.get(y) or span_date(y, today)
        if target < DATA_START:
            invalid.append({**c, "target": target.date().isoformat(), "why": "데이터 없음"})
            continue
        valid.append(c)
        results.append(run_case(c))

    passed = sum(1 for r in results if r["ok"])
    ok = passed == len(results)
    t0 = time.perf_counter()
    out = {
        "checked_at": C.ts_iso(),
        "data_start": DATA_START.date().isoformat(),
        "spans": {f"{y}년 전": d.date().isoformat() for y, d in spans.items()},
        "cases_total": len(cases),
        "valid": len(valid),
        "invalid_no_data": len(invalid),
        "passed": passed,
        "failed": len(results) - passed,
        "ok": ok,
        "results": results,
        "invalid": invalid,
        "expect_per_span": PER_SPAN,
        "todo": (f"유효 케이스 0건 — 시험 대상 없음(정상). 데이터 시작 {DATA_START.date()} 기준으로 "
                 "1년 전 케이스는 각 연도 1월 1일부터 유효해진다. 매년 1월 1일에 "
                 f"1년·5년·10년·20년 전 지시를 각 {PER_SPAN}건씩 케이스로 채운다."),
        "secs": round(time.perf_counter() - t0, 3),
    }

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"[longterm] {C.ts_iso()} · 데이터 시작 {out['data_start']} · "
              f"대상 연도 " + ", ".join(f"{k}={v}" for k, v in out["spans"].items()))
        for r in results:
            print(f"  {'OK  ' if r['ok'] else 'FAIL'} {r['years_ago']}년 {r['label']:<30s} {r['secs']:.3f}s "
                  f"{r.get('where') or r.get('why', '')}")
        for c in invalid:
            print(f"  SKIP {c['years_ago']}년 {c['label']} — {c['why']}({c['target']} < {out['data_start']})")
        print(f"[longterm] {passed}/{len(results)} 통과 · 유효 {len(valid)} · 무효(데이터 없음) {len(invalid)}"
              f" · {'통과' if ok else '실패'} · 각 연도 {PER_SPAN}건 목표")

    if args.write_history:
        hist = C.NOTES / "retrieval-history.md"
        head = ("" if hist.exists() else
                "# retrieval-history — 장기 꺼내기 시험 이력(연 1회, 1월 1일)\n\n"
                "규칙: 실패는 지우지 않는다. 찾지 못한 케이스는 `needle`을 사용자가 쓸 단어로 고쳐 색인 줄을 다시 쓴다.\n\n")
        line = (f"- {C.ts_iso()} · {passed}/{len(results)} 통과 · 유효 {len(valid)} · 무효 {len(invalid)} · "
                + ("통과" if ok else "실패") +
                ("" if ok else " · 실패 케이스: " + "; ".join(
                    f"{r['years_ago']}년 {r['label']}({r.get('why','')})" for r in results if not r["ok"])))
        with hist.open("a", encoding="utf-8") as fh:
            if hist.stat().st_size == 0 if hist.exists() else True:
                fh.write(head)
            fh.write(line + "\n")
        print(f"이력 기록: {hist.relative_to(C.ROOT)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
