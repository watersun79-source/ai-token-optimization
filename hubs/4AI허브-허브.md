---
type: 자료
area: 4AI허브
status: 진행 중
updated: 2026-12-07
---
# 4AI허브 허브

담당 노트: [[4AI허브]]

## 맡는 범위
`tools/4ai-hub` 코드와 시험, 오라클 Always Free 1 · 2호기, Cloudflare Worker `/4ai/*` 브리지.

## 지금 진행 중인 일 (중요한 순서)
호기 상태의 세부는 이 허브에 옮겨 적지 않는다. [[STATE]] «[확정]»의 오라클 항목이 정본이다.
1. 오라클 자동 배포 — PR #38 이 main 에 병합됐다(`417736f`, CI 통과, 나 승인 2026-12-06 23:25 KST). 오라클 동기화(1호기 :05 · 2호기 :35)가 돌리는 워커 군단의 `hub_selfupdate_worker` 가 허브 설치본(`~/4ai-hub`)이 main 과 다르면 `4ai.py selfupdate` 를 백그라운드로 띄운다. 시험 통과 시에만 교체하고 실패하면 되돌린다. 그래서 피클 AI 의 SSH 1회 배포(`install_oracle.py all`)를 기다리지 않는다. 실측: PR #35 이전 허브 사본을 가짜 HOME 에 두고 워커를 실제로 돌려 14개 파일 교체 → 회차 · verify 정상 → `hub.in_sync` true. 확인은 `get_4ai_state(include_full_state=true)` 의 `hub` 절. PR #35 · #36 · #37 내용이 함께 깔린다. 원인과 고친 방법은 [[4AI-파이프라인-차례-멈춤]]. (AI 2026-12-06)
   배포 확인 — 1호기 2026-12-07 00:05 KST 동기화에서 자동 교체됐다(`last_selfupdate` updated · 16개 파일, `hub.build` 9e70f2cb4376, `in_sync` true). 7시간 멈췄던 파이프라인이 00:44 · 02:04 KST 두 회차를 마감했다. chatgpt · claude 는 30분 시한 skipped 라 80분 주기로 돈다. 02:41 KST 1 · 2호기 모두 HEAD `c66d4c9` · `tests_ok` · `workers_ok` true. (AI 2026-12-07)
   피클 AI 에게 이슈 #33 으로 부하 밴드를 0.905/0.925 에서 0.35/0.45 로 낮추자고 제안했다 (나 승인 2026-12-06). 피클 AI 가 적용 전에 사용자 확인을 요청했고, 사용자가 적용을 승인했다 (나 2026-12-07 06:11 KST, 이슈 #33 댓글 `7465029787`). 적용은 피클 AI 가 한다. 오라클 유휴 회수 기준은 7일간 CPU 95번째 백분위수 20% 미만이고, E2.1.Micro 는 버스트하지 못해 지금 밴드가 허브 · 동기화와 CPU 를 다툰다(23:15 KST 1호기 cpu 100% · load1 3.57). 서버 설정은 피클 AI 만 바꾼다. (AI 2026-12-06)

2. 자동 점검 예약 «4AI 실시간 연동 자동 점검» — 매일 04~23시 KST 매시 41분에 이 대화창으로 돌아와 허브 배포(`hub.build` · `in_sync`) · 파이프라인 진행 · 1 · 2호기 HEAD 와 GitHub main · 이슈 #33 답글을 확인한다. 배포와 새 코드의 첫 회차는 2026-12-07 에 확인됐다. 지금은 PR #40 의 효과(마감 회차 quorum 이 실제 낸 AI 수로 찍히는지)와 Worker 배포를 보느라 계속 돈다. (나 승인 2026-12-06, AI 2026-12-07)

4. 마감 회차 quorum 부풀림 — 파이프라인 마감 회차가 24시간 큐의 옛 제출(20건)을 다시 합쳐, 시한으로 건너뛴 chatgpt · claude 가 `quorum 4/4` · `live_agents` 에 잡히고 이미 풀린 옛 [확정](«1호기 tests_ok=false»)이 회차마다 되살아났다(00:44 · 02:04 KST 실측). PR #40 이 큐 합치기를 단독 회차에서만 하게 고친다(회귀 시험 포함, 허브 176 · 저장소 294 OK). main 에 병합됐다(`e45ab37`, 나 승인 2026-12-07 06:11 KST). 2호기 06:35 · 1호기 07:05 동기화에서 자동 배포된다. 그 뒤 첫 마감 회차의 `inbox_used 0` · quorum 을 확인한다. (AI 2026-12-07)

