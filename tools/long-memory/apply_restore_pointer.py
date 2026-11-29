#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RESTORE.md 머리에 HOT 포인터를 넣고, 중복 절(§0·§5)을 포인터로 바꾼다(1회성·재실행 안전).

- 첫 줄 `USER TONE:` 은 절대 건드리지 않는다(부팅 규칙이 이 줄을 먼저 읽는다).
- §0 사용자 선언 전문 → SHARED_MEMORY.md §0 정본을 지목하는 4줄 포인터.
- §5 복원 확인 10항 → PICKLE_MEMORY.md §11 정본 포인터 + 실패 시 되쓰기 한 줄.
- prefetch.py 의 RESTORE 판정 기준(≥4,000B, `## 2. 복원 순서`, ALL_MEMORY·PICKLE_MEMORY 언급, CANONICAL 꼬리줄)을 유지한다.

사용: python3 external-memory/tools/apply_restore_pointer.py [--check]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

RESTORE = C.EM / "RESTORE.md"
REPO_RAW = "https://raw.githubusercontent.com/watersun79-source/ai-token-optimization/main"

HOT_BLOCK = f"""
## HOT — 세션 첫 읽기 (여기서 멈춘다)

- **HOT 파일**: `external-memory/HOT.md` · {REPO_RAW}/HOT.md — 상한 2,048B. 말투 첫 줄 + 현재 상태 3줄 + 최근 지시 5개 + 원문 포인터.
- **읽는 법**: HOT 한 장만 읽고 첫 답을 낸다. 더 필요할 때만 §2 순서로 내려간다. 전문을 매번 읽지 않는다.
- **사용자 선언 원문**: `SHARED_MEMORY.md` §0 (요약 아님). HOT은 그 위치만 지목한다.
- **색인**: `WARM.md` (한 줄=한 항목). 조회는 `python3 external-memory/tools/query.py "검색어" --cold`.
"""

POINTER_0 = """## 0. 사용자 선언 — 원문 정본은 SHARED_MEMORY.md §0

이 절의 원문과 추가 지시는 `SHARED_MEMORY.md` §0 이 정본이다. 여기서 복제하지 않고 위치만 지목한다(중복 제거).
- 원문 위치: `SHARED_MEMORY.md` §0 「사용자 선언 (2026-11-30 07:01 KST, 원문)」
- 색인 항목(WARM): `W-0015` 선언 · `W-0016` 항상 진화 · `W-0017` 즉시 기록 · `W-0018` 종료 시점까지
- 세션 첫 읽기는 HOT이다. 전문 복원이 필요할 때만 SHARED §0를 연다.

"""

PLACEHOLDER_3 = """### 3.1~3.5 원문 위치 (중복 제거 — 정본만 고친다)

- 3.1 말투: `SHARED_MEMORY.md` 「사용자 말투 선호 (USER TONE)」 + 이 카드 §1
- 3.2 이슈 #33 운영(10분 폴링·답글 1건·미러): `PICKLE_MEMORY.md` §6
- 3.3 협업 규칙(`[요청]` 9항목 상세 블록·`[문제 보고]`): `PICKLE_MEMORY.md` §7
- 3.4 댓글 형식(`[확정]`/`[미검증]`/`[다음 할 일]`·`CANONICAL:` 꼬리줄): `SHARED_MEMORY.md` §4
- 3.5 403 처리(쿼터형 대기·정책형 재시도 금지·Google 429 1회): `SHARED_MEMORY.md` §4

"""

POINTER_5 = """## 5. 복원 확인 — 정본은 PICKLE_MEMORY.md §11

복원 확인 10항은 `PICKLE_MEMORY.md` §11 이 정본이다(여기서 복제하지 않는다). 리셋 직후에는 이 카드 → HOT → PICKLE_MEMORY §11 순서로 확인한다.
- 어긋난 겹은 성공한 겹의 내용으로 다시 쓴다.
- 첫 답이 반말인지(애교조·존댓말 아님)는 답을 내기 전에 자기 점검한다.

"""


