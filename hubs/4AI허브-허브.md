---
type: 자료
area: 4AI허브
status: 진행 중
updated: 2026-12-06
---
# 4AI허브 허브

담당 노트: [[4AI허브]]

## 맡는 범위
`tools/4ai-hub` 코드와 시험, 오라클 Always Free 1 · 2호기, Cloudflare Worker `/4ai/*` 브리지.

## 지금 진행 중인 일 (중요한 순서)
호기 상태의 세부는 이 허브에 옮겨 적지 않는다. [[STATE]] «[확정]»의 오라클 항목이 정본이다.
1. 오라클 배포 대기 — PR #35(차례 시한 · 중계 어댑터 · 자동 업데이트 · 시험 격리)와 PR #36(차례마다 저장 · 배포 확인 `hub` 절 · 중계 끄기)이 main 에 병합됐다(`c6f402a`, CI 통과). 오라클 1회 배포(`install_oracle.py all`)와 1호기 중계 키 설정을 이슈 #33 으로 피클 AI 에게 인계했다(2026-12-06 22:32 KST). 피클 AI 일일 사용량이 04:00 KST 에 초기화되므로 배포는 2026-12-07 04:00 뒤다 (나 2026-12-06). 배포 전까지 파이프라인은 chatgpt 0/4 에서 멈춰 있다. 원인과 고친 방법은 [[4AI-파이프라인-차례-멈춤]]. (AI 2026-12-06)

2. 자동 점검 예약 «4AI 실시간 연동 자동 점검» — 매일 04~23시 KST 매시 41분에 이 대화창으로 돌아와 허브 배포(`hub.build` · `in_sync`) · 파이프라인 진행 · 1 · 2호기 HEAD 와 GitHub main · 이슈 #33 답글을 확인한다. 배포와 새 코드의 첫 회차가 확인되면 스스로 꺼진다. (나 승인 2026-12-06)

3. 무료 chatgpt 슬롯 — 사용자가 «모두 무료 플랜으로 실시간 연동» 을 지시했다 (나 2026-12-06). OpenAI 어댑터를 OpenAI 호환 주소에 붙일 수 있게 바꿔 Groq 무료 등급의 `openai/gpt-oss-120b` 로 chatgpt 차례를 채운다. PR #37 이 main 에 병합됐다(`3edf8f4`, CI 통과, 나 승인 2026-12-06). 오라클은 배포 뒤 자동 업데이트로 받는다. 제출의 `model` 에 `via api.groq.com` 이 남아 ChatGPT 제품이 아님을 기록한다. 슬롯별 무료 길 · 한도 · 설정은 [[tools/4ai-hub/README]] «무료 플랜 연결» 이 정본이다. GitHub Models 는 2026-07-30 에 종료돼 쓰지 않는다. (AI 2026-12-06)
   claude 차례는 무료 API 가 없다. 이 세션이 슬롯 토큰으로 내는 길을 제안했으나 사용자가 토큰 제공을 거절했다 (나 2026-12-06). 그래서 claude 차례는 30분 시한으로 건너뛰는 것이 정상이고, 토큰을 다시 요청하지 않는다.

## 미룬 일
| 기한 | 할 일 | 미룬 사유 |
| --- | --- | --- |
| 1호기에 `a1-created.flag` 가 생길 때 | A1.Flex(2 OCPU · 12GB) 생성을 확인하고 다음 할 일 정하기 | 도쿄 AD-1 용량 부족으로 아직 생성되지 않음 — 1호기 `a1-retry.sh` 가 재시도 중 ([[STATE]] 2026-12-06) |
| 사용자가 Activepieces 중계 사용을 정할 때 (28일 무료 사용량 리셋 뒤) | 1호기 `~/.4ai-keys.env` 에 `FOURAI_RELAY_URL`(Activepieces 흐름 «4AI 허브 턴 중계» 웹훅 주소 + `/sync`) · `FOURAI_RELAY_SECRET`(그 트리거의 Header Value) 을 채운다 | 사람만 키 파일을 고칠 수 있다. 값은 공개 저장소에 적지 않는다. Activepieces 무료 사용량을 60% 썼고(리셋 28일, 넘으면 유료 — 나 2026-12-06) 중계는 슬롯마다 하루 최대 24번(둘이면 48번) 흐름을 돌려 사용량을 빨리 쓴다. 그래서 일시 중지 중이고, 다시 쓸 때는 `FOURAI_RELAY_MIN_INTERVAL_MIN` 을 늘려 호출 수를 줄인다. 그동안 chatgpt · claude 차례는 30분 시한으로 건너뛰고 gemini(무료 API) · 피클(로컬)만 이어 간다 ([[4AI협업운영-허브]] 미룬 일, AI 2026-12-06) |
| 사용자가 Groq 무료 키를 만들 때 (PR #37 병합 · 오라클 배포 뒤) | 1호기 `~/.4ai-keys.env` 에 `FOURAI_LIVE=1` · `OPENAI_API_KEY`(Groq 키) · `FOURAI_OPENAI_BASE_URL=https://api.groq.com/openai/v1` · `FOURAI_OPENAI_MODEL=openai/gpt-oss-120b` · `FOURAI_OPENAI_REASONING_EFFORT=low` 을 넣고, 다음 회차 chatgpt 차례가 `submitted` 인지 본다 | 키는 사용자만 만들 수 있고 값은 대화 · 공개 저장소에 적지 않는다. 이 세션에는 오라클 SSH 가 없다 (AI 2026-12-06) |
| 사용자가 외부 IPv4 비용을 승인할 때 | GCP e2-micro 3호기 재구축 | 외부 IPv4 가 무료 등급 밖이라 0원 원칙으로 삭제함 ([[STATE]] 2026-12-06) |

## 관련 노트
- [[tools/4ai-hub/README|4AI 허브 README]] — 구성 · 빠른 사용 · 4/4 즉시 완주 · 정직성 규칙 · 시험
- [[tools/4ai-hub/BRIDGE_SPEC|브리지 명세]] — Worker `/4ai/*` 계약
- [[STATE]] — 호기 상태 [확정]
- [[4AI-파이프라인-차례-멈춤]] — 차례가 멈출 때 원인 · 고친 방법 · 확인법

이웃 담당: [[공용기억-허브]] · [[4AI협업운영-허브]] · [[감사워커-허브]] · [[피클AI-허브]]

## 이 담당에서만 지키는 규칙
- 정직성 규칙(mock 제출은 합의 · 기억에 세지 않음, 기억 승격 조건, 개인정보 치환)의 정본은 [[tools/4ai-hub/README]] «정직성 규칙»이다. 이 허브에 옮겨 적지 않는다.
- 과금 API 가입 · 결제 없이 운영하고, 오라클 인바운드 포트는 열지 않는다. ([[tools/4ai-hub/README]] 첫머리)

#4AI허브 #오라클 #허브
