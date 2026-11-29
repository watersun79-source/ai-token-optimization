#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""일지(COLD) 목록 색인 — memory/episodes 파일명에서 날짜·제목만 뽑아 한 줄씩.

본문은 읽지 않는다(권한·비용). 파일명이 곧 요지다. 1년 뒤 "그때 무슨 일 있었지"를
색인에서 찾아 파일로 바로 들어가기 위한 포인터다.

사용: python3 external-memory/tools/episode_index.py
출력: external-memory/COLD/EPISODES.tsv  (E-0001|시각|episode|제목|경로)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C


def main(argv: list[str]) -> int:
    src = C.ROOT / "memory" / "episodes"
    files = sorted(p for p in src.glob("*.md") if not p.name.startswith("."))
    rows = []
    for i, p in enumerate(files, start=1):
        stem = p.stem
        m = re.match(r"(\d{4}-\d{2}-\d{2})-(\d{4})~(\d{4})-(.*)", stem)
        if m:
            day, start, end, title = m.groups()
            ts = f"{day}T{start[:2]}:{start[2:]}"
            text = f"{start[:2]}:{start[2:]}-{end[:2]}:{end[2:]} {title.replace('-', ' ')}"
        else:
            ts, text = "", stem.replace("-", " ")
        text = " ".join(text.split()).replace("|", "/")[:150]
        rows.append(f"E-{i:04d}|{ts}|episode|{text}|memory/episodes/{p.name}")
    C.COLD_DIR.mkdir(parents=True, exist_ok=True)
    out = C.COLD_DIR / "EPISODES.tsv"
    out.write_text("\n".join(rows) + "\n", encoding="utf-8")
    print(f"EPISODES.tsv {len(rows)}줄 · {C.nbytes(out.read_text(encoding='utf-8')):,}B → {out.relative_to(C.ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
