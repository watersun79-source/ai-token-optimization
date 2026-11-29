#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""세션 첫 읽기 비용 실측 — 수정 전(전문 복원)과 수정 후(HOT) 바이트·시간.

사용:
  python3 external-memory/tools/measure.py
  python3 external-memory/tools/measure.py --json
  python3 external-memory/tools/measure.py --save      # metrics.jsonl 에 한 줄 남김

'수정 전' = 지금 부팅 규칙(RESTORE.md)이 요구하는 전문 복원 경로:
  RESTORE → STATE → SHARED_MEMORY → PICKLE_MEMORY → ALL_MEMORY (전문).
'수정 후' = HOT.md 한 장(2,048B 상한) + 필요할 때만 query.py 색인 조회.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

BEFORE = ["RESTORE.md", "STATE.md", "SHARED_MEMORY.md", "PICKLE_MEMORY.md", "ALL_MEMORY.md"]
BYTES_PER_TOKEN = 2.5   # 한·영 혼합 보수 추정(추정값 — 실측 아님)


def read_one(path: Path) -> dict:
    t0 = time.perf_counter()
    text = path.read_text(encoding="utf-8", errors="replace")
    secs = time.perf_counter() - t0
    return {"file": path.name, "bytes": C.nbytes(text), "chars": len(text), "secs": round(secs, 4),
            "exists": path.exists()}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--save", action="store_true")
    args = ap.parse_args(argv[1:])

    before = [read_one(C.EM / n) for n in BEFORE]
    after = [read_one(C.HOT)]
    warm = [read_one(C.WARM)] if C.WARM.exists() else []
    shard_n = len(list(C.WARM_DIR.glob("*.tsv"))) if C.WARM_DIR.exists() else 0

    b_bytes = sum(x["bytes"] for x in before)
    a_bytes = sum(x["bytes"] for x in after)
    a_secs = sum(x["secs"] for x in after)
    b_secs = sum(x["secs"] for x in before)
    result = {
        "ts": C.ts_iso(),
        "before": before, "after": after, "warm_index": warm, "shards": shard_n,
        "before_bytes": b_bytes, "after_bytes": a_bytes,
        "before_secs": round(b_secs, 4), "after_secs": round(a_secs, 4),
        "saved_bytes": b_bytes - a_bytes,
        "ratio": round(a_bytes / b_bytes, 4) if b_bytes else None,
        "before_tokens_est": round(b_bytes / BYTES_PER_TOKEN),
        "after_tokens_est": round(a_bytes / BYTES_PER_TOKEN),
        "warm_bytes": warm[0]["bytes"] if warm else 0,
        "hot_cap": C.HOT_MAX_BYTES,
    }
    if args.save:
        C.METRICS.parent.mkdir(parents=True, exist_ok=True)
        with C.METRICS.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"kind": "measure", **{k: v for k, v in result.items()
                                                       if k not in ("before", "after")}},
                                ensure_ascii=False) + "\n")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    print(f"[measure] {result['ts']}")
    print(" 수정 전 — 부팅 규칙이 요구하는 전문 복원")
    for x in before:
        print(f"   {x['file']:<20s} {x['bytes']:>7,}B  {x['secs']:.4f}s")
    print(f"   {'합계':<20s} {b_bytes:>7,}B  {b_secs:.4f}s  (~{result['before_tokens_est']:,}토큰 추정)")
    print(" 수정 후 — HOT 한 장")
    for x in after:
        print(f"   {x['file']:<20s} {x['bytes']:>7,}B  {x['secs']:.4f}s")
    print(f"   {'합계':<20s} {a_bytes:>7,}B  {a_secs:.4f}s  (~{result['after_tokens_est']:,}토큰 추정)")
    print(f" 색인 WARM.md {result['warm_bytes']:,}B · shard {shard_n}개 (통째로 읽지 않음, 조회는 query.py)")
    print(f" 절감 {result['saved_bytes']:,}B ({(1 - (result['ratio'] or 0)) * 100:.1f}% 감소), "
          f"첫 읽기 {result['ratio'] * 100:.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
