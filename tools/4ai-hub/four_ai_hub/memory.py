# -*- coding: utf-8 -*-
"""기준본 지문·기억 검색 — 4-AI 가 같은 기준본을 읽었는지 맞추는 창구.

canonical_sha 는 HOT·WARM·RESTORE 세 문서의 바이트를 순서대로 이어 붙인 sha256 이다.
AI 가 제출할 때 이 값을 함께 보내면 허브가 "같은 판을 읽었는가"를 채점한다.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

DOC_NAMES = ("HOT.md", "WARM.md", "RESTORE.md", "SHARED_MEMORY.md")
INTEGRITY_DOCS = ("HOT.md", "WARM.md", "RESTORE.md")


def doc_root(root: str | Path) -> Path:
    """저장소 루트 추정 — tools/4ai-hub 에서 두 단계 위가 저장소다."""
    root = Path(root).expanduser().resolve()
    for cand in (root, root.parent, root.parent.parent):
        if (cand / "HOT.md").exists():
            return cand
    return root


def canonical_sha(root: str | Path) -> str:
    base = doc_root(root)
    h = hashlib.sha256()
    for name in INTEGRITY_DOCS:
        p = base / name
        h.update(name.encode())
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()


def doc_sha16(root: str | Path, name: str) -> str:
    p = doc_root(root) / name
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    except OSError:
        return "na"


def _lines(root: str | Path):
    base = doc_root(root)
    for name in DOC_NAMES:
        p = base / name
        if not p.exists():
            continue
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for lineno, line in enumerate(fh, 1):
                    text = line.strip()
                    if len(text) >= 4:
                        yield name, lineno, text
        except OSError:
            continue


def search(root: str | Path, question: str, limit: int = 3) -> list[dict]:
    toks = [t for t in re.split(r"[^0-9A-Za-z가-힣]+", question or "") if len(t) >= 2]
    if not toks:
        return []
    scored = []
    for name, lineno, text in _lines(root):
        score = sum(text.count(t) for t in toks)
        if score:
            scored.append((score, name, lineno, text))
    scored.sort(key=lambda r: (-r[0], r[1], r[2]))
    return [{"src": f"{name}:{lineno}", "text": text[:300], "doc": name}
            for _s, name, lineno, text in scored[:limit]]


def doc_paths(root: str | Path) -> dict[str, str]:
    base = doc_root(root)
    return {name: str(base / name) for name in DOC_NAMES}
