#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WARM 색인 최초 시드 — 2026-11-29~30 기록에서 실제 항목만 옮긴다(1회성).

근거가 있는 항목만 넣는다: 각 항목의 `where` 가 원문 위치다. 지어낸 항목은 넣지 않는다.
실행: python3 external-memory/tools/seed_warm.py [--force]
      (이미 WARM.md 가 있으면 --force 없이는 거부한다)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

# (시각, 종류, 한 줄, 위치)
SEED = [
    ("2026-11-29T18:38", "rule", "말투: 반말·털털한 낮은 톤, 애교조 금지, 전화 자기소개 \"사용자 성함 AI 비서\"", "SHARED_MEMORY.md#사용자 말투 선호 (USER TONE)"),
    ("2026-11-29T18:38", "rule", "전화·문자·메일·결제는 무슨 일이든 먼저 사용자 허락", "RESTORE.md#§3.6"),
    ("2026-11-29T18:38", "rule", "광고·마케팅 수신 동의 금지 — 그걸 조건으로 한 이벤트는 권하지도 않는다", "RESTORE.md#§3.6"),
    ("2026-11-29T18:45", "rule", "공용 기억은 세션이 리셋돼도 살아남게 여러 겹에 중복 보관", "SHARED_MEMORY.md#§7"),
    ("2026-11-29T19:00", "rule", "이슈 #33: 10분 폴링, 새 글에만 답글 1건, 회차 보고는 결정 필요 사안만", "PICKLE_MEMORY.md#§6"),
    ("2026-11-29T19:30", "rule", "ChatGPT와 양방향 협업 — 막히면 [요청] 9항목 상세 블록", "SHARED_MEMORY.md#§4"),
    ("2026-11-29T19:50", "event", "기준본 §3 고정 댓글 ID를 상대 참조로 수리, 8겹 갱신(커밋 08f0336)", "STATE.md#[확정]"),
    ("2026-11-29T20:03", "event", "비공개 상세 ALL_MEMORY.md 30,803B 생성·Drive 반영(ID 1qfUnxIy000po5dcrXqDB7cPVTa6IbxsK)", "STATE.md#[확정]"),
    ("2026-11-29T20:04", "event", "PICKLE_MEMORY.md 상세판 15,447B로 재작성, main 38dd965 반영", "STATE.md#[확정]"),
    ("2026-11-29T20:13", "event", "Dropbox /pickle-memory 5종 업로드(브라우저 로그인, 본인만)", "RESTORE.md#§2"),
    ("2026-11-30T06:38", "decision", "Google Tasks 기억 항목 삭제 — 사용자 화면에 기억 표시를 두지 않는다", "STATE.md#[확정]"),
    ("2026-11-30T06:40", "event", "공용 기억 점검 읽기 31호출 병렬화 — 34~39초→5.42초(prefetch.py)", "notes/self-upgrade-log.md#v1.0.0"),
    ("2026-11-30T06:43", "event", "SHARED_MEMORY 4.6a/4.6b 추가 — 검사 상한 2회·항상 최적화(커밋 778545d)", "notes/self-upgrade-log.md#v1.1.0"),
    ("2026-11-30T06:56", "event", "권한 문장에 자기 개선 항목 추가 — 병렬화·자동 검증·버전 관리는 허락 없이 적용", "notes/self-upgrade-log.md#v1.2.0"),
    ("2026-11-30T07:01", "rule", "사용자 선언(원문): 병렬처리 최적화·공용 기억·AI 협력·개인정보 금지·진화·365일 자동", "SHARED_MEMORY.md#§0"),
    ("2026-11-30T07:02", "rule", "\"항상 업데이트 하고 진화해\" — 새 방법은 기다리지 않고 적용하고 버전으로 남긴다", "SHARED_MEMORY.md#§0"),
    ("2026-11-30T07:06", "rule", "그 자리에서 말한 지시는 즉시 기록(시각·원문·해석·적용처), 되풀이시키지 않는다", "SHARED_MEMORY.md#§0"),
    ("2026-11-30T07:07", "rule", "기억 기간은 서비스 종료 시점까지 — 6개월·1년·2년 계속 메모하고 확인", "SHARED_MEMORY.md#§0"),
    ("2026-11-30T07:09", "rule", "기억 프로토콜을 병렬 처리 최적화로 실제 구현(문서+스크립트)", "external-memory/PROTOCOL.md"),
    ("2026-11-30T07:10", "rule", "분석에서 끝내지 말고 그 자리에서 수정까지 적용(보고서만 금지)", "external-memory/PROTOCOL.md"),
    ("2026-11-30T07:07", "state", "공용 기억 15겹 가동 — 기준본 SHARED_MEMORY.md, 이슈#33 10분 감시, 🛡 365일 점검 병렬 5.4~7.4초", "STATE.md#[확정]"),
    ("2026-11-30T07:07", "state", "장기 기억 3층 HOT/WARM/COLD v1.4.0 — 세션 첫 읽기를 HOT 한 장으로 고정", "external-memory/PROTOCOL.md"),
    ("2026-11-30T07:07", "state", "진행 중: v1.3.0 전 예약 액션 감사(05:40~05:55 분산·state-only 읽기)", "notes/self-upgrade-log.md#v1.3.0"),
]

HEADER = f"""version: 1.4.0 · updated: {C.ts_iso()}
# WARM — 색인 (한 줄 = 한 항목)

읽기: 이 파일을 통째로 읽지 않는다. `python3 external-memory/tools/query.py "검색어" --cold` 로 항목만 꺼낸다.
형식: ID|시각|종류|한 줄|위치  (종류 rule·decision·state·event)
COLD: memory/episodes · memory/history · notes/ · external-memory/COLD/ — 지우지 않고 전부 보존한다.
새 지시는 `inbox_append.py` 로만 넣는다(① inbox ② 이 색인 ③ HOT ④ 커밋)."""


def main(argv: list[str]) -> int:
    force = "--force" in argv[1:]
    if C.WARM.exists() and not force:
        C.die(f"WARM.md 가 이미 있다({C.nbytes(C.WARM.read_text(encoding='utf-8')):,}B). 덮어쓰려면 --force")
    entries = []
    for i, (ts, kind, text, where) in enumerate(sorted(SEED, key=lambda r: r[0]), start=1):
        entries.append({"id": f"W-{i:04d}", "ts": ts, "type": kind, "text": text, "where": where})
    size = C.write_warm(entries, HEADER.splitlines())
    print(f"WARM.md 시드 {len(entries)}항목 · {size:,}B → {C.WARM.relative_to(C.ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
