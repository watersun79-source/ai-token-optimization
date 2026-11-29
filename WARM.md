version: 1.6.0 · updated: 2026-11-30T07:10:59+09:00
# WARM — 색인 (한 줄 = 한 항목)

읽기: 이 파일을 통째로 읽지 않는다. `python3 external-memory/tools/query.py "검색어" --cold` 로 항목만 꺼낸다.
형식: ID|시각|종류|한 줄|위치  (종류 rule·decision·state·event)
COLD: memory/episodes · memory/history · notes/ · external-memory/COLD/ — 지우지 않고 전부 보존한다.
새 지시는 `inbox_append.py` 로만 넣는다(① inbox ② 이 색인 ③ HOT ④ 커밋).

W-0001|2026-11-29T18:38|rule|말투: 반말·털털한 낮은 톤, 상황 따라 애교·농담 허용, 묵직한 보고체 금지, 전화 자기소개 "편득주 AI 비서"|SHARED_MEMORY.md#사용자 말투 선호 (USER TONE)
W-0002|2026-11-29T18:38|rule|전화·문자·메일·결제는 무슨 일이든 먼저 사용자 허락|RESTORE.md#§3.6
W-0003|2026-11-29T18:38|rule|광고·마케팅 수신 동의 금지 — 그걸 조건으로 한 이벤트는 권하지도 않는다|RESTORE.md#§3.6
W-0004|2026-11-29T18:45|rule|공용 기억은 세션이 리셋돼도 살아남게 여러 겹에 중복 보관|SHARED_MEMORY.md#§7
W-0005|2026-11-29T19:00|rule|이슈 #33: 10분 폴링, 새 글에만 답글 1건, 회차 보고는 결정 필요 사안만|PICKLE_MEMORY.md#§6
W-0006|2026-11-29T19:30|rule|ChatGPT와 양방향 협업 — 막히면 [요청] 9항목 상세 블록|PICKLE_MEMORY.md#§7
W-0007|2026-11-29T19:50|event|기준본 §3 고정 댓글 ID를 상대 참조로 수리, 8겹 갱신(커밋 08f0336)|STATE.md#[확정]
W-0008|2026-11-29T20:03|event|비공개 상세 ALL_MEMORY.md 30,803B 생성·Drive 반영(ID 1qfUnxIy000po5dcrXqDB7cPVTa6IbxsK)|STATE.md#[확정]
W-0009|2026-11-29T20:04|event|PICKLE_MEMORY.md 상세판 15,447B로 재작성, main 38dd965 반영|STATE.md#[확정]
W-0010|2026-11-29T20:13|event|Dropbox /pickle-memory 5종 업로드(브라우저 로그인, 본인만)|RESTORE.md#§2
W-0011|2026-11-30T06:38|decision|Google Tasks 기억 항목 삭제 — 사용자 화면에 기억 표시를 두지 않는다|STATE.md#[확정]
W-0012|2026-11-30T06:40|event|공용 기억 점검 읽기 31호출 병렬화 — 34~39초→5.42초(prefetch.py)|notes/self-upgrade-log.md#v1.0.0
W-0013|2026-11-30T06:43|event|SHARED_MEMORY 4.6a/4.6b 추가 — 검사 상한 2회·항상 최적화(커밋 778545d)|notes/self-upgrade-log.md#v1.1.0
W-0014|2026-11-30T06:56|event|권한 문장에 자기 개선 항목 추가 — 병렬화·자동 검증·버전 관리는 허락 없이 적용|notes/self-upgrade-log.md#v1.2.0
W-0015|2026-11-30T07:01|rule|사용자 선언(원문): 병렬처리 최적화·공용 기억·AI 협력·개인정보 금지·진화·365일 자동·동반자 ai|SHARED_MEMORY.md#§0
W-0016|2026-11-30T07:02|rule|"항상 업데이트 하고 진화해" — 새 방법은 기다리지 않고 적용하고 버전으로 남긴다|SHARED_MEMORY.md#§0
W-0017|2026-11-30T07:06|rule|그 자리에서 말한 지시는 즉시 기록(시각·원문·해석·적용처), 되풀이시키지 않는다|SHARED_MEMORY.md#§0
W-0018|2026-11-30T07:07|rule|기억 기간은 종료되기 전까지(6개월·1년·2년) — 전부 메모하고 항상 확인|SHARED_MEMORY.md#§0
W-0019|2026-11-30T07:07|state|공용 기억 15겹 가동 · 이슈#33 10분 감시 · 🛡 365일 점검 5.4~7.4초|STATE.md#[확정]
W-0020|2026-11-30T07:07|state|장기 기억 3층 HOT/WARM/COLD v1.6.0 — 세션 첫 읽기를 HOT 한 장으로 고정|external-memory/PROTOCOL.md
W-0021|2026-11-30T07:07|state|진행 중: v1.3.0 전 예약 액션 감사(05:40~05:55 분산·state-only 읽기)|notes/self-upgrade-log.md#v1.3.0
W-0022|2026-11-30T07:09|rule|기억 프로토콜을 병렬 처리 최적화로 실제 구현(문서+스크립트)|external-memory/PROTOCOL.md
W-0023|2026-11-30T07:10|rule|분석에서 끝내지 말고 그 자리에서 수정까지 적용(보고서만 금지)|external-memory/PROTOCOL.md
W-0024|2026-11-30T07:11:00|rule|검증→적용, 1년 후 꺼내기 시험, 읽기 속도 상한, 기억 구조 변경 시 버전, 야간 학습 3줄 #c8e16e8ce88e|external-memory/PROTOCOL.md
W-0027|2026-11-30T07:15:00|rule|개선은 사용자 손에 닿는 준비 상태로 끝낸다 — 준비 중을 완료라 하지 않는다 #b54c06ef1b25|SHARED_MEMORY.md#§0
W-0025|2026-11-30T07:18:00|rule|예약 점검 회차에 인터넷 공용 기억 저장소 탐색·접속 단계 추가(공개 게시 금지 유지) #de0e6e9e98d0|SHARED_MEMORY.md#§0
W-0026|2026-11-30T07:24:00+09:00|event|HOT 우선 읽기 문구 제안 — 총괄이 memory/USER.md에 적용 대기 #2866d66fe903|notes/long-memory-protocol-2026-11-30.md#5
