#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""EPISODES.tsv 의 비공개 KV(journal/core/EPISODES) 사본을 만든다.

배경(2026-12-12 01:2x KST, 95% 전수 점검):
  swarmmemo `memory put` 은 값 하나를 **65,536바이트**까지만 받는다. 그런데
  `COLD/EPISODES.tsv` 는 회차가 늘수록 커져 282줄 · 72,784B 가 되어
  12-11 이후 KV 갱신이 `invalid_service_data` 로 계속 실패하고 있었다(마지막 성공 v11, 150줄 시절).
  전문은 작업공간 `external-memory/COLD/EPISODES.tsv` 와 오라클 스냅샷에 남고,
  KV 에는 **최신 꼬리(tail)** 만 예산 안에서 넣는다(복원 시 최근 회차가 먼저 필요하다).

사용:
  python3 external-memory/tools/episodes_kv.py                 # 예산 60,000B 로 꼬리 생성
  python3 external-memory/tools/episodes_kv.py --budget 60000 --out tmp/episodes-kv.tsv
  python3 external-memory/tools/episodes_kv.py --rows 150      # 줄 수로 고정
출력: `bytes=… rows=…/… out=…` (한 줄)
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "external-memory" / "COLD" / "EPISODES.tsv"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=int, default=60000, help="KV 값 예산(바이트, 기본 60,000)")
    ap.add_argument("--rows", type=int, default=0, help="줄 수로 고정(0이면 예산 기준)")
    ap.add_argument("--out", default="tmp/memory/episodes-kv.tsv")
    args = ap.parse_args()

    if not SRC.exists():
        print(f"missing={SRC}")
        return 2
    lines = [ln for ln in SRC.read_text(encoding="utf-8").splitlines() if ln.strip()]
    total = len(lines)

    if args.rows > 0:
        keep = lines[-args.rows:]
    else:
        keep, used = [], 0
        for ln in reversed(lines):
            b = len(ln.encode()) + 1
            if used + b > args.budget and keep:
                break
            keep.append(ln)
            used += b
        keep.reverse()

    text = "\n".join(keep) + "\n"
    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    b = len(text.encode())
    if b > 65536:
        print(f"WARN bytes={b} > 65536 limit")
    print(f"bytes={b} rows={len(keep)}/{total} out={args.out}")
    return 0 if b <= 65536 else 3


if __name__ == "__main__":
    sys.exit(main())
