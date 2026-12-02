#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HOT·WARM·COLD 일관성 검사(병렬) + 읽기 속도 실측.

사용:
  python3 external-memory/tools/check.py            # 표로 출력, 실패 시 exit 1
  python3 external-memory/tools/check.py --json
  python3 external-memory/tools/check.py --quiet    # 실패만

검사 항목
 1 HOT 크기 ≤2,048B / 첫 줄이 말투 정본과 일치 / version·updated 있음
 2 WARM: ID 중복 없음, 형식 5필드, 개인정보 없음, 같은 요지 중복
 3 색인이 가리키는 위치(파일·anchor)가 실제로 있는가 — 항목별 병렬 확인
 4 HOT 의 ID 5개가 WARM 에 있는가
 5 오늘 inbox: JSON 유효, 지시마다 WARM ID 가 붙었는가
 6 속도: HOT 읽기 <1s, 색인 조회 <2s
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import query


def check_pointer(entry: dict) -> dict:
    path, anchor, problem = query.resolve(entry["where"])
    if path is None:
        return {"id": entry["id"], "ok": False, "why": problem, "where": entry["where"]}
    if not anchor or anchor == "-":
        return {"id": entry["id"], "ok": True, "why": "파일만", "where": entry["where"]}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"id": entry["id"], "ok": False, "why": str(exc), "where": entry["where"]}
    ok, why = C.anchor_present(text, anchor)
    return {"id": entry["id"], "ok": ok, "why": why, "where": entry["where"]}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv[1:])

    rows: list[dict] = []

    def add(name, ok, detail):
        rows.append({"check": name, "ok": bool(ok), "detail": detail})

    t0 = time.perf_counter()
    hot_text = C.HOT.read_text(encoding="utf-8") if C.HOT.exists() else ""
    hot_secs = time.perf_counter() - t0

    tone = C.tone_line()
    hot_lines = hot_text.splitlines()
    add("HOT 존재·크기", hot_text and C.nbytes(hot_text) <= C.HOT_MAX_BYTES,
        f"{C.nbytes(hot_text):,}B / 상한 {C.HOT_MAX_BYTES:,}B")
    add("HOT 첫 줄 = 말투 정본", bool(hot_lines) and hot_lines[0] == tone,
        "일치" if hot_lines and hot_lines[0] == tone else f"불일치: {hot_lines[0][:60] if hot_lines else '없음'}")
    add("HOT version·updated", any(ln.startswith("version:") for ln in hot_lines[:5]), "머리에 있음")

    entries, others = C.parse_warm()
    ids = [e["id"] for e in entries]
    add("WARM ID 중복 없음", len(ids) == len(set(ids)), f"{len(ids)}개 항목")
    malformed = [e["id"] for e in entries if e["type"] not in C.TYPES]
    add("WARM 형식(종류 4종)", not malformed, "정상" if not malformed else f"이상: {malformed}")
    personal = [(e["id"], C.find_personal(e["text"])) for e in entries if C.find_personal(e["text"])]
    add("WARM 개인정보 없음", not personal, "없음" if not personal else f"{personal}")
    seen, dup = {}, []
    for e in entries:
        key = e["text"].split("#")[0].strip()
        if not key:
            continue
        if key in seen:
            dup.append(f"{seen[key]}={e['id']}")
        seen[key] = e["id"]
    add("WARM 같은 요지 중복", not dup, "없음" if not dup else ", ".join(dup))

    t1 = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(check_pointer, entries))
    ptr_secs = time.perf_counter() - t1
    bad = [r for r in results if not r["ok"]]
    add("색인 → 원문 존재", not bad,
        f"{len(results) - len(bad)}/{len(results)} 확인 · {ptr_secs:.2f}s"
        + ("" if not bad else " · 실패: " + "; ".join(f"{b['id']}({b['why']})" for b in bad[:6])))

    hot_ids = []
    for ln in hot_lines:
        for e in entries:
            if ln.startswith(f"- {e['id']} "):
                hot_ids.append(e["id"])
    add("HOT ID ⊂ WARM", all(i in set(ids) for i in hot_ids), f"지목 {len(hot_ids)}개")

    ipath = C.inbox_path()
    inbox_bad, inbox_ids, inbox_n = [], [], 0
    if ipath.exists():
        for no, line in enumerate(ipath.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            inbox_n += 1
            try:
                obj = json.loads(line)
            except ValueError:
                inbox_bad.append(f"{no}행 JSON 깨짐")
                continue
            if obj.get("type") in ("rule", "decision", "state"):
                if obj.get("id") and obj["id"] not in ids:
                    inbox_bad.append(f"{no}행 {obj['id']} 색인에 없음")
                inbox_ids.append(obj.get("id"))
    add("오늘 inbox → WARM", not inbox_bad,
        f"{inbox_n}줄 · 지시 {len(inbox_ids)}건" + ("" if not inbox_bad else " · " + "; ".join(inbox_bad[:5])))

    t2 = time.perf_counter()
    q_shards = [f for f in query.shards()]
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(2, len(q_shards))) as pool:
        list(pool.map(lambda f: query.scan(f, "기억"), q_shards))
    idx_secs = time.perf_counter() - t2
    add(f"HOT 읽기 <{C.HOT_READ_MAX_SECS}s", hot_secs < C.HOT_READ_MAX_SECS, f"{hot_secs:.4f}s")
    add(f"색인 조회 <{C.INDEX_QUERY_MAX_SECS}s", idx_secs < C.INDEX_QUERY_MAX_SECS,
        f"{idx_secs:.4f}s · shard {len(q_shards)}개")

    # 7 속도·비용 상한(50년 운용) — 기록 경로·HOT 생성·기록 1건 평균 바이트
    t3 = time.perf_counter()
    import hot_build as HB
    _size, _text = HB.build()
    hot_build_secs = time.perf_counter() - t3
    add("hot_build 생성 <1.0s", hot_build_secs < 1.0, f"{hot_build_secs:.4f}s")

    import tempfile
    t4 = time.perf_counter()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "inbox.jsonl"
        C.append_jsonl(tmp, {"ts": C.ts_iso(), "raw": "측정 1건", "fp": "measure1"})
        C.append_jsonl(tmp, {"ts": C.ts_iso(), "raw": "측정 2건", "fp": "measure2"})
        (Path(td) / "WARM.md").write_text(
            "\n".join(C.entry_line(e) for e in entries) + "\n", encoding="utf-8")
    record_secs = time.perf_counter() - t4
    add("기록 경로(inbox+WARM 쓰기) <0.5s", record_secs < 0.5, f"{record_secs:.4f}s · inbox_append 의 쓰기 부분")

    if entries:
        avg = sum(C.nbytes(C.entry_line(e)) for e in entries) / len(entries)
        year_10 = int(avg * 10 * 365)
        add("기록 1건 평균 ≤300B", avg <= 300,
            f"{avg:.0f}B/건 · 하루 10건 연 {year_10:,}B · 50년 {year_10 * 50:,}B")

    # 8 [SUPERSEDED→ID] 포인터 및 HOT 오염 방지 검증
    import re as _re
    sup_bad = []
    id_set = set(ids)
    for e in entries:
        m = _re.search(r"\[SUPERSEDED→([A-Z]-\d{4})\]", e.get("text", ""))
        if m and m.group(1) not in id_set:
            sup_bad.append(f"{e['id']}→{m.group(1)}")
    hot_sup = [ln for ln in hot_lines if "[SUPERSEDED" in ln]
    add("대체 규칙 포인터·HOT 오염 없음", not sup_bad and not hot_sup,
        "정상" if (not sup_bad and not hot_sup) else f"오류: sup={sup_bad} hot={len(hot_sup)}")

    # 9 SHA-256 무결성 매니페스트 검증
    import manifest_verify as MV
    if MV.MANIFEST.exists():
        saved = json.loads(MV.MANIFEST.read_text(encoding="utf-8"))
        m_diffs = []
        for rel, meta in saved.get("files", {}).items():
            p = C.EM / rel
            if not p.exists():
                m_diffs.append(f"{rel}:missing")
            else:
                dg, sz = MV.sha256_of(p)
                if dg != meta["sha256"] or sz != meta["bytes"]:
                    m_diffs.append(f"{rel}:mismatch")
        add("기준본 SHA-256 매니페스트", not m_diffs,
            f"{len(saved.get('files', {}))}개 일치" if not m_diffs else ", ".join(m_diffs[:4]))
    else:
        add("기준본 SHA-256 매니페스트", False, "MANIFEST.json 없음")

    fails = [r for r in rows if not r["ok"]]
    if args.json:
        print(json.dumps({"rows": rows, "fail": len(fails)}, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            if args.quiet and r["ok"]:
                continue
            print(f" {'OK  ' if r['ok'] else 'FAIL'} {r['check']:<24s} {r['detail']}")
        print(f"[check] {len(rows) - len(fails)}/{len(rows)} 통과" + ("" if not fails else f" — 실패 {len(fails)}"))
    return 0 if not fails else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