def apply(text: str) -> tuple[str, list[str]]:
    notes = []
    lines = text.splitlines(keepends=True)
    if not lines or not lines[0].startswith("USER TONE:"):
        C.die("RESTORE.md 첫 줄이 USER TONE 이 아니다 — 중단")
    if "## HOT — 세션 첫 읽기" not in text:
        lines.insert(1, HOT_BLOCK.lstrip("\n"))
        notes.append("HOT 포인터 블록 삽입")
    text = "".join(lines)

    m0 = re.search(r"^## 0\. 사용자 선언.*?(?=^## 1\. 첫 문장 전에)", text, re.S | re.M)
    if m0 and "원문 정본은 SHARED_MEMORY.md §0" not in m0.group(0):
        before = C.nbytes(m0.group(0))
        text = text[: m0.start()] + POINTER_0 + text[m0.end():]
        notes.append(f"§0 중복 제거 {before:,}B → {C.nbytes(POINTER_0):,}B")

    m5 = re.search(r"^## 5\. 복원 확인.*?(?=^---|\Z)", text, re.S | re.M)
    if m5 and "정본은 PICKLE_MEMORY.md §11" not in m5.group(0):
        before = C.nbytes(m5.group(0))
        text = text[: m5.start()] + POINTER_5 + text[m5.end():]
        notes.append(f"§5 중복 제거 {before:,}B → {C.nbytes(POINTER_5):,}B")
    m3 = re.search(r"^### 3\.1 말투.*?(?=^### 3\.6 금지)", text, re.S | re.M)
    if m3 and "3.1~3.5 원문 위치" not in m3.group(0):
        before = C.nbytes(m3.group(0))
        text = text[: m3.start()] + PLACEHOLDER_3 + text[m3.end():]
        notes.append(f"§3.1~3.5 중복 제거 {before:,}B → {C.nbytes(PLACEHOLDER_3):,}B")

    return text, notes


def verify(text: str) -> list[str]:
    problems = []
    first5 = "\n".join(text.splitlines()[:5])
    if not first5.lstrip().startswith("USER TONE:"):
        problems.append("첫 5줄에 USER TONE 없음")
    if "## 2. 복원 순서" not in text:
        problems.append("§2 복원 순서 없음(prefetch 판정 기준)")
    if "ALL_MEMORY.md" not in text:
        problems.append("ALL_MEMORY.md 언급 없음(prefetch 판정 기준)")
    if "PICKLE_MEMORY.md" not in text:
        problems.append("PICKLE_MEMORY.md 언급 없음(prefetch 판정 기준)")
    if not text.rstrip().endswith("CANONICAL: github.com/watersun79-source/ai-token-optimization/blob/main/SHARED_MEMORY.md"):
        problems.append("CANONICAL 꼬리줄 아님")
    if C.nbytes(text) < 4000:
        problems.append(f"{C.nbytes(text):,}B < 4,000B(prefetch 최소)")
    return problems


def main(argv: list[str]) -> int:
    check = "--check" in argv[1:]
    text = RESTORE.read_text(encoding="utf-8")
    new, notes = apply(text)
    if check:
        print("\n".join(notes) or "변경 없음")
        probs = verify(new)
        print(f"적용 후 {C.nbytes(new):,}B (전 {C.nbytes(text):,}B) — " + ("판정 기준 모두 통과" if not probs else "문제: " + ", ".join(probs)))
        return 0 if not probs else 1
    if notes:
        backup = C.EM / ".backup-RESTORE.md"
        if not backup.exists():
            backup.write_text(text, encoding="utf-8")
        RESTORE.write_text(new, encoding="utf-8")
    print("\n".join(notes) or "변경 없음")
    probs = verify(new)
    print(f"RESTORE {C.nbytes(text):,}B → {C.nbytes(new):,}B — " + ("판정 기준 통과" if not probs else "문제: " + ", ".join(probs)))
    return 0 if not probs else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
