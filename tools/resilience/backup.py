# -*- coding: utf-8 -*-
"""백업 대조·복원 — 정본 지문(sha256)과 사본들을 맞춰 보고, 깨진 파일은 멀쩡한 사본에서 되살린다.

원칙
  · 정본은 하나, 사본은 읽기 전용. 사본끼리 서로 고치지 않는다.
  · 파일마다 '멀쩡한 사본이 min_ok 곳 이상'이어야 안전. 모자라면 at_risk 로 알린다.
  · 정본 지문을 알면 그 지문과 같은 사본만 쓴다.
  · 정본 지문까지 잃었으면 다수결 — 같은 내용이 2곳 이상이고 다른 내용보다 많을 때만.
    동점이거나 1곳뿐이면 None(사람이 판정). 틀린 것을 '복원'하느니 멈춘다.
"""
from __future__ import annotations

import hashlib
from collections import Counter


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify(expected: dict[str, str], copy: dict[str, bytes | None]) -> dict:
    """한 사본을 정본 지문과 대조한다."""
    ok, missing, mismatch = [], [], []
    for name, want in sorted(expected.items()):
        data = copy.get(name)
        if data is None:
            missing.append(name)
        elif sha256(data) != want:
            mismatch.append(name)
        else:
            ok.append(name)
    return {"ok": ok, "missing": missing, "mismatch": mismatch}


def verify_all(expected: dict[str, str], copies: dict[str, dict[str, bytes | None]], *, min_ok: int = 2) -> dict:
    """모든 사본을 대조하고, 멀쩡한 사본이 min_ok 곳 미만인 파일을 at_risk 로 모은다."""
    reports = {name: verify(expected, files) for name, files in copies.items()}
    healthy = {f: [c for c, r in reports.items() if f in r["ok"]] for f in expected}
    at_risk = sorted(f for f, cs in healthy.items() if len(cs) < min_ok)
    return {"copies": reports, "healthy": healthy, "at_risk": at_risk}


def restore(expected_sha: str | None, candidates: list[tuple[str, bytes | None]]) -> tuple[str, bytes] | None:
    """되살릴 사본을 고른다. (사본 이름, 내용) 또는 None."""
    present = [(name, data) for name, data in candidates if data is not None]
    if expected_sha:
        for name, data in present:
            if sha256(data) == expected_sha:
                return name, data
        return None
    if not present:
        return None
    votes = Counter(sha256(d) for _, d in present)
    ranked = votes.most_common()
    top_sha, top_n = ranked[0]
    if top_n < 2 or (len(ranked) > 1 and ranked[1][1] == top_n):
        return None
    for name, data in present:
        if sha256(data) == top_sha:
            return name, data
    return None
