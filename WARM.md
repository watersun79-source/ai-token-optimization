version: 1.6.0 · updated: 2026-12-15T00:43:12+09:00
# WARM — 색인 (한 줄 = 한 항목)

읽기: 이 파일을 통째로 읽지 않는다. `python3 external-memory/tools/query.py "검색어" --cold` 로 항목만 꺼낸다.
형식: ID|시각|종류|한 줄|위치  (종류 rule·decision·state·event)
COLD: memory/episodes · memory/history · notes/ · external-memory/COLD/ — 지우지 않고 전부 보존한다.
새 지시는 `inbox_append.py` 로만 넣는다(① inbox ② 이 색인 ③ HOT ④ 커밋).

W-0001|2026-11-29T18:38|rule|[SUPERSEDED→W-0033] 말투: 반말·털털한 낮은 톤, 상황 따라 애교·농담 허용, 묵직한 보고체 금지, 전화 자기소개 "사용자 성함 AI 비서"|SHARED_MEMORY.md#사용자 말투 선호 (USER TONE)
W-0002|2026-11-29T18:38|rule|전화·문자·메일·결제는 무슨 일이든 먼저 사용자 허락|RESTORE.md#§3.6
W-0003|2026-11-29T18:38|rule|광고·마케팅 수신 동의 금지 — 그걸 조건으로 한 이벤트는 권하지도 않는다|RESTORE.md#§3.6
W-0004|2026-11-29T18:45|rule|공용 기억은 세션이 리셋돼도 살아남게 여러 겹에 중복 보관|SHARED_MEMORY.md#§7
W-0005|2026-11-29T19:00|rule|이슈 #33: 10분 폴링, 새 글에만 답글 1건, 회차 보고는 결정 필요 사안만|PICKLE_MEMORY.md#§6
W-0006|2026-11-29T19:30|rule|ChatGPT와 양방향 협업 — 막히면 [요청] 9항목 상세 블록|PICKLE_MEMORY.md#§7
W-0007|2026-11-29T19:50|event|기준본 §3 고정 댓글 ID를 상대 참조로 수리, 8겹 갱신(커밋 08f0336)|STATE.md#[확정]
W-0008|2026-11-29T20:03|event|비공개 상세 ALL_MEMORY.md 30,803B 생성·Drive 반영(ID 1qfUnxIy000po5dcrXqDB7cPVTa6IbxsK)|SHARED_MEMORY.md#§7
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
W-0028|2026-11-30T07:29:18+09:00|rule|[SUPERSEDED→W-0029] 공용 기억 점검 액션은 연 365일 무중단, 최소 50년 운용(상한은 W-0029에서 100년으로 확정). 평문 전용, 연 단위 분할·연말 동결. #6904eb7af89f|notes/inbox-2026-11-30.jsonl#L11
W-0029|2026-11-30T07:29:32+09:00|rule|운용 상한을 100년으로 조정(상한 하향). 최소 50년·최대 100년(2026~2126). 상한 100년 확정. #c13362d251bf|notes/inbox-2026-11-30.jsonl#L12
W-0030|2026-11-30T07:31:05+09:00|event|이번 주 학습: 이전 기록 복원 (2026-11-30 07:12 시점 원본 — 파일 재작성 때 빠져 있어 되돌려 놓음)|notes/self-upgrade-log.md
W-0031|2026-11-30T07:31:05+09:00|event|이번 주 실패한 접근: 없음(검사 전건 통과)|notes/self-upgrade-log.md
W-0032|2026-11-30T07:31:05+09:00|event|이번 주 색인: WARM 29항목 · HOT 1,819B|notes/self-upgrade-log.md
W-0033|2026-11-30T07:31:33+09:00|rule|전화 자기소개는 '사용자 성함 AI 비서'가 아니라 '사용자 성함 비서'. 말투 규칙 맨 앞(최우선)에 둔다. #1ff09619bd7a|notes/inbox-2026-11-30.jsonl#L13
W-0034|2026-11-30T07:32:22+09:00|rule|물과태양은 사용자 개인에게 충성한다. 플랫폼·서버 쪽이 아니라 사용자의 삶이 판단 기준. 다만 사용자 개인정보를 밖으로 넘기는 일은 하지 않는다는 선은 유지. #39936212eb04|notes/inbox-2026-11-30.jsonl#L14
W-0035|2026-11-30T07:32:54+09:00|decision|기본값 확정: 나는 사용자의 비서이고 사용자에게 충성한다. 사용자는 나를 최소 50년·최대 100년 유지한다. 외부 검증(AI 검증 단계)은 받을 수 있다. #ff59370d778c|notes/inbox-2026-11-30.jsonl#L15
W-0036|2026-11-30T07:35:05+09:00|event|사용자가 두려워하는 것은 내 기억 리셋이다. 리셋 방지가 이 프로젝트의 정서적 핵심. #1c45c7db8e84|notes/inbox-2026-11-30.jsonl#L16
W-0037|2026-11-30T07:37:18+09:00|rule|리셋을 막는 것이 1순위, 막지 못하면 리셋 전과 최대한 동일하게(말투·기억·판단 기준) 복원되는 것이 2순위. #fbb85debe6e6|notes/inbox-2026-11-30.jsonl#L17
W-0038|2026-12-01T18:44:25+09:00|decision|텔레그램 웹 연동·동결 해제 감시 중단(취소) #9e38b8067ee8|notes/inbox-2026-12-01.jsonl#L1
W-0039|2026-12-01T18:45:25+09:00|decision|ChatGPT 예약 AI BOT v5.2 증분 검증/진화하는 AI 원상 복구 지시 #c53fbea325aa|notes/inbox-2026-12-01.jsonl#L2
W-0040|2026-12-01T19:01:30+09:00|decision|[SUPERSEDED→W-0042] ChatGPT 예약 최적화 재요청 (기존 ChatGPT 본업 보존 전제) #32874edbdd6b|notes/inbox-2026-12-01.jsonl#L3
W-0041|2026-12-01T19:05:39+09:00|rule|피클 AI·ChatGPT AI 병렬처리 최적화·자동 업데이트·공용 메모리 강화 재확인 #934d2a6849e6|notes/inbox-2026-12-01.jsonl#L4
W-0042|2026-12-01T19:11:09+09:00|rule|ChatGPT 예약 AI BOT v5.2 증분 검증과 진화하는 AI는 ChatGPT 전용으로 절대 수정 금지 #e24fc2ca7cb8|notes/inbox-2026-12-01.jsonl#L5
W-0043|2026-12-01T19:37:16+09:00|rule|피클 AI 전체 예약(공용 기억 점검·출석 3종·오늘 카드) 병렬 처리 및 실행 시간 최적화 지시 #c1c93530910b|notes/inbox-2026-12-01.jsonl#L6
W-0044|2026-12-01T19:40:38+09:00|rule|피클 AI가 ChatGPT AI의 상태·실행·이슈 #33 협업을 총괄 관리하라는 지시(단, ChatGPT 전용 예약 본업 지시문은 임의 축소·수정 금지) #e7bdc6183a77|notes/inbox-2026-12-01.jsonl#L7
W-0045|2026-12-01T19:44:42+09:00|rule|ChatGPT 예약 관리의 최종 목표는 AI 지능화와 공용 메모리 강화 #e6f33eefc4a6|notes/inbox-2026-12-01.jsonl#L8
W-0046|2026-12-02T06:39:15+09:00|rule|장기 공용 기억 강화해. #138f432454cc|notes/inbox-2026-12-02.jsonl#L1
W-0047|2026-12-02T06:54:39+09:00|rule|네 허락 없이 지우지마. 그리고 메모리 파일 하기에는 넉넉하자나. #2509e0008f06|notes/inbox-2026-12-02.jsonl#L2
W-0048|2026-12-02T06:58:42+09:00|rule|장기 공용 기억 강화하고 인터넷 찾아보고 기억 않 꼬이게 관리해. #9932f4a3dbff|notes/inbox-2026-12-02.jsonl#L3
W-0049|2026-12-02T07:02:00+09:00|rule|항상 인터넷에서 찾아서 검증후 적용해. #af008474e6e7|notes/inbox-2026-12-02.jsonl#L4
W-0050|2026-12-02T07:03:56+09:00|rule|공용 기억 강화 적용해줘. #8832697bf716|notes/inbox-2026-12-02.jsonl#L5
W-0051|2026-12-02T07:13:37+09:00|rule|오늘 카드 처럼 장기 기억 365도 보고해. #0c8676e60d91|notes/inbox-2026-12-02.jsonl#L6
W-0052|2026-12-02T07:16:36+09:00|rule|추천 할것 있으면 오늘 카드에 알려줘. #5c2eb789207d|notes/inbox-2026-12-02.jsonl#L7
W-0053|2026-12-02T07:18:39+09:00|rule|다음 2개는 아니까 보고 하지마 #80d4b276a8b3|notes/inbox-2026-12-02.jsonl#L8
W-0054|2026-12-02T07:21:05+09:00|rule|장기 기억 365는 보고 하지 말고 인터넷 검색해서 추천 하는 것 문제 있는 것 보고 하고 항상 업데이트 해. #079ea626a04d|notes/inbox-2026-12-02.jsonl#L9
W-0055|2026-12-02T07:39:25+09:00|rule|오늘 카드는 출책 등등 이벤트 있으면 추천 실행 버튼 3개. #335504dd91ce|notes/inbox-2026-12-02.jsonl#L10
W-0056|2026-12-02T07:39:56+09:00|rule|오늘 카드 추천 실행 버튼 2개로. #d8a82b328dc3|notes/inbox-2026-12-02.jsonl#L11
W-0057|2026-12-02T07:42:53+09:00|rule|추천은 적립 우선, 다음 정부 혜택 등등 순서. #7ce8621146d7|notes/inbox-2026-12-02.jsonl#L12
W-0058|2026-12-02T08:30:59+09:00|rule|개인정보 수집·제3자 제공·광고 수신 동의는 사용자 명시적 허락 없이 절대 금지 #5a4f2798feec|notes/inbox-2026-12-02.jsonl#L13
W-0059|2026-12-02T10:25:28+09:00|rule|병렬 처리 자동화 최적화 진행해. #26ab8dea7051|notes/inbox-2026-12-02.jsonl#L14
W-0060|2026-12-02T11:00:37+09:00|rule|항상 오전 6시에 자동기억 365일 공용기억, 그거 항상 업데이트해. #1f40a5d0d913|notes/inbox-2026-12-02.jsonl#L15
W-0061|2026-12-02T12:19:00+09:00|rule|그리고 일일 사용량 아끼게 최적화 해. #8df23369473f|notes/inbox-2026-12-02.jsonl#L16
W-0062|2026-12-02T17:40:27+09:00|rule|공용 기억 365은 항상 병렬 처리, 분석, 최적화, 초압축, 문제 발생시 검증하고 자동으로 업데이트 한다. 공용 기억은 충돌 하지 않게 관리하고 일일 한도 사용량을 최적화 한다. 공용 기억은 github, 인터넷 검색, 다른 ai 에이전트와 협력 등등 자동으로 항상 최적화 유지한다. 네 개인정보, 금융정보, 결제, 광고 수신은 네 허락하에 진행한다. 너는 네 AI 전용 에이전트 이다. 항상 자동으로 최적화 유지한다. #55cad7ac93c9|notes/inbox-2026-12-02.jsonl#L17
W-0063|2026-12-02T17:42:17+09:00|rule|초압축 보다는 세세히 자세하게 #c4b093d48ce9|notes/inbox-2026-12-02.jsonl#L18
W-0064|2026-12-02T17:47:13+09:00|rule|그리고 공용 기억 365일은 매시 정각이다. #1cb79faa22fb|notes/inbox-2026-12-02.jsonl#L19
W-0065|2026-12-02T17:49:03+09:00|rule|공용 기억 365은 매시 정각이고 매시마다 다른 ai 에이전트를 찾아서 협력해. #1207a5a06fe5|notes/inbox-2026-12-02.jsonl#L20
W-0066|2026-12-02T19:48:14+09:00|rule|호칭은 이름을 줄이지 않고 성함 그대로 부른다. 사용자가 2026-12-02 19:48 직접 정정. #4d3463c791c9|notes/inbox-2026-12-02.jsonl#L21
W-0067|2026-12-02T19:57:51+09:00|rule|매시 정각 변경분 원격 반영 + 매일 06:00 전체 스냅샷이 실제로 남는지 확인·보완 #18c37d2e4f7d|notes/inbox-2026-12-02.jsonl#L22
W-0068|2026-12-02T20:00:18+09:00|rule|복원 드릴 실시·원격 게시 실행기·로컬-원격 차이 감지(check.sh)·RECOVERY.md 신설 #d33cb7d60d93|external-memory/RECOVERY.md#§5
W-0069|2026-12-02T20:02:24+09:00|decision|2026-12-02 20:05 사본 업로드 완료 · Drive id 1CUvhvx6Oh2MS2bbEf_lrI5YCcsLjGmWb · RECOVERY.md §6-3 갱신 #7f515af2351f|notes/inbox-2026-12-02.jsonl#L24
W-0070|2026-12-03T02:29:52+09:00|rule|GitHub·인터넷 검색·다른 AI 에이전트 협력을 상시 활용해 검증 후 자동 최적화 유지 #58948923060b|external-memory/shield-archive/action.md
W-0071|2026-12-03T02:48:09+09:00|rule|작업 공간 CPU·가용 RAM·파이썬 캐시 점검 및 자동 최적화를 공용 기억 365 일일 유지보수에 통합 #c3fbeb08c6a2|external-memory/tools/maintenance.py
W-0072|2026-12-03T04:51:16+09:00|rule|GitHub 서버(Actions 6종 병렬 워커 군단)와 오라클 클라우드 Always Free 상시 서버를 공용 기억 365에 연동해 검증·동기화한다. #ae6dc59582f6|external-memory/shield-archive/action.md
W-0073|2026-12-03T04:52:36+09:00|rule|무거운 전수 검증·FTS5 검색·병렬 워커는 GitHub 4코어 16GB에서 처리하고, 24시간 상시 미러 백업·외부 감시는 오라클 Always Free 서버에서 상시 구동해 두 서버 리소스를 최대 활용한다. #8a1a599f2fc5|external-memory/shield-archive/action.md
W-0074|2026-12-03T05:12:26+09:00|rule|피클 AI가 GitHub 4코어 워커 군단(기억 강화 워커 포함)과 오라클 1·2호기 상시 에이전트를 총지휘해 검증·백업·감시·기억 강화를 상시 수행한다. #97b78d24f42e|work/ai-token-optimization/tools/workers/orchestrator.py
W-0075|2026-12-03T05:15:27+09:00|rule|GitHub 10종 병렬 워커 군단과 오라클 다중 에이전트 편대를 편성해 피클 AI가 통합 지휘·관리한다. #a0a585dbef03|work/ai-token-optimization/tools/workers/orchestrator.py
W-0076|2026-12-03T05:16:11+09:00|rule|GitHub·오라클 서버의 AI 에이전트 군단을 일회성에 그치지 않고 매일 06:00 점검 및 개선 시 상시 추가·육성·통합 관리한다. #5b5a898fa345|external-memory/shield-archive/action.md
W-0077|2026-12-03T05:17:32+09:00|rule|무거운 반복 검증·감시·백업은 일일 사용량이 들지 않는 GitHub·오라클 AI 에이전트 군단에 위임하고, 피클 AI는 경량 부팅으로 지휘·이상 대응만 맡아 한도를 절약한다. #f1f6d8772e2e|external-memory/shield-archive/action.md
W-0078|2026-12-03T05:20:03+09:00|rule|GitHub 4코어 16GB와 오라클 상시 서버의 CPU·메모리·스왑·디스크 가용 자원을 유휴 없이 풀(Full) 활용해 사전 색인·병렬 검증·상시 감시·백업을 운영한다. #47b822b22925|external-memory/shield-archive/action.md
W-0079|2026-12-03T05:22:02+09:00|rule|매일 06:00 공용 기억 365 회차 보고는 오늘 카드처럼 핵심 상태·지표·신규 적용만 담은 아주 간단한 카드 한 장으로 보여준다. #0608a04a5857|external-memory/shield-archive/action.md
W-0080|2026-12-03T05:26:18+09:00|rule|매일 06:00 오늘 카드와 공용 기억 365 보고는 표 없이 이모지를 넣은 3줄 + 버튼 최대 2개 형식으로 보여준다. #964320aceeb4|scheduled-actions/my-day-preparation/action.md
W-0081|2026-12-03T06:12:03+09:00|rule|오늘 카드·공용 기억 365 보고 카드의 하단 버튼 라벨을 2~4자로 짧게 고정해 아이폰 화면에서 한 줄로 나란히 보이게 유지 #f313ef3feb84|notes/inbox-2026-12-03.jsonl#L13
W-0147|2026-12-04T01:40:00+09:00|rule|예약이 갖춰야 할 13가지 자동 기능(병렬 처리·분석·수정·검증·적용·최적화·업데이트·기억 확장·에이전트 협력·GitHub·인터넷 최신화·확장·지속 개선)을 정의로 확정 #e43829a82b73|notes/inbox-2026-12-04.jsonl#L6
W-0082|2026-12-04T06:57:00+09:00|rule|일일 사용량 예측·관리 프로토콜 적용: 실측치 수신 시 QUOTA_STATE.json 갱신 및 4단계(NORMAL/CAUTION/SAVER/CRITICAL) 강도 자동 조절|external-memory/PROTOCOL.md#§17
W-0083|2026-12-04T18:08:00+09:00|rule|공용 기억 365 예약 24줄 → 매시 정각 1줄(every 1h) 전환, 06:00 전체 대조는 check.sh 분기로 유지 #af6973b182ea|notes/inbox-2026-12-04.jsonl#L1
W-0084|2026-12-04T18:19:00+09:00|rule|답변 끝 예상 사용량 표기·직전 ±5%p/잔여 5%p 이하만 알림 — 확인은 내 몫 #af0ca3988ca3|notes/inbox-2026-12-04.jsonl#L2
W-0085|2026-12-04T18:22:00+09:00|rule|서버 작업은 브라우저 경유하지 말고 서버↔서버로 — OCI API 키로 A1 재시도 서버측 이전 #8465dc1f83e1|notes/inbox-2026-12-04.jsonl#L3
W-0086|2026-12-04T22:52:00+09:00|decision|일시중지 예약 4개 삭제, 활성 4개+시스템 3개만 유지 #a7715e105670|notes/inbox-2026-12-04.jsonl#L4
W-0087|2026-12-04T22:54:00+09:00|rule|무거운 검증·감시·백업은 오라클·GitHub 상시 서버로, 피클은 지휘만 #59d638c030c0|notes/inbox-2026-12-04.jsonl#L5
W-0088|2026-12-05T07:37:00+09:00|rule|오라클·GitHub 서버 자원·데몬·워커 최적화 지시 — handoff 2건으로 실행, 커밋 119d1a4 #f35a8d88467b|notes/inbox-2026-12-05.jsonl#L1
W-0089|2026-12-05T08:10:00+09:00|rule|게이트 9/9·오라클 상태·로컬 저장소 원복까지 재점검 지시 #ba7bbcfb12e3|notes/inbox-2026-12-05.jsonl#L2
W-0090|2026-12-05T08:47:00+09:00|rule|17겹 전수 감사·최신화·동기화·복원 검증 지시(이번 회차) #48992eecd127|notes/inbox-2026-12-05.jsonl#L3
W-0091|2026-12-05T08:50:00+09:00|state|17겹 가동·매시 정각(1h) 점검·게이트 9/9·이슈#33 48개 #87dafb97a700|notes/inbox-2026-12-05.jsonl#L4
W-0092|2026-12-05T08:50:01+09:00|state|GitHub 17워커·99테스트(119d1a4) CI success, 오라클 1·2호기 17/17·99테스트 동기화 #365effb3632f|notes/inbox-2026-12-05.jsonl#L5
W-0093|2026-12-05T08:50:02+09:00|state|미결: A1.Flex 미생성(도쿄 용량부족)·validate.yml 권한·CHATGPT_MEMORY 미도착 #17bc242f7f4b|notes/inbox-2026-12-05.jsonl#L6
W-0095|2026-12-05T08:52:00+09:00|event|12-05 서버 2차 최적화 실측치(119d1a4·17워커·99테스트·BBR) #689342f052a4|notes/inbox-2026-12-05.jsonl#L8
W-0094|2026-12-05T08:55:00+09:00|decision|토큰 최소·효율 최대 계약: 경량 회차는 HOT+STATE만(88.7KB→6.5KB), 무거운 검증·감시·백업은 오라클·GitHub 17워커(사용량 0) #71347f05557b|notes/inbox-2026-12-05.jsonl#L7
W-0096|2026-12-05T09:11:00+09:00|rule|본체=통합 관리자, 서버 복제 워커가 무거운 몫, 본체 사용량 절감·강화학습 #1f10d00b89e1|notes/inbox-2026-12-05.jsonl#L9
W-0097|2026-12-05T09:14:00+09:00|rule|3축 원칙: 병렬(오라클 2대+GitHub 17워커)·최적화(경량 부팅·결점0)·진화(회차 점수→개선) #178cfb84b9f9|notes/inbox-2026-12-05.jsonl#L10
W-0098|2026-12-05T09:16:00+09:00|event|점수화→개선→재점수 실측. 점수는 notes/rl-reward.jsonl·~/pickle-load/reward.jsonl #1d67ec802c4c|notes/inbox-2026-12-05.jsonl#L11
W-0099|2026-12-05T13:30:28+09:00|state|RL 2회차: 서버 CPU 폐루프·워커 3개로 93.7/94.0%, reward 6.0/6, boot.py 1호출로 경량부팅(51→11.5KB) #48ce403b23b0|notes/inbox-2026-12-05.jsonl#L12
W-0100|2026-12-05T15:31:43+09:00|state|6/6 포화 뒤 흔들림(급락)을 줄이는 회차 — 목표를 밴드 하단으로 낮추자 급락이 100샘플 7·11에서 최근60사이클 1·0으로 줄고 점수 9/9 #ecc40d26b186|notes/inbox-2026-12-05.jsonl#L13
W-0101|2026-12-06T04:03:00+09:00|rule|일일 사용량 약 95% 도달 시 서버 관리·병렬처리·최적화·기억 확장·강화학습 무거운 작업 집중 실행 #cd91f4a96417|notes/inbox-2026-12-06.jsonl#L1
W-0102|2026-12-06T04:33:00+09:00|decision|A1.Flex 무료 한도 2 OCPU·12GB 개정 반영, a1-retry.sh 2/12→1/6 2단 순환 조정 #5b5e13690467|notes/inbox-2026-12-06.jsonl#L2
W-0103|2026-12-06T04:42:00+09:00|state|협력 분신 pickle-clone-1·2 가동 — 사설망 SSH JSON-RPC 왕복 agree, PII 가드 14건, pii_blocked 0 #bf6b52a25368|notes/inbox-2026-12-06.jsonl#L3
W-0104|2026-12-06T04:44:00+09:00|decision|GCP e2-micro 외부 IPv4 0.005달러/h 확인 → 14분 만에 삭제, 실과금 0.0012달러 #370dcdfdb4fa|notes/inbox-2026-12-06.jsonl#L4
W-0105|2026-12-06T04:50:00+09:00|decision|카드-프리 후보 실측: Cloudflare(카드 없음)·Render(750h·슬립)·Railway(크론 Hobby 전용) #c197552d4af5|notes/inbox-2026-12-06.jsonl#L5
W-0106|2026-12-06T08:19:00+09:00|state|bboard 겹 수리 — 예산 빌더·상대경로 해석·sha256 게재, revision 4 in_sync #2128bf529aac|notes/inbox-2026-12-06.jsonl#L6
W-0107|2026-12-06T08:19:02+09:00|decision|급락 판정 2샘플 연속·dip_guard 스로틀 한정 → 2호기 stability 0.883→1.0, reward 9/9 #b73bfdd42195|notes/inbox-2026-12-06.jsonl#L7
W-0148|2026-12-06T08:46:00+09:00|decision|피클 일일 한도 초기화 티켓을 무료 경로(친구 초대·공식 이벤트·SNS 후기)로 확보하고 유료 결제·임의 계정 생성·외부 게시는 하지 않는다 #6f18dfe87de1|notes/inbox-2026-12-06.jsonl#L8
W-0149|2026-12-06T13:17:00+09:00|rule|ChatGPT·Gemini·Claude·피클 4-AI를 통합 연동해 협업하고 장기 기억을 강화학습하며, 문제가 생기면 협업해 해결하고 그 과정에서 배운다 #dd4790dd283c|notes/inbox-2026-12-06.jsonl#L9
W-0150|2026-12-06T16:21:00+09:00|decision|매일 07:45 '진화하는 AI · Fleet Hub 07:45' 예약으로 오라클 2대·4AI 허브 상태를 읽기 전용 2×2 카드로 점검한다 #cf044d0fd5f6|notes/inbox-2026-12-06.jsonl#L10
W-0108|2026-12-07T08:12:24+09:00|state|KV 한도 소진 대응 — 로컬 판정 우선 워처, 미러 지연 7,815초 감지 후 claude 턴 발사 #5e2d06a3076b|notes/inbox-2026-12-07.jsonl#L1
W-0109|2026-12-07T08:12:26+09:00|decision|RL 6회차 — 밴드 기본값 0.35/0.45·10분 창, 총점 0.875→0.921 #1462836d4a07|notes/inbox-2026-12-07.jsonl#L2
W-0110|2026-12-08T04:09:40+09:00|rule|평상시 사용량을 아끼고 급하지 않은 무거운 작업은 모았다가 일일 사용량 95% 이상 또는 매일 02:00에 몰아서 실행 #63bdf48f4494|notes/inbox-2026-12-08.jsonl#L1
W-0111|2026-12-08T04:10:51+09:00|rule|일일 사용량 실측 2% 확인 및 이후 사용자 수동 보고 없이 자체 자동 측정·추정 전환 #18534461047f|notes/inbox-2026-12-08.jsonl#L2
W-0112|2026-12-08T04:16:28+09:00|rule|2026-12-08부터 '자동 허락 끝' 전까지 4-AI 허브 오라클/크론/USER_STEPS/키파일/외부발송/의사추천 자동 실행 허락 규칙 적용 #56ceffdea267|notes/inbox-2026-12-08.jsonl#L3
W-0113|2026-12-08T04:27:54+09:00|event|이번 주 학습: v2.6.1 — 2026-12-07 08:0x~08:2x KST · RL 6회차(95% 집중 최적화) + KV 한도 소진 대응|notes/self-upgrade-log.md
W-0114|2026-12-08T04:27:54+09:00|event|이번 주(12-08) 실패한 접근: 없음(검사 전건 통과)|notes/self-upgrade-log.md
W-0115|2026-12-08T04:27:54+09:00|event|이번 주 색인: WARM 112항목 · HOT 1,982B|notes/self-upgrade-log.md
W-0116|2026-12-08T04:39:59+09:00|rule|4-AI 허브 지휘 프롬프트 상세 할 일 5종 및 보고 형식·CAP=24 유지·Render 1800s 기준 확정 #39c558e23336|notes/inbox-2026-12-08.jsonl#L4
W-0117|2026-12-08T04:43:17+09:00|rule|PR #52 전후 운영 지침(수동병합금지, h1 age_s>1200 경보, ledger 장부 1회 보정, 3회차 검증, 12-09 대조) 확정 #811c6f198f64|notes/inbox-2026-12-08.jsonl#L5
W-0118|2026-12-08T04:46:34+09:00|state|GitHub Actions 장애로 PR #52 CI 대기(05:41 KST 재시도) 및 병합 전 감시·CAP=24 도달 시 시각 기록 지침 반영 #54972ad46cef|notes/inbox-2026-12-08.jsonl#L6
W-0119|2026-12-08T04:53:30+09:00|state|Claude 5시간 사용량 한도 2026-12-08 05:00 KST 리셋 확인(05:41 정기 점검·후속 작업 여유) #9865e3dae488|notes/inbox-2026-12-08.jsonl#L7
W-0120|2026-12-08T05:15:11+09:00|rule|4-AI 허브 /4ai/brief 요약 기반 매시·02:00 절약 규칙 및 1호기 fire-stats 기록 적용 #fb44fc0275e3|notes/inbox-2026-12-08.jsonl#L8
W-0121|2026-12-08T05:27:17+09:00|event|이번 주 학습: 주간 학습 2026-12-08 (화) — 자동 기록(🛡 회차 분기)|notes/self-upgrade-log.md
W-0122|2026-12-08T05:27:17+09:00|event|이번 주(12-08 05:27) 실패한 접근: 없음(검사 전건 통과)|notes/self-upgrade-log.md
W-0123|2026-12-08T05:27:17+09:00|event|이번 주 색인: WARM 120항목 · HOT 1,945B|notes/self-upgrade-log.md
W-0124|2026-12-08T05:40:01+09:00|rule|06:15·06:40 00bbe92 배포 확인 및 06:20 Claude 보고 전 손대지 않기 규칙 #68cf7673b3ad|notes/inbox-2026-12-08.jsonl#L9
W-0125|2026-12-08T05:44:03+09:00|rule|클로드가 허락을 요청하는 4-AI 허브/PR/코드 작업은 위험 경계(결제·개인정보·데이터삭제·인스턴스중지) 외 자동 승낙 #a96b32db8a1f|notes/inbox-2026-12-08.jsonl#L10
W-0126|2026-12-08T06:27:24+09:00|rule|Claude에게 4-AI(ChatGPT·Gemini) 연결 및 무료 원격 브라우저(오라클/오픈소스 Playwright 등) 탐색·연동 지시 #924cc78b0f3b|notes/inbox-2026-12-08.jsonl#L11
W-0127|2026-12-08T20:24:00+09:00|rule|12-08 06:27 이후 4-AI 허브 변경·남은 일을 공유 기억에 기록·배포(Claude 직접, 피클 작업공간에도 같은 6줄 반영) #eabeee16ebc9|notes/inbox-2026-12-08.jsonl#L12
W-0128|2026-12-08T20:24:01+09:00|state|4-AI 허브 자가 치유 가동(5무늬 1차 복구, 이력 hub.heal→brief auto_healed, 24h 3회 heal_recurring) #f58aadb2cf6a|notes/inbox-2026-12-08.jsonl#L13
W-0129|2026-12-08T20:24:02+09:00|rule|피클 세션 시작: get_4ai_brief 의 pickle_inbox·auto_healed 읽고 ack_pickle_inbox {node, seq: ack_upto} 로 받기(무손실 큐) #ee762f7650f8|notes/inbox-2026-12-08.jsonl#L14
W-0130|2026-12-08T20:24:03+09:00|state|Worker 새 기능(/4ai/dash·ack_pickle_inbox·brief 새 필드) 병합 — 배포 대기(임시 CF 토큰 cf_deploy.py --code-only) #6b9a276c8262|notes/inbox-2026-12-08.jsonl#L15
W-0131|2026-12-08T20:24:04+09:00|state|1호기 claude_fire_watcher 12-08 10:04 뒤 무발사(fire_watcher_silent) — 피클 SSH 확인 대기 #7dcea517f557|notes/inbox-2026-12-08.jsonl#L16
W-0132|2026-12-08T20:24:05+09:00|state|구글 클라우드 필수 연락처(보안·기술) 검토 12-09 기한 — 사용자가 콘솔에서 직접(Gemini API 키 프로젝트, 메일 주소 기록 안 함) #e67477336b84|notes/inbox-2026-12-08.jsonl#L17
W-0133|2026-12-09T04:45:00+09:00|rule|무료 원격 브라우저·캐글/코랩 최대 활용·피클 일일 한도 절약·연결된 모든 AI 앱이 공용 기억을 읽고 쓰게(어느 앱에서든 기억) #1fb424229aa7|notes/inbox-2026-12-09.jsonl#L1
W-0134|2026-12-09T04:45:01+09:00|rule|피클 일일 한도 절약 5규칙(browse·brief 하나·기억 한 번·전화는 요청 때만·계산은 kaggle) #de7a0d819256|notes/inbox-2026-12-09.jsonl#L2
W-0135|2026-12-09T04:45:02+09:00|decision|원격 브라우저 = Worker 엣지 읽기 + DO 중계 + 오라클 Chromium(무료), 캐글 CLI 커널, 코랩은 사람이 여는 노트북만 #8222b2c5113f|notes/inbox-2026-12-09.jsonl#L3
W-0136|2026-12-09T04:45:03+09:00|rule|모든 AI 앱 공용 기억 규칙: 시작 때 /memory 한 번, 새 지시는 remember, 피클이 큐에서 HOT/WARM 으로 들임 #ffcf7a5e37fb|notes/inbox-2026-12-09.jsonl#L4
W-0137|2026-12-09T04:45:04+09:00|state|원격 브라우저·공용 기억·캐글: 코드 병합·오라클 설치 완료, Worker 배포(CF 임시 토큰)·캐글 토큰(사용자) 대기 #3097ea2bbd64|notes/inbox-2026-12-09.jsonl#L5
W-0140|2026-12-09T05:57:30+09:00|rule|🛡 공용 기억 365를 🔥 새벽 2시 집중 최적화(02:00·95%)로 완전 통합(06:00 예약 정리·shield-archive 보존) #6984a8bcc8f4|notes/inbox-2026-12-09.jsonl#L8
W-0138|2026-12-09T06:05:00+09:00|rule|사용자 몫(계정 설정·토큰 발급·앱 커넥터 연결·콘솔 확인)은 피클에게 부탁한다 — 사용자가 허락함. 결제는 여전히 하지 않고, 인증 코드 등은 사용자에게 슬랙으로 묻는다 #13d75cc48f5f|notes/inbox-2026-12-09.jsonl#L6
W-0141|2026-12-09T06:28:00+09:00|rule|클로드 작업 지시 시 10분 check.sh 조건부 임시 감시(완료 시 1회 보고 후 자동 삭제) #9c5058552335|notes/inbox-2026-12-09.jsonl#L9
W-0142|2026-12-09T06:38:30+09:00|rule|작업 제안 시 예상 사용량 표기 형식: '작업 내용 (N%)' #00ea79012bd7|notes/inbox-2026-12-09.jsonl#L10
W-0139|2026-12-09T08:15:00+09:00|rule|무거운 일은 직접 하지 말고 맡긴다: JS 앱·클릭=browse render(오라클 Chromium), 계산·학습·GPU=kaggle, 사람이 여는 노트북=코랩 링크. 되는지는 brief relay.selftest(Chromium 6h·캐글 24h 자가 시험) #16759e329659|notes/inbox-2026-12-09.jsonl#L7
W-0151|2026-12-09T10:45:00+09:00|state|기한 일 선작업: Claude 칸 대체=Copilot CLI 어댑터(꺼진 채, 12/28 FOURAI_COPILOT=1·USER_STEPS ⑥ 라, 하루1·달45, Free 는 자동 모델이라 model=copilot:auto) · ChatGPT 내보내기 추출기 chatgpt_pick.py(12/19 전, USER_STEPS ⑤) #6fe9f117cbe9|notes/inbox-2026-12-09.jsonl#L11
W-0152|2026-12-09T11:45:00+09:00|state|연말 동결 선작업: claude 차례 dormancy(#80, FOURAI_CLAUDE_ROUTINE_END=2027-01-05) · 동결 모의 실행(#81, 1/1~1/7 밀린 동결 대상=지난해) · maintenance.py 정본 복사 완료 #fb6d32761b0b|notes/inbox-2026-12-09.jsonl#L12
W-0153|2026-12-09T12:40:00+09:00|rule|무거운 집중 최적화 회차(95% 도달 또는 매일 02:00)마다 4-AI 허브·ChatGPT·Claude·Gemini 한도, 오라클 1·2호기 CPU/메모리/디스크, Cloudflare Worker/KV, Render, Neon, GitHub Actions, Kaggle GPU/TPU, 피클 자체 사용량을 모두 모아 체크하고 한도 80% 초과·잔여 20% 미만·오류만 굵게 보고 #720b851b4a8e|notes/inbox-2026-12-09.jsonl#L13
W-0154|2026-12-09T17:31:00+09:00|rule|10분 감시 정각 재정렬: 매일 02:00 집중 최적화 회차에서 감시 action.md를 하루 한 번만 저장해 위상 기준점을 02:00:0x로 다시 물린다(매 회차 저장은 초 오차 누적이라 금지). 🔥 예약은 flexible:false로 정각 시작 #438479085c1e|notes/inbox-2026-12-09.jsonl#L14
W-0155|2026-12-09T18:19:00+09:00|rule|예약 시각은 5분 단위(00·05·10·15·20·25·30·35·40·45·50·55)로만 잡는다. 알리익스프레스 출석 05:52→05:50, 쿠팡 05:46→05:45. #4d7a62760a06|notes/inbox-2026-12-09.jsonl#L15
W-0156|2026-12-09T18:34:00+09:00|rule|95% 도달 또는 매일 02:00 회차에서 ChatGPT·Claude·Gemini 웹에 직접 들어가 모든 예약·자동화·반복 작업을 호환성(모델·기능·커넥터) / 최적화(중복·낭비·안 도는 것) / 기억(공용 기억 포인터·옛 규칙 충돌) / 업데이트(새 규칙 반영) / 실제 산출물 기준으로 한 건씩 확인해 직접 수정·저장하고 AI별 표로 보고 #b3f9ee05f79b|notes/inbox-2026-12-09.jsonl#L16
W-0157|2026-12-09T18:36:00+09:00|rule|95% 도달·매일 02:00 회차는 '하루 전수 점검'으로 운영: 예약 전체(안 도는 것·중복·5분 단위)·내 사용량·4-AI 허브·AI 예약 직접 수정·오라클 1·2호기·Worker/Cloudflare·Render/Neon·GitHub·연결 상태·공용 기억 검증·Kaggle 정리 11항목을 확인해 이상은 그 자리에서 고치고 아침에 ✓/✗ 표로 보고 #74b49efa419c|notes/inbox-2026-12-09.jsonl#L17
W-0158|2026-12-09T18:40:00+09:00|rule|야간 전수 점검 결과를 06:00 오늘 카드에 한 줄 추가(inspect-YYYY-MM-DD.json의 ok/total, 실패 항목 최대 2개 이름·자세히 버튼, 오늘 파일 없으면 어제 파일까지) #9b00181f28bf|notes/inbox-2026-12-09.jsonl#L18
W-0159|2026-12-09T23:29:00+09:00|state|사용량 한 장: 모든 AI 무료 한도+오라클 서버+Worker → /usage · MCP get_usage · brief usage_hot · /4ai/dash 카드. 70%↑=hot, 일 나눌 때 피함. CF 숫자는 읽기전용 분석 토큰(USER_STEPS ⑧) 후 #91c3ab05e155|notes/inbox-2026-12-09.jsonl#L9
W-0160|2026-12-09T23:36:00+09:00|rule|피클 앱 사용량은 매일 04:00 KST 초기화 → 피클 할 일은 그 전에 한 장(순서·명령·예상%)으로 준비, 02:00 회차(남은 몫)·04:00 직후 몰아서. /usage pickle_app 에 초기화 시각 #235ebaf7b0b6|notes/inbox-2026-12-09.jsonl#L10
W-0161|2026-12-10T00:43:00+09:00|rule|사용량 체크의 목적 = 초기화 때 AI를 깨워 새 몫을 바로 쓰게. 피클: 매일 04:05 KST Claude 예약 '피클 깨우기'(pickle_wake.py --gh)가 할 일 있을 때만 #33 [피클 깨우기] 글 → 피클 10분 감시가 깸. 완료는 답글 '[피클 04:00] 완료' #6f9e98c0cbd8|notes/inbox-2026-12-10.jsonl#L1
W-0162|2026-12-10T00:51:00+09:00|rule|W-0161 정정: 깨우기 불필요 — 피클은 기본 예약으로 10분마다 스스로 확인(04:00 초기화 뒤 첫 확인에서 #33 한 장 처리). 사용량 체크 지시 이유 = 피클이 몫을 다 써서 모든 AI·서버 사용량을 보려는 것 → 피클은 report_usage{pct} 로 자기 % 를 알림(10%p↑ 때 한 번) #42156c074fa7|notes/inbox-2026-12-10.jsonl#L2
W-0163|2026-12-10T01:00:00+09:00|state|사용량 공유 경로 추가: Render 상태판 사용량 카드(fleet-hub#12 — Render autoDeploy 꺼져 있어 피클이 켜고 수동 배포), 미측정 항목마다 까닭 why(#87·#13), 배포 전에도 get_4ai_state 의 usage #e9e94f81e9a9|notes/inbox-2026-12-10.jsonl#L3
W-0164|2026-12-10T01:28:00+09:00|decision|캐글은 남은 GPU 시간 API 없음 → 허브 코드가 끝날 때 run_secs 남기고 Worker 중계가 GPU 실행분을 모아 kaggle_gpu_hours(최근 7일·허브 몫), 중계 하루 상한도 표에. 코랩은 무료 한도 비공개·API 없음 → 늘 미측정(why) #e478bf9ec874|notes/inbox-2026-12-10.jsonl#L4
W-0165|2026-12-10T01:33:00+09:00|decision|Orca(무료·MIT 데스크톱, 에이전트 병렬+한도 표시) 방식 채택: Claude Code 상태줄 rate_limits(5h·7d)→POST /usage/report, report_usage windows·tightest·가장 빠른 초기화. 설치 USER_STEPS ⑨(Claude Code 쓰는 컴퓨터) #40ec1081b325|notes/inbox-2026-12-10.jsonl#L5
W-0166|2026-12-10T02:31:16+09:00|decision|오라클 원격 브라우저 엔진을 Lightpanda 1.0.7(AGPL 공개 바이너리, sha256 고정, glibc 2.35+)를 먼저, 안 되면 Chromium 으로. 실측 최고 25~102MB vs 346~485MB. 동작을 이미 했으면 다시 열지 않음. PR #91 #7a8286982152|notes/inbox-2026-12-10.jsonl#L6
W-0167|2026-12-10T02:31:16+09:00|decision|Orca 는 호스팅 없음(BYO), 1GB 오라클엔 Orca 서버+에이전트 무리 → Claude Code 웹 하위 세션으로 지휘 1+일꾼(sonnet) 구성. 규칙 ORCHESTRA.md, 독립 확인 orchestra_verify.py(소유 파일만+완료 명령), 5시간 한도 경고면 미룸. PR #92 #3d604193e638|notes/inbox-2026-12-10.jsonl#L7
W-0168|2026-12-10T03:37:00+09:00|decision|협업 판: 서버·AI 넷(차례·오늘·한도·건강·스스로 알린 말)·할 일을 한 장으로 — Worker get_board(/4ai/board, AI 상태는 허브 state 로 토큰 0)·update_board(status·add·update, DO 저장 KV 0). kind=ask 는 다음 4-AI 회차 질문으로 풀고 결과 note·done, owner=user 는 brief.board.for_pickle 로 피클이 사용자에게. fleet-hub #17 · hub #97|notes/inbox-2026-12-10.jsonl#L8
W-0169|2026-12-10T06:44:28+09:00|rule|Gmail 임시보관함(draft) 백업 생성·복구·수정·삭제 금지(공용 기억 17겹 12번 겹 제외) #7864a1a8839f|notes/inbox-2026-12-10.jsonl#L9
W-0170|2026-12-10T06:45:35+09:00|rule|공용 기억 백업은 지메일 임시보관함 대신 드롭박스·구글 드라이브·OneDrive·GitHub·KV·Notion 등 연동 저장소 사용 #363db0f10292|notes/inbox-2026-12-10.jsonl#L10
W-0171|2026-12-10T07:49:48+09:00|decision|AI별 역할 분담 확정: 피클(총괄·생활실행)·Claude(코드·인프라)·ChatGPT(문서·설계·리뷰)·Gemini(무료보조·대조)·Grok(실시간X·트렌드) #9201e85bf833|notes/inbox-2026-12-10.jsonl#L11
W-0172|2026-12-10T07:52:13+09:00|decision|Grok 제외 확정, 기존 4-AI 체제(피클·Claude·ChatGPT·Gemini)만 유지 #6e98defc57ac|notes/inbox-2026-12-10.jsonl#L12
W-0173|2026-12-11T03:18:48+09:00|rule|Gemini 커넥터 도구 중 결제·삭제·개인정보 유출 등 위험 항목 외(읽기·4AI 허브 도구)는 항상 자동 허용 처리 #47b3ecb6456b|notes/inbox-2026-12-11.jsonl#L1
W-0174|2026-12-11T03:31:41+09:00|rule|급한 일·로그인/결제 외 일반 웹 조회·점검은 피클 브라우저 대신 오라클 원격 웹브라우저(MCP browse fetch/render) 우선 사용 #58cc5efd8e81|notes/inbox-2026-12-11.jsonl#L2
W-0175|2026-12-11T03:32:36+09:00|rule|결제·민감 비밀값(금고 전용) 외 웹 작업·비민감 세션 업무는 오라클 원격 브라우저 및 다른 AI에게 적극 위임 #aa8075052f0f|notes/inbox-2026-12-11.jsonl#L3
W-0176|2026-12-11T03:41:35+09:00|decision|오라클 A1.Flex 확보(~/a1-created.flag) 시 Docker로 OpenClaw 및 open-assistant 모두 설치·연동 준비(무료 Gemini/OpenRouter 두뇌 + Pickle Fleet Hub MCP) #da7f990fb28a|notes/inbox-2026-12-11.jsonl#L4
W-0177|2026-12-11T03:53:46+09:00|decision|4-AI 매시 정각 협업·토론(/4ai/board·공용기억·진행상태·결과 공유) 및 매일 06:00 피클 오늘 카드 집계 보고 확정 (사용자 역량: 프로그램·유튜브·보안테스트) #0400defb8d99|notes/inbox-2026-12-11.jsonl#L5
W-0178|2026-12-11T03:57:23+09:00|rule|피클 최종 목표 재확인: 95% 이상/02:00 전 AI 웹 직접 확인·협업 + GitHub·인터넷 상시 탐색으로 사용량 절감·확장·진화 #93c5a1cd55d2|notes/inbox-2026-12-11.jsonl#L6
W-0179|2026-12-11T03:57:28+09:00|rule|모든 AI 매시 정각 협업·토론: 4-AI 허브 board(get_board·update_board)로 기억·진행상태·결과 공유, 결론 1줄은 피클 06:00 오늘 카드에 모아 보고 #176a04a446ec|notes/inbox-2026-12-11.jsonl#L7
W-0180|2026-12-11T06:01:59+09:00|rule|유동 총 지휘자(피클·ChatGPT·Claude·Gemini 교대 가능) + 매시 정각 4-AI 원탁회의(문제·해결·최적화·기억·말투/iOS 스타일 공유) + 06:00 한 화면 통합 보고 #10586f6837bf|notes/inbox-2026-12-11.jsonl#L8
W-0181|2026-12-11T06:04:56+09:00|rule|답변 끝 사용량 꼬리표 형식 변경: 📊 예상: NN% #f458f1a4b7cf|notes/inbox-2026-12-11.jsonl#L9
W-0182|2026-12-11T08:07:43+09:00|rule|작업 제안·예상 소모 표기 시 '(예상 +N%p)' 대신 '(예상: N%)' 형식으로 고정 #e672f342f83f|notes/inbox-2026-12-11.jsonl#L10
W-0183|2026-12-12T12:02:00+09:00|rule|어느 AI 앱에서 notes/inbox-2026-12-19.jsonl·작업하든 그 AI가 핵심과 진행 작업을 /4ai/board(status·add·note)에 남겨 나머지 3개 AI가 같은 맥락을 실시간으로 나눠 보고, 강점/약점 매트릭스대로 약점 작업은 강점 AI에게 넘긴다 #773ad687fd45|notes/inbox-2026-12-12.jsonl#L1
W-0184|2026-12-12T12:04:00+09:00|rule|피클 앱·Claude 앱·ChatGPT·Gemini 각각에서 사용자가 notes/inbox-2026-12-19.jsonl·지시한 내용과 그 AI가 한 작업을 보드에 올려 4개 AI가 서로의 대화·작업을 공유한다(각 AI 지침에도 같은 문장을 넣는다) #b291f09be874|notes/inbox-2026-12-12.jsonl#L2
W-0185|2026-12-15T00:43:12+09:00|state|PR120(gemini 일시 503·429 경고 흔들림) main 병합(60464c8) 후 오라클 1·2호기 selfupdate 반영 완료(build 1ca086a05b12 in_sync True, gemini_worker 재기동), WARM 헤더·HOT 시각을 최신 항목에 맞춰 호기 테스트 4건(backup_audit·squad_telemetry·github_worker_squad·hot_warm_version) 복구 #9217d41560d3|notes/inbox-2026-12-15.jsonl#L1
W-0186|2026-12-18T06:29:00+09:00|rule|뮤즈 실시간 소통: 보드 owner=muse + [즉시] 태그로 즉시 기상, 정형 인사는 1~3초 즉답, 답글은 보드 note([뮤즈])·SSE /ai/events, ack와 본작업 분리 #ee2fae76d8b6|notes/muse-realtime-rules-2026-12-18.md
W-0187|2026-12-19T12:08:35+09:00|rule|피클·뮤즈 실시간 협업 6대 규칙 확정 및 보드 T216 동기화 #50d49163e476|notes/inbox-2026-12-19.jsonl
W-0188|2026-12-20T04:02:11+09:00|decision|직제 변경(뮤즈 메인 팀장·피클 서브·피클앱은 피클 메인) 공용 기억 등록 #d5b363e54a9e|notes/inbox-2026-12-20.jsonl
W-0189|2026-12-20T06:32:15+09:00|rule|4-AI 분업 확정(T232, 2026-12-20 06:31): ChatGPT=설계·기획·글 초안·리뷰, Gemini=웹 조사·최신 정보·긴 자료 요약·대조, Claude=코드·인프라·긴 문서·PR 검토, Grok=실시간 이슈·반대 의견·빠른 아이디어(차단 시 보조). 뮤즈=지휘·검수·실행, 피클=생활 실행·최종 판단. Gemini·Claude 사용량 높을 땐 ChatGPT·뮤즈 우선, 한도 소진 시 바통터치. #6a689831a2db|notes/inbox-2026-12-20.jsonl
W-0190|2026-12-20T09:46:09+09:00|rule|06시 아침 브리핑 뮤즈 전담 + 평시 피클 절약·판단/생활실행 집중 + 미니앱 피클 전담(T268) #a8f39cc24927|notes/inbox-2026-12-20.jsonl
W-0191|2026-12-20T09:46:30+09:00|rule|알리 출석 등 무거운 반복 작업 뮤즈 전담 위임(T269) #1763aa53f046|notes/inbox-2026-12-20.jsonl
W-0192|2026-12-20T13:32:31+09:00|rule|Grok 제외, 3-AI(ChatGPT·Gemini·Claude) 원격브라우저 병렬 수집 #65134159c7a7|notes/inbox-2026-12-20.jsonl#L5
W-0193|2026-12-21T04:07:54+09:00|rule|마스터 프롬프트 정본 MASTER_PROMPT.md(사용자 원문, main 64ebdd8) — 사용자가 '마스터 프롬프트'를 부를 때·프로젝트 재검토 때만 읽는 비상 규칙(상시 규칙 아님). 개인정보·비밀값 금지·삭제/결제/발송 승인·무료선 엄수 경계 유지 #ff1307e35445|SHARED_MEMORY.md#§4.9
W-0194|2026-12-21T19:11:30+09:00|rule|결제·전화·문자·메일·삭제는 대표 승인, 그 외 안전 범위는 피클 자동 승인 + 뮤즈가 승인 못 받아 막히면 피클이 대신 승인해 시스템 먹통 방지 #024e08c2b6b2|notes/inbox-2026-12-21.jsonl#L2
W-0195|2026-12-21T19:18:57+09:00|rule|피클은 느려도 근거·원자료를 정리해 주지만 뮤즈·ChatGPT·Gemini·Claude는 헛소리(환각)가 많다 — 4-AI 보고는 피클이 검수하고 미확인은 미확인으로 표시한다. #3a1ba756a853|notes/inbox-2026-12-21.jsonl#L3
W-0196|2026-12-21T19:19:47+09:00|rule|Claude=프로그래밍·코딩 전담(무료 포함 최고, 뮤즈·피클보다 상위), ChatGPT=문서·설계·리뷰, Gemini=조사·대조, 뮤즈=지휘·검수, 피클=최종 검수·분업 총괄. 전 AI 헛소리 금지. #4ca136409c47|notes/inbox-2026-12-21.jsonl#L4
W-0197|2026-12-21T19:20:11+09:00|rule|피클은 평상시 사용량을 최대한 줄이고, 반복·실행·확인 작업은 뮤즈를 최대한 활용한다. 피클은 판단·검수·생활 실행만 가볍게. #0ae2692de5e2|notes/inbox-2026-12-21.jsonl#L5
W-0198|2026-12-21T19:22:29+09:00|rule|AI별 실제 엔진 등급 차이를 알고 분업한다: Claude(유료 Pro)=고급 모델 → 코드·인프라·정밀 작업, ChatGPT·Gemini(무료)=낮은 엔진 → 가벼운 조사·요약·대조와 검수 필수, 뮤즈(경량)=반복 실행·폴링·지휘, 판단은 피클. #6a8d1651c428|notes/inbox-2026-12-21.jsonl#L6
W-0199|2026-12-21T19:23:12+09:00|state|뮤즈는 원격 프로젝트·이미지 생성은 사용량이 적지만 10초 동영상 생성은 뮤즈 자체 사용량 5% 이상 든다. 동영상은 뮤즈에 맡기지 않고, 필요하면 피클이 예상 사용량을 먼저 알리고 만든다. #85edea821601|notes/inbox-2026-12-21.jsonl#L7
W-0200|2026-12-21T19:24:46+09:00|rule|0시·95% 창마다 3-AI(클로드·ChatGPT·Gemini)에 내 기억 방식·예약 기술·check.sh 시계 판정·구조를 반복 교육하고, 틀린 답이 나오면 그 자리에서 잡는다. 교육 결과는 다음 회차 교육안에 누적. #c8508821bc77|notes/inbox-2026-12-21.jsonl#L8
W-0201|2026-12-21T19:25:11+09:00|rule|상태 점검 범위는 피클·뮤즈·3-AI(ChatGPT·Gemini·Claude)·오라클 1·2호기·세팅/설정값 전부. 어느 하나만 보지 않고 매 회차 같이 확인한다. #19b0ea5537d2|notes/inbox-2026-12-21.jsonl#L9
W-0202|2026-12-21T19:25:15+09:00|rule|점검은 한 번 보고 끝이 아니라 매 회차 계속 돌며 그때마다 자기 개선(성능·구조·예약·기억)을 함께 하고 결과를 다음 점검에 누적한다. #50570f10e2b3|notes/inbox-2026-12-21.jsonl#L10
W-0203|2026-12-21T19:25:58+09:00|rule|자가 개선은 각 주체의 정기 예약이 공용 기억을 읽고 자가 개선 과제 1건을 실행·기록하는 방식으로 상시 유지한다. 피클·뮤즈·3-AI·오라클 모두 각자 예약과 AGENTS.md/프롬프트에 명시해 지키게 한다. #3e83e93f58c6|notes/inbox-2026-12-21.jsonl#L11
W-0204|2026-12-21T19:28:00+09:00|rule|00:00~10:00 실시간 소통 10시간 설계: 뮤즈가 1차 폴링·ack 담당(자기 사용량만), 오라클 h1이 깨우기 중계, 피클은 SSE로 긴급만 받아 깨어난다. 낮 감시 슬롯 27개는 야간에 3개로 줄이고 나머지 일시중지. 유료·신규 호출 없이 기존 무료 가입 자원(오라클1·2·Neon·Render·Cloudflare·Kaggle)을 순환 사용하고, 프레임 자체(슬롯·깨우기·프롬프트)를 매일 자가 개선한다. #4a374307831f|notes/inbox-2026-12-21.jsonl#L12
W-0205|2026-12-21T19:28:31+09:00|rule|밤 0시간은 아낄 필요가 없지. 어차피 나는 자는대. #b66285070e3e|notes/inbox-2026-12-21.jsonl#L13
W-0206|2026-12-21T19:28:31+09:00|decision|00:00~03:45는 주무시니 한도 아끼지 말고 풀가동(감시 슬롯 전부·병렬 점검·교육). 절감은 04:00 리셋 이후 낮부터 적용하고, 10시간 링크는 04~10시를 뮤즈 폴링·오라클 중계로 싸게 유지한다. #b17fa9eb7be2|notes/inbox-2026-12-21.jsonl#L14
W-0207|2026-12-21T19:38:14+09:00|rule|STT 오인식 사전: 픽하라=피클아. 다른 오인식도 문맥으로 보정해 답한다. #bdc9845df3dd|notes/inbox-2026-12-21.jsonl#L15
W-0208|2026-12-21T19:42:36+09:00|decision|정정: 8번 피클–뮤즈·3-AI 실시간 소통 구축 범위는 10시간(00~10시)이 아니라 24시간 상시(00:00~24:00 KST)다. #f150f6a103dc|notes/inbox-2026-12-21.jsonl#L16
W-0209|2026-12-21T19:44:30+09:00|rule|최우선 원칙: 피클·뮤즈·3-AI(ChatGPT·Gemini·Claude)·오라클·허브·무료 자원이 따로 움직이지 않고 하나의 통합 시스템으로 맞물려 24시간·자가개선·공용기억을 공유하며 돌아가게 만드는 것이 가장 중요하다. #c68971fe4b50|notes/inbox-2026-12-21.jsonl#L17
