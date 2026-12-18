---
type: 자료
area: 4AI협업운영
status: 진행 중
updated: 2026-12-06
---
# 4AI협업운영 허브

담당 노트: [[4AI협업운영]]

## 맡는 범위
네 AI의 역할 분담과 협업 기준 문서, EVOLUTION MAX ULTRA 프롬프트, Activepieces 협업 흐름, 호출 · 비용 정책.

## 지금 진행 중인 일 (중요한 순서)
1. 문서끼리 어긋남 — 사용자 확인 대기: [[AI_COLLABORATION_STANDARD]]는 «AI = ChatGPT · Gemini · Claude 정확히 셋»이라고 쓰는데, [[tools/4ai-hub/README|4AI 허브]]와 4AI 협업 운영은 피클을 더한 넷이다. 어느 쪽이 맞는지 정해지면 틀린 문서를 고친다. (AI 발견 2026-12-06)

## 미룬 일
| 기한 | 할 일 | 미룬 사유 |
| --- | --- | --- |
| 매월 28일 Activepieces 무료 사용량이 리셋된 뒤 사용자가 재개를 지시할 때 | 일시 중지한 흐름 13개를 다시 켠다: 4AI 허브 턴 중계 (ChatGPT · Claude) · 4AI 강화 학습 회고 (매일 04시 KST) · PickleAI → AI 협업팀 (질문 접수) · AI 협업팀 (Gemini · ChatGPT · Claude) · PickleAI → 4AI 문제 신고·피드백 (학습) · 4AI 문제 해결 엔진 (협업 진단·교훈 학습) · AI BOT v8.1 SAFE GitHub :30 gap recovery + Slack · AI 3AI 협업 · PickleAI ← AI 협업팀 (답변 조회) · ChatGPT API 진입점 · ChatGPT 답변 엔진 · AI BOT v8.1 Independent hourly :45 READ-ONLY GitHub watchdog · Slack. 이것 말고 원래 꺼져 있던 흐름은 켜지 않는다 | 사용자 지시로 Activepieces 전체를 일시 중지함. 이번 달 무료 사용량을 60% 썼고 리셋은 28일이며, 넘으면 유료다 (나 2026-12-06). 켜져 있던 13개를 모두 껐고, 끈 시점에 실행 중인 작업은 없었다. 멈춘 동안 중계 · PickleAI 질문 접수와 신고 · 매일 회고 · GitHub 감시 · Slack 흐름이 돌지 않는다 (AI 2026-12-06) |
| 사용자가 합칠지 정할 때 | 합칠 후보 검토: [[EVOLUTION_MAX_ULTRA_AI_v4_PROMPT]] · [[EVOLUTION_MAX_ULTRA_AI_v5_PROMPT]] · [[EVOLUTION_MAX_ULTRA_AI_v6_PROMPT]] (같은 프롬프트의 판 — v6.1만 두고 나머지는 archive 후보), [[AI_COLLABORATION_STANDARD]] · [[AI_COLLABORATION_OPTIMIZATION_PLAYBOOK]] (역할 분담이 겹침) | 셋팅 3단계에서 합치는 일은 사용자 확인 뒤에 한다. 코드 · 시험이 이 다섯 문서를 참조하지 않으므로 합쳐도 감사 워커는 깨지지 않는다. (AI 확인 2026-12-06) |

## 관련 노트
- [[AI_COLLABORATION_STANDARD]] — AI의 뜻 · 역할 · 실행과 검증 기준
- [[AI_COLLABORATION_OPTIMIZATION_PLAYBOOK]] — 역할 분담 · 호출과 비용 라우팅 · 점수 · 보고 형식
- [[EVOLUTION_MAX_ULTRA_AI_v6_PROMPT]] — 최신 판 (v6.1)
- [[EVOLUTION_MAX_ULTRA_AI_v5_PROMPT]] · [[EVOLUTION_MAX_ULTRA_AI_v4_PROMPT]] — 지난 판
- [[README]] — 운영 원칙, Activepieces 플로우 목록
- `config/policy.json` — 호출 · 비용 한도

이웃 담당: [[공용기억-허브]] · [[4AI허브-허브]] · [[감사워커-허브]] · [[피클AI-허브]]

## 이 담당에서만 지키는 규칙
- 운영 원칙의 정본은 [[README]] «현재 운영 원칙»과 [[AI_COLLABORATION_STANDARD]] «Execution and verification»이다. 이 허브에 옮겨 적지 않는다.

#4AI협업 #Activepieces #허브
