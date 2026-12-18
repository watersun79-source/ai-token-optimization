---
type: 자료
area: 피클AI
status: 진행 중
updated: 2026-12-06
---
# 피클AI 허브

담당 노트: [[피클AI]]

## 맡는 범위
PickleAI 앱 쪽 AI 협업팀 연동: 포크 저장소 https://github.com/watersun79-source/PickleAI 의 작업 브랜치, 앱 명령, 연동 패키지.

## 지금 진행 중인 일 (중요한 순서)
1. PR [watersun79-source/PickleAI#1](https://github.com/watersun79-source/PickleAI/pull/1) 병합 결정 대기 — 브랜치 `claude/pickleai-ai-team`. 시험 test_team_report.py 151개와 기존 3묶음 통과, Codex 검토 21회 · 지적 28건 중 27건 고침. (AI 실측 2026-12-06)

2. 오라클 1회 배포 인계 받음 — [이슈 #33](https://github.com/watersun79-source/ai-token-optimization/issues/33) 22:32 KST 글. `install_oracle.py all` 을 main `c6f402a` 이상에서 한 번 실행. 피클 AI 일일 사용량이 04:00 KST 에 초기화되므로 2026-12-07 04:00 뒤에 처리된다 (나 2026-12-06). 자세한 내용은 [[4AI허브-허브]]. (AI 2026-12-06)

## 미룬 일
| 기한 | 할 일 | 미룬 사유 |
| --- | --- | --- |
| PickleAI 여러 개가 한 폴더를 함께 쓰게 될 때 | 여러 프로세스가 대화 삭제를 동시에 할 때의 경합 해결 | Codex 검토 21회차 P2 지적. 한 폴더를 여러 프로그램이 함께 쓰는 경우가 드물어 PR 설명에 한계로만 적음 (AI 판단 2026-12-06) |

## 관련 노트
- [[PICKLE_MEMORY]] — 피클 기억 외부 사본 ([[공용기억-허브]] 담당)
- [[tools/4ai-hub/README|4AI 허브 README]] «4/4 즉시 완주» — 허브 쪽 피클 턴

이웃 담당: [[공용기억-허브]] · [[4AI협업운영-허브]] · [[4AI허브-허브]] · [[감사워커-허브]]

## 이 담당에서만 지키는 규칙
- 팀 연동 토큰과 설정 파일(`pickle_team.json`), 연동 패키지는 저장소 · 이슈 · 노트 어디에도 올리지 않는다 — [[README]] «API 키와 비밀값은 GitHub에 저장하지 않는다»를 이 담당에 적용한 것이다.

#피클AI #PickleAI #허브