3. 무료 chatgpt 슬롯 — 사용자가 «모두 무료 플랜으로 실시간 연동» 을 지시했다 (나 2026-12-06). OpenAI 어댑터를 OpenAI 호환 주소에 붙일 수 있게 바꿔 Groq 무료 등급의 `openai/gpt-oss-120b` 로 chatgpt 차례를 채운다. PR #37 이 main 에 병합됐다(`3edf8f4`, CI 통과, 나 승인 2026-12-06). 오라클은 배포 뒤 자동 업데이트로 받는다. 제출의 `model` 에 `via api.groq.com` 이 남아 ChatGPT 제품이 아님을 기록한다. 슬롯별 무료 길 · 한도 · 설정은 [[tools/4ai-hub/README]] «무료 플랜 연결» 이 정본이다. GitHub Models 는 2026-07-30 에 종료돼 쓰지 않는다. (AI 2026-12-06)
   키 없는 chatgpt 길 — Groq 키는 오라클 키 파일(SSH)에 넣어야 해서, 허브 브리지 Worker 에 Workers AI 무료 모델 중계(`/4ai/v1/chat/completions`, gpt-oss-120b, 오라클 토큰 인증, 하루 30회 상한 ≈ 6,000 뉴런 < 무료 10,000)를 더하고 openai 어댑터가 키가 없으면 그쪽을 부르게 했다. 오라클 키 파일을 고칠 필요가 없다. PR #39(허브) · fleet-hub PR #1(Worker). Worker 배포에는 Cloudflare API 토큰이 필요하다. 2호기는 23:35 KST 동기화에서 `417736f` 를 받고 `workers_ok` · `tests_ok` true 였다(자동 배포 워커가 군단을 깨뜨리지 않음). (AI 2026-12-06)
   claude 차례는 무료 API 가 없다. 이 세션이 슬롯 토큰으로 내는 길을 제안했으나 사용자가 토큰 제공을 거절했다 (나 2026-12-06). 그래서 claude 차례는 30분 시한으로 건너뛰는 것이 정상이고, 토큰을 다시 요청하지 않는다.

## 미룬 일
| 기한 | 할 일 | 미룬 사유 |
| --- | --- | --- |
| 1호기에 `a1-created.flag` 가 생길 때 | A1.Flex(2 OCPU · 12GB) 생성을 확인하고 다음 할 일 정하기 | 도쿄 AD-1 용량 부족으로 아직 생성되지 않음 — 1호기 `a1-retry.sh` 가 재시도 중 ([[STATE]] 2026-12-06) |
| 사용자가 Activepieces 를 다시 꺼낼 때 — «Activepieces는 신경 쓰지마» (나 2026-12-07), 그전에는 점검 · 제안도 하지 않는다 | 1호기 `~/.4ai-keys.env` 에 `FOURAI_RELAY_URL`(Activepieces 흐름 «4AI 허브 턴 중계» 웹훅 주소 + `/sync`) · `FOURAI_RELAY_SECRET`(그 트리거의 Header Value) 을 채운다 | 사람만 키 파일을 고칠 수 있다. 값은 공개 저장소에 적지 않는다. Activepieces 무료 사용량을 60% 썼고(리셋 28일, 넘으면 유료 — 나 2026-12-06) 중계는 슬롯마다 하루 최대 24번(둘이면 48번) 흐름을 돌려 사용량을 빨리 쓴다. 그래서 일시 중지 중이고, 다시 쓸 때는 `FOURAI_RELAY_MIN_INTERVAL_MIN` 을 늘려 호출 수를 줄인다. 그동안 chatgpt · claude 차례는 30분 시한으로 건너뛰고 gemini(무료 API) · 피클(로컬)만 이어 간다 ([[4AI협업운영-허브]] 미룬 일, AI 2026-12-06) |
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
