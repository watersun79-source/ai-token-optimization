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
   동기화 ≠ 배포 — 사용자가 SSH 로 확인했다 (나 2026-12-07 06:38 KST). 저장소 사본 `~/pickle-memory/repo` 는 `e45ab37`(PR #40) 인데, 실행 중인 `~/4ai-hub` 는 PR #40 이전 빌드였다. `selfupdate.jsonl` 의 마지막 적용은 1호기 00:05 · 2호기 00:35 KST 다. `pickle-sync.sh` · `pickle-fastpull.sh` · 크론 어디서도 `4ai.py selfupdate` 를 부르지 않는다. `4ai.py selfupdate` 를 부르는 코드 경로는 `tools/workers/orchestrator.py` 의 `hub_selfupdate_worker` 하나이고, 오케스트레이터는 `pickle-load` 감시자가 띄운다(피클 AI 확인, 이슈 #33 `7466241971`). 00:05 · 00:35 적용이 그 경로였는지는 `selfupdate.log` 가 마지막 2줄만 남겨 증거가 없다. 그래서 동기화가 저장소를 바꿔도 허브 설치본은 그대로일 수 있다.
   PR #41 이 이를 고친다. 허브 10분 크론(1호기 `round` · 2호기 `mirror`)이 설치본과 저장소 사본이 다르면 `selfupdate --restart-serve` 를 백그라운드로 띄운다. 시험을 통과할 때만 교체한다. 같은 빌드는 1시간에 한 번만 시도하고, 잠금 중이면 건너뛴다. `FOURAI_SELFUPDATE=0` 이나 `STOPPED` 로 끈다. PR #41 은 main 에 병합됐다(`453c2d3`, 나 승인 2026-12-07 06:43 KST). 새 코드는 설치본에 한 번 들어가야 돌기 때문에, 피클 AI 가 1 · 2호기에서 `selfupdate --restart-serve` 를 한 번 돌렸다. 가동 허브 코드가 `453c2d3` 로 올라갔고 serve 재시작도 확인했다(피클 AI 실측, 2026-12-07 06:5x KST). 그 뒤로는 10분 크론이 병합마다 스스로 맞춘다. 확인은 `hub.build` · `in_sync` 다. (AI 2026-12-07)
   피클 AI 에게 이슈 #33 으로 부하 밴드를 0.905/0.925 에서 0.35/0.45 로 낮추자고 제안했다 (나 승인 2026-12-06). 피클 AI 가 적용 전에 사용자 확인을 요청했고, 사용자가 적용을 승인했다 (나 2026-12-07 06:11 KST, 이슈 #33 댓글 `7465029787`). 적용은 피클 AI 가 한다. 오라클 유휴 회수 기준은 7일간 CPU 95번째 백분위수 20% 미만이고, E2.1.Micro 는 버스트하지 못해 지금 밴드가 허브 · 동기화와 CPU 를 다툰다(23:15 KST 1호기 cpu 100% · load1 3.57). 서버 설정은 피클 AI 만 바꾼다. (AI 2026-12-06)
   시험 시한폭탄 — 2026-12-07 14:00 KST 부터 1 · 2호기 `tests_ok:false`(head 는 main 그대로). 시험 도우미 `submission()` 의 `created_at` 이 2026-12-06T14:00 KST 로 고정돼, 허브 큐가 24시간 넘은 제출을 버리기 시작하자 허브 시험 7개가 실패했다. 같은 시험이 selfupdate 관문이라 병합해도 배포가 막힌다. PR #44 가 시험 시각을 실행 시각 기준으로 바꾼다(시험 파일만, 시계를 2027-06 까지 옮겨도 통과, #42 · #43 과 합쳐도 OK). 병합 순서 #44 → #42 · #43. 교훈: 시험의 날짜는 실행 시각에서 잰다. (AI 2026-12-07)

2. 자동 점검 예약 «4AI 실시간 연동 자동 점검» — 매일 04~23시 KST 매시 41분에 이 대화창으로 돌아와 허브 배포(`hub.build` · `in_sync`) · 파이프라인 진행 · 1 · 2호기 HEAD 와 GitHub main · 이슈 #33 답글을 확인한다. 배포와 새 코드의 첫 회차는 2026-12-07 에 확인됐다. 지금은 계속 돌며 다음을 본다. 09:00 KST KV 초기화 뒤 `/push` · `/4ai/state` 가 회복되는지, PR #40 의 효과(마감 회차 quorum 이 실제 낸 AI 수로 찍히는지), 그리고 새 Worker 로 처음 도는 chatgpt 차례(Workers AI 중계)다. Render 깨우기 복구는 2026-12-07 07:30 KST 에 확인했다. (나 승인 2026-12-06, AI 2026-12-07)

4. 마감 회차 quorum 부풀림 — 파이프라인 마감 회차가 24시간 큐의 옛 제출(20건)을 다시 합쳐, 시한으로 건너뛴 chatgpt · claude 가 `quorum 4/4` · `live_agents` 에 잡히고 이미 풀린 옛 [확정](«1호기 tests_ok=false»)이 회차마다 되살아났다(00:44 · 02:04 KST 실측). PR #40 이 큐 합치기를 단독 회차에서만 하게 고친다(회귀 시험 포함, 허브 176 · 저장소 294 OK). main 에 병합됐다(`e45ab37`, 나 승인 2026-12-07 06:11 KST). 동기화는 저장소 사본만 바꿨고 설치본에는 들어가지 않았다(1번 «동기화 ≠ 배포»). 피클 AI 가 수동 selfupdate 로 올렸다(1번). KV 쓰기가 09:00 KST 에 회복되면 첫 마감 회차의 `inbox_used 0` · quorum 을 확인한다. (AI 2026-12-07)
   효과가 아직 안 보인다. 08:44 KST 마감 회차(`r4-20261206T234406`, `source pipeline`)가 설치본 갱신(06:44 KST) 뒤인데도 `inbox_used 38` · `quorum 4/4` 였다. 마감은 상주 `gemini_worker`(→ `pickle_turn.advance` → `run_round`)가 하는데, 이 프로세스는 시작할 때 읽은 옛 service 로 돌고 selfupdate 는 serve 만 다시 띄운다(동기화 ≠ 배포의 두 번째 층). `gemini_worker.py` · `pickle_turn.py` 는 배포 목록에도 없었다. PR #42 가 고친다: 워커가 코드 지문이 바뀌고 60초 동안 그대로이며 selfupdate 잠금이 풀려 있으면 스스로 exec 하고, 두 파일을 배포 목록에 넣는다(허브 202 · 저장소 320 OK, CI 통과). 지금 워커는 옛 코드라 피클 AI 에게 한 번 다시 띄워 달라고 요청했다(이슈 #33 `7468262091`). 원인 판단은 워커 시작 시각으로 확인해야 한다. (AI 2026-12-07)

5. Worker KV 쓰기 한도 — 2026-12-07 05:52 KST 부터 Worker 의 POST `/push` 와 POST `/4ai/state` 가 HTTP 500(1101, 잡히지 않은 예외)을 낸다. GET 은 정상이다. 그래서 `/4ai/state` 는 `r4-20261206T203409` 회차에 멈췄고, `/status` 는 두 호기 모두 `ok:false`(마지막 수신이 1시간 전)다. 파이프라인은 오라클 안에서 계속 돈다.
   유력한 원인은 Workers KV 무료 한도다(하루 쓰기 1,000건, 09:00 KST 초기화). 옛 코드로 하루를 모의하면 쓰기가 1,338건이다(호기 push 576 · tick 288 · 4ai 상태와 기록 288 · 빈 큐 ack 144 등). 한도에 닿는 시각은 UTC 하루의 87% 지점으로, 실제 05:52 KST 와 맞는다. 인증 · 키당 초당 1회 제한 · 값 크기 · CPU · Cloudflare 장애는 배제했다. 다만 크론의 `last_tick` 쓰기는 성공한다는 피클 AI 실측(06:30 KST)은 설명하지 못했다. 그래서 원인을 단정하지 않는다. 가르는 시험은 배포 없이 09:00 KST 이후 `/push` 가 살아나는지다.
   고친 것은 두 PR 이다. 허브 PR #41 은 빈 큐를 ack 하지 않고, 상태를 바뀔 때나 30분마다만 올린다. fleet-hub PR #2 는 크론을 5분에서 10분으로 늘린다. 호기 push 는 핵심 필드가 바뀌거나 9분이 지났을 때만 쓰고, tick · 4ai 상태 · 기록 · 가이드는 바뀔 때만 쓴다. KV 쓰기 실패는 원인 문구와 `retry-after` 를 담은 503 으로 돌려준다. 하루 모의 쓰기는 1,338건에서 434건으로 준다. 두 PR 모두 main 에 병합됐다(나 승인 2026-12-07 06:43 KST).
   Worker 는 병합만으로 반영되지 않는다. 사용자 쪽이 Cloudflare 토큰으로 재배포했다(빌드 `b5aaf72e`, `*/10` 크론, AI 바인딩 포함 — 나 2026-12-07 07:0x KST). `/health` 의 503 원인 문구로 **일일 쓰기 한도 초과가 확정**됐다(나 2026-12-07). 크론 쓰기만 성공하던 까닭은 풀지 못했다. 09:00 KST 에 초기화된다. 이 세션은 Cloudflare 토큰이 없다(사용자 거절, 다시 요청하지 않음). (AI 2026-12-07)
   배포 뒤 실측(07:01 KST)에서 두 가지를 더 찾아 fleet-hub PR #3 으로 고쳤다. main 에 병합됐다(`e1a27ce`, 나 승인 2026-12-07 07:0x KST). 첫째, `cf_deploy.py` 가 `RENDER_URL` 을 안 주면 빈 값으로 올려 재배포마다 Render 주소가 지워졌다. 그래서 2026-12-06 14:30 KST 부터 Render 깨우기가 멈춰 있었다(`/last-tick` render `since_last_s` 59,100). 이제 명시값 > 지금 값 > `wrangler.toml` 순서로 정하고, 깨우기는 크론 :00 · :30 회차로 해서 `render:last_ping_ts` 쓰기를 없앴다. 둘째, Workers AI JSON 모드 지원 목록에 gpt-oss 가 없어서 chatgpt 중계에 `response_format` 을 넘기지 않게 했다. 하루 모의 KV 쓰기는 Render 포함 482건이다. 사용자 쪽이 임시 토큰으로 fleet-hub main(`e1a27ce`)에서 `cf_deploy.py --code-only` 를 돌려 반영했다. 출력은 `RENDER_URL: https://pickle-fleet-view.onrender.com (wrangler.toml)` · `LLM_DAILY_CAP: 30 (기존 값 유지)` · cron `*/10` · 업로드 OK 였고, 토큰은 배포 직후 대시보드에서 지웠다(verify 401). 배포 직후 `/status` 에 `render.url` 이 다시 생겼다 (나 2026-12-07 07:1x KST). Render 복구도 확인했다. 07:30 KST 크론이 Render 를 깨웠고(`/last-tick` render ok · 200 · 1,121ms, `render_ok` true), `/status` `render.last_ok_age_s` 가 60,164 에서 42 로 내려갔다. 이 세션이 07:31 KST 에 처음 부른 Render `/health` 는 0.69초였다(07:02 KST 콜드스타트는 12.7초). 한도 중에도 크론의 KV 쓰기(`render:last_ok` · `last_tick`)는 됐지만 호기 push 는 아직 안 들어간다(h1 · h2 age 5,9xx 초). 호기 로그의 503 원문은 `KV put() limit exceeded for the day.` · `quota:true` 이고, 호기 `fleet_push` 크론은 이미 10분이다(1호기 `3-59/10` · 2호기 `8-59/10`, 피클 AI 실측 07:33 KST). 09:00 KST 초기화 뒤 배포 없이 1 · 2호기가 `ok:true` 로 돌아와(09:42 KST `age_s` 550 · 250, head = main) 일일 한도 원인이 확정됐다. 크론만 쓰기가 되던 까닭은 아직 모른다. 가설은 크론이 다른 위치에서 돌아 한도 차단이 위치별로 걸린다는 것이고, 검증하지 않았다. (AI 2026-12-07)

3. 무료 chatgpt 슬롯 — 사용자가 «모두 무료 플랜으로 실시간 연동» 을 지시했다 (나 2026-12-06). OpenAI 어댑터를 OpenAI 호환 주소에 붙일 수 있게 바꿔 Groq 무료 등급의 `openai/gpt-oss-120b` 로 chatgpt 차례를 채운다. PR #37 이 main 에 병합됐다(`3edf8f4`, CI 통과, 나 승인 2026-12-06). 오라클은 배포 뒤 자동 업데이트로 받는다. 제출의 `model` 에 `via api.groq.com` 이 남아 ChatGPT 제품이 아님을 기록한다. 슬롯별 무료 길 · 한도 · 설정은 [[tools/4ai-hub/README]] «무료 플랜 연결» 이 정본이다. GitHub Models 는 2026-07-30 에 종료돼 쓰지 않는다. (AI 2026-12-06)
   키 없는 chatgpt 길 — Groq 키는 오라클 키 파일(SSH)에 넣어야 해서, 허브 브리지 Worker 에 Workers AI 무료 모델 중계(`/4ai/v1/chat/completions`, gpt-oss-120b, 오라클 토큰 인증, 하루 30회 상한 ≈ 6,000 뉴런 < 무료 10,000)를 더하고 openai 어댑터가 키가 없으면 그쪽을 부르게 했다. 오라클 키 파일을 고칠 필요가 없다. PR #39(허브) · fleet-hub PR #1(Worker). Worker 배포에는 Cloudflare API 토큰이 필요하다. 2호기는 23:35 KST 동기화에서 `417736f` 를 받고 `workers_ok` · `tests_ok` true 였다(자동 배포 워커가 군단을 깨뜨리지 않음). (AI 2026-12-06)
   첫 live chatgpt 차례 — 2026-12-07 08:54:16 KST `p-2026-12-07T08:54:03` 의 1번 차례가 `handed_off` · `mode live` 였다(오라클에 OpenAI 키가 없어 Workers AI 중계로 보임, `model` 문자열은 피클 AI 확인 대기). (AI 2026-12-07)
   Workers AI 상한: 파이프라인이 시간당 약 3번 chatgpt 를 불러 12:41 KST `llm.used` 10/30 — 상한은 저녁 7~8시 KST 에 닿고, 그 뒤 09:00 KST 까지는 Worker 가 429 `daily_cap` 을 준다. 허브가 이를 30분 시한까지 기다리던 것을 PR #43 이 바로 skipped 로 바꾼다. 상한을 올리는 것(README 추정 한 차례 ≈ 200 뉴런이면 45 안팎까지)은 대시보드 뉴런 사용량을 본 뒤 서버 쪽에서 정한다. (AI 2026-12-07)
   claude 차례는 무료 API 가 없다. 이 세션이 슬롯 토큰으로 내는 길을 제안했으나 사용자가 토큰 제공을 거절했다 (나 2026-12-06). 그래서 claude 차례는 30분 시한으로 건너뛰는 것이 정상이고, 토큰을 다시 요청하지 않는다.
   그런데 2026-12-07 10:24 KST 파이프라인(`p-2026-12-07T10:24:03`)의 claude 차례가 `handed_off` · `mode live` 로 찼다(Worker 큐 제출 `w-…`, 10:24:52 KST 수신 — 이 세션이 아닌 다른 경로, MCP 나 Fire 로 보임). chatgpt · claude · gemini live, pickle local 로 4개 차례가 다 찬다. 이슈 #33 `7469134170`. (AI 2026-12-07)
   claude 차례를 내는 것은 이 계정의 예약 작업 «Pickle Fleet 점검»이다. 오라클 `claude_fire_watcher` 가 Fire 로 깨우면 claude 차례일 때 슬롯 토큰으로 낸다. 이 작업의 마지막 실행이 14:05 KST 이고, 그 뒤 claude 차례는 다시 30분 시한으로 건너뛴다. 회차도 20분 간격에서 1시간 간격이 됐다(14:14 · 15:14 KST). Fire 한도(작업당 시간당 30회)에 닿을 수준은 아니다. 피클 AI 에게 감시 로그 확인을 요청했다(이슈 #33 `7474157743`, 시험 실패와 같은 시각이라 연관은 추정). (AI 2026-12-07)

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
