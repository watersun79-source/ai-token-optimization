---
type: 개념
area: 피클AI
status: 진행 중
updated: 2026-12-06
---
# 피클AI

허브: [[피클AI-허브]]

## 역할과 목적
- 역할: 피클 AI 앱(PickleAI)과 AI 협업팀의 연동 — 앱 명령(👍 / 👎 · /신고 · /진단), 팀 연동 설정, 연동 패키지 — 을 맡는다. (AI 정리 2026-12-06)
- 목적: 피클 AI 대화에서 나온 피드백과 문제 신고가 4AI 협업 팀의 교훈 기억으로 바로 들어가게 한다. (AI 제안 2026-12-06 — 확인 필요)

## 맡는 일
- PickleAI 포크 저장소의 작업 브랜치와 PR
- 팀 연동 코드(`team_ai.py`)와 그 시험
- 연동 패키지 배포
- 허브 쪽 피클 슬롯(`tools/4ai-hub/adapters/pickle_adapter.py` · `pickle_turn.py`)은 [[4AI허브]] 담당이다. 바꿔야 하면 그 담당에게 넘긴다.

## 일하는 원칙
- 피클 기억 외부 사본 [[PICKLE_MEMORY]]는 [[공용기억]] 담당이 고친다.

#피클AI #PickleAI #담당
