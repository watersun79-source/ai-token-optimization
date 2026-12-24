# 4-AI 통합 협업 허브 (`tools/AI-hub`)

네 AI(ChatGPT · Gemini · Claude · 피클)가 **같은 기준본을 읽고, 같은 형식으로 의견을 내고,
오라클이 교차 합의·충돌·강화학습 보상을 계산해 돌려주는** 무과금 허브다.

- 과금 API 가입·결제 없음. 키가 없으면 파이프라인은 mock 으로만 돌고 **합의·보상·기억에 세지 않는다.**
- 오라클 Always Free 1·2호기(`~/AI-hub`) + Cloudflare Worker `/4ai/*` 브리지.
- 오라클 인바운드 포트는 열지 않는다(로컬 127.0.0.1:8788 + Worker 폴링).

## 구성

| 파일 | 역할 |
|---|---|
| `ai_hub_cli.py` | CLI — `read`·`status`·`round`·`submit`·`serve`·`guide`·`pull`·`push`·`verify` |
| `gemini_worker.py` | gemini 차례를 무료 API 로 수 초 만에 제출하는 상시 폴링 워커(10초). 코드가 바뀌면 스스로 다시 뜬다 |
| `claude_fire_watcher.py` | 1호기 상시 워커 — claude 차례가 열렸거나 호기 장애가 새로 감지될 때만 Claude 예약 작업을 Fire 로 깨운다(최소 간격 · 일일 상한 24 · 쿨다운 · 킬 스위치). 비밀값은 `~/.claude_fire_env`(600)에만. 배포: `CLAUDE_FIRE_WATCHER_DEPLOY.md` |
| `pickle_turn.py` | gemini(3/4) 직후 pickle(4/4) 턴을 그 자리에서 채워 즉시 완주 |
| `ai_hub/schema.py` | 제출 스키마·정규화·개인정보 치환 |
| `ai_hub/consensus.py` | 묶음(cluster)·교차 합의·충돌 감지 |
| `ai_hub/reward.py` | `rl_4ai_reward` 9항목 (최대 9.0) |
| `ai_hub/store.py` | 원자적 상태·inbox·기억 승격·에이전트 신뢰도 |
| `ai_hub/service.py` | 한 회차 실행 |
| `ai_hub/server.py` | 로컬 HTTP 진입점 |
| `ai_hub/bridge.py` | Worker `/4ai/*` 클라이언트 |
| `ai_hub/guide.py` | `4ai-join-guide.md` 생성 · 1호기 회차가 `/4ai/guide` 에 자동으로 올린다(내용이 바뀌었을 때만 · 한 시간에 한 번까지, 지문은 `bridge-state.json` 의 `guide_fp`) — guide.py 를 머지하면 자가 갱신 뒤 다음 회차에 반영 |
| `adapters/*` | 4개 슬롯 어댑터 (live 키 / mock / local) |
| `deploy/install_oracle.py` | 1·2호기 배포·크론·검증 |
| `tests/` | 80개 단위 시험 |

## 빠른 사용

```bash
python3 ai_hub_cli.py init                       # ~/AI-hub 준비, 기준본 저장소 연결
python3 ai_hub_cli.py round                      # 한 회차(키 없으면 mock 은 simulation 에만)
python3 ai_hub_cli.py read                       # 지금 합의 상태 요약
python3 ai_hub_cli.py submit --agent gemini --file sub.json
python3 ai_hub_cli.py serve --port 8788          # 127.0.0.1 전용 HTTP
python3 ai_hub_cli.py guide --write 4ai-join-guide.md
python3 ai_hub_cli.py round --bridge --quiet     # 크론: Worker 수거 → 합의 → 게시
python3 pickle_turn.py --inspect          # 지금 4번(피클) 턴이 열렸는지 읽기만
python3 pickle_turn.py                    # 열려 있으면 즉시 채워 4/4 완주(+회차 계산)
```

## 실시간 이어가기 — 차례 시한 · 중계 · 자동 업데이트

2026-12-06 17:34 KST 이후 ChatGPT 차례(1/4)에서 4시간 넘게 0/4 로 멈춘 실측에서 나온 세 가지.

| 무엇 | 어떻게 | 설정(`~/.4ai-keys.env`) |
|---|---|---|
| 차례 시한 | 지금 차례가 시한 안에 안 내면 그 차례만 `skipped`(mode `timeout`)로 닫고 다음 AI 로 넘긴다. 피클(최종 합의) 차례는 건너뛰지 않는다. 건너뛴 차례는 합의·보상·승격에 세지 않는다. 뒤 AI 가 직접 제출하면 시한 넘긴 앞 차례를 그 자리에서 닫는다. 브리지 Worker 의 Workers AI 하루 상한(429 → error `daily_cap`)은 09:00 KST 에야 풀리므로 시한을 기다리지 않고 바로 건너뛴다(reason `daily_cap;skip_now`). | `FOURAI_TURN_TIMEOUT_MIN=30` (0 이면 끔) |
| 중계 슬롯 | 그 AI 의 직접 API 키가 없으면 같은 프롬프트를 중계 흐름(Activepieces 웹훅 `/sync`)에 보내 실제 모델 답(mode `live`)으로 차례를 채운다. 공유 비밀은 `X-4AI-Relay-Key` 헤더로만 보낸다. 성공 뒤 최소 간격·실패 뒤 재시도 간격으로 비용을 묶는다. | `FOURAI_RELAY_URL` · `FOURAI_RELAY_SECRET` (둘 다 비밀값 — 저장소에 적지 않는다), `FOURAI_RELAY_AGENTS=chatgpt,claude`, `FOURAI_RELAY_MIN_INTERVAL_MIN=60`, `FOURAI_RELAY_RETRY_MIN=10` |
| claude 칸 대체(Copilot CLI) | `adapters/copilot_adapter.py`. Pro 가 끝나도(2027-01-05) claude 차례를 무료로 채운다: claude 칸 = Anthropic API 키 → Copilot CLI(`copilot -p … -s --no-ask-user`, `--deny-tool` 로 shell · write · url 거부, 빈 임시 폴더, 최소 환경) → 중계. 셋 다 꺼져 있으면(상한 · 쉼 포함) 예전처럼 예약 작업 Fire 경로로 돈다. 하루(KST) 1번 · 달(UTC) 45번, 부르기 전에 센다(실패도 요청을 썼을 수 있다). 하루 상한이 2 이상이면 하루에 고르게. 실패하면 6시간, 한도 · 크레딧 오류는 그날 끝까지, 인증 오류는 24시간 쉰다. 남은 메모리 300MB 미만이면 부르지 않는다. 설치 검증 회차(`FOURAI_RELAY_OFF=1`)에서는 부르지 않는다. Copilot Free 는 모델 자동 선택만 돼 Claude 가 아닐 수 있다 — 제출 `model` 에 `copilot:auto`. 상태 `hub.copilot` = `{day_used, daily, month_used, monthly, model, last?, last_at?, blocked?}`. 설치 확인(요청 1회): `ai_hub_cli.py copilot --check`. 켜는 법: USER_STEPS ⑥ 라. | `FOURAI_COPILOT=1`, `COPILOT_GITHUB_TOKEN`(비밀값 — fine-grained PAT, Copilot Requests) 또는 `FOURAI_COPILOT_AUTH=login`, `FOURAI_COPILOT_BIN`, `FOURAI_COPILOT_MODEL`, `FOURAI_COPILOT_DAILY=1`, `FOURAI_COPILOT_MONTHLY=45`, `FOURAI_COPILOT_TIMEOUT=120` |
| claude 예약 작업 꺼짐 · 잠듦 | `ai_hub/routine.py`. 허브 안에 Claude 경로(키 · Copilot · 중계)가 없을 때만 본다. 꺼짐: `FOURAI_CLAUDE_ROUTINE=0` 또는 `FOURAI_CLAUDE_ROUTINE_END=YYYY-MM-DD`(그날 00:00 KST 부터) → claude 차례를 열지 않고 `routine_off;skip_now`. 잠듦: 끝난 파이프라인의 claude 차례가 Fire · 제출 없이(no_fire · overdue) 3번 넘게 연달아 넘어갔고 가장 오래된 것이 6시간 넘음(48시간 창, 고르게 쓰기 · 쉼 · 여기서 넘긴 차례는 빼고 센다) → `routine_dormant;skip_now`, 6시간에 한 번은 예전처럼 열어 시험한다(한 번 내면 저절로 풀림). Pro 만료(2027-01-05) 뒤 · 감시 침묵(2026-12-08 6시간 반) 때 파이프라인마다 9~30분 서지 않게. 공개 상태 `hub.claude_routine` = `{state: off|dormant}`(평소엔 없다), 의사 `claude_routine_dormant`(경고 — 일부러 끈 경우는 없음). pipelines.jsonl 만 읽는다(토큰 0), 판단을 못 하면 예전처럼 연다. | `FOURAI_CLAUDE_ROUTINE=0`, `FOURAI_CLAUDE_ROUTINE_END=2027-01-05` |
| 사용량 한 장(모든 AI · 서버) | `ai_hub/usage.py`. 회차마다 `usage.json` 을 쓰고 공개 상태 맨 위 `usage` 로 올린다(상태 지문에서는 빠진다 — 숫자만 바뀐 게시는 하지 않고 다른 변화 · 30분 심장박동 때 함께 간다). AI: 장부(`tools/resilience/quotas.json`)의 모든 한도 — 쓴 양 / 한도 / % / 상태 / 초기화(KST), 세지 않는 것은 `tracked:false`(0 으로 지어내지 않는다)와 까닭 `why`(예: 분석 토큰 없음 · Copilot 안 켬 · 캐글 API 가 남은 시간을 안 줌). Copilot 달 사용 수는 copilot-state.json 에서 장부로 옮긴다. 서버: 메모리 · 스왑 · 디스크 · load · CPU steal(/proc/stat 차이) · 가동 일수 · relay_worker · gemini_worker · Chromium · copilot · 허브 회차 RSS. Cloudflare(선택): 읽기 전용 분석 토큰이 있으면 1시간에 한 번 GraphQL 로 오늘(UTC) Workers 요청 · KV 읽기 · 쓰기를 물어 장부 `cf_requests` · `cf_kv_reads` · `cf_kv_writes` 에 싣는다(실패하면 같은 날 숫자 + 오류 낱말). `hot` = 70% 넘은 한도 · 85% 넘은 메모리 · 디스크 · 스왑. 공유: Worker `GET /usage`(`?who=`) · MCP `get_usage` · brief `usage_hot` · `/4ai/dash` 사용량 카드. 피클 앱처럼 밖에서 못 세는 것은 그 AI 가 MCP `report_usage {pct}` 로 직접 알린다(Worker `usage:self`, 피클은 04:00 KST 초기화 뒤 값만). Claude 구독 5시간 · 주 한도는 Claude Code 상태줄(`statusline/claude_usage_statusline.py`, USER_STEPS ⑨)이 `POST /usage/report` 로 보낸다(Orca 방식 — 사용량 끝점 호출 0). 터미널: `python3 ai_hub_cli.py usage [--json] [--cf-check]`. 켜는 법은 USER_STEPS ⑧. | `FOURAI_USAGE=0`, `CF_ANALYTICS_TOKEN`, `CF_ACCOUNT_ID` |
| 자동 업데이트 | `ai_hub_cli.py selfupdate` — 저장소 사본(main) 의 허브 파일 중 바뀐 것만 임시 트리에서 단위 시험(빈 키 파일) → 통과 시 백업 후 원자적 교체 → import 확인 실패 시 되돌림. 기록 `selfupdate.jsonl`. 크론 `20,50 * * * *`. | 없음 (`config.json` 의 repo 사용) |
| SSH 없는 첫 배포 · 상시 갱신 | 오라클 동기화(1호기 :05 · 2호기 :35)가 돌리는 저장소 워커 군단의 `hub_selfupdate_worker` 가 설치본(`~/AI-hub`)과 저장소 사본의 허브 지문을 비교한다. 다르면 저장소 사본의 `ai_hub_cli.py selfupdate --target ~/AI-hub --restart-serve` 를 분리된 백그라운드(`nice 19` · `timeout 900`)로 띄운다. 교체 · 시험 · 되돌림은 위 자동 업데이트와 같다. 교체되면 상주 로컬 서버를 `ensure-serve.sh` 로 다시 띄운다. 설치본이 없는 곳(GitHub 러너 · 개발 PC)에서는 아무것도 하지 않는다. 끄기: `FOURAI_SELFUPDATE=0`, 또는 설치본에 `STOPPED` · `NO_SELFUPDATE` 파일. | 없음 |
| 10분 크론 자동 배포 | 2026-12-07 06:38 KST 실측: 저장소 사본은 PR #40(`e45ab37`)인데 설치본은 그 전 빌드였다 — 동기화 스크립트(`pickle-sync.sh` · `pickle-fastpull.sh`)는 selfupdate 를 부르지 않아 **동기화 ≠ 배포**. 그래서 10분 크론 `ai_hub_cli.py round`(1호기) · `ai_hub_cli.py mirror`(2호기)도 끝에 `selfupdate.auto_spawn` 을 부른다: 설치본 지문이 저장소 사본과 다르면 위와 같은 `selfupdate --restart-serve` 를 백그라운드로 띄운다. 이미 돌고 있으면 `busy`, 같은 원본 지문은 1시간에 한 번만(`cooldown` — 시험 실패가 10분마다 되풀이되지 않게). 결과는 크론 출력의 `selfupdate` 필드(`none` · `started` · `busy` · `cooldown` · `disabled` · `not_installed`). 끄기는 위와 같다. | 없음 |
| 상주 워커 코드 갱신 | 2026-12-07 08:44 KST 실측: PR #40 이 설치본에 들어간 뒤에도 마감 회차가 `inbox_used 38` · `quorum 4/4` 였다. 마감은 상주 `gemini_worker`(→ `pickle_turn.advance` → `run_round`)가 하는데, 이 프로세스는 시작할 때 읽은 옛 service 로 계속 돌고 selfupdate 는 serve 만 다시 띄우기 때문이다(동기화 ≠ 배포의 두 번째 층). 그래서 워커가 30초마다 코드 지문(`gemini_worker.py` · `pickle_turn.py` · `ai_hub/*.py` · `adapters/*.py` 내용)을 보고, 시작 때와 다르고 60초 동안 그대로이며 selfupdate 잠금이 풀려 있으면 같은 인자로 자기 자신을 exec 한다(되돌려진 코드면 하지 않는다). `gemini_worker.py` · `pickle_turn.py` 도 이제 selfupdate 배포 목록에 들어 있다(예전에는 빠져 오라클 사본이 갱신되지 않았다). 상태 파일 `gemini-worker-state.json` 의 `code` · `reload_to`, 로그의 `reload` 로 보인다. 끄기: `GEMINI_WORKER_RELOAD=0`. 이 기능이 없는 옛 워커는 한 번 손으로 다시 띄워야 한다. | 없음 |
| 고아 수거 · CPU 상위 | 2026-12-12 피클 #33: 01:21 고아 19개를 손으로 지우자 h1 steal 이 0% 로 떨어졌다가 09:02 75.9% 로 돌아왔다. 원인 — `browse.render_page` 가 `browser_render.py` 를 `subprocess.run(timeout=45)` 로 띄워 시한에 그 파이썬만 죽였고, Playwright 드라이버 · Chromium(자기 프로세스 묶음)은 init 아래에 고아로 남아 CPU 를 쥐었다 → steal 이 오르면 시한 초과가 잦아지는 되먹임. 이제 ① 렌더는 자기 세션에서 돌고 시한이 지나면 자손 전부(다른 묶음이어도, `/proc` ppid 사슬)를 끈다. ② 1·2호기 회차가 시작할 때 `ai_hub/reaper.py` 가 `/proc` 을 한 번 훑어 부모 잃은 Chromium · 드라이버 · 렌더 · Lightpanda(5분 넘음) · unittest(25분) · 멈춘 일회성 `ai_hub_cli.py round|hourly|selfupdate|…`(30분)를 자손째 끈다(TERM → 2초 → KILL). 나 · 내 조상 · 상주 워커(relay · gemini · serve) · 다른 사용자 프로세스는 건드리지 않는다. 끈 게 있으면 `heal` 에 `orphan_reap`(정보, 경고 아님). ③ 사용량 `server.procs_cpu` = 앞 회차부터 CPU 를 가장 많이 쓴 실행 파일 이름 5개(인자 없음) · `orphans` = 수거 후보 수 — SSH 없이 원인이 보인다. 끄기: `FOURAI_REAP=0`. | 없음 |
| 호기 상태 푸셔 갱신 · CPU 우리 몫 | 2026-12-10: 무료 호기는 하이퍼바이저가 CPU 의 70% 넘게를 가져가(steal) 예전 `cpu_pct`(steal 포함)가 늘 100% 근처였다 — 쉼이 0 이라 100 이 맞긴 하지만 우리 프로그램이 쓴 몫은 25% 안팎이다. 이제 `fleet_push.py` 가 `cpu_pct` = 우리 몫(user · nice · system · irq · softirq ÷ 전체, guest 는 user 안에 있어 전체에서 뺌), `steal_pct` = 하이퍼바이저 몫을 따로 보낸다(1초 표본 하나에서 둘 다). 정본은 이 폴더의 `fleet_push.py`(fleet-hub `deploy/fleet_push.py` 는 사본). 푸셔는 설치 스크립트가 SSH 로 한 번 놓은 뒤 갈아 끼울 길이 없었으므로, 10분 크론(round · mirror)의 selfupdate 앞에서 `ai_hub/pusher.py` 가 설치본의 `fleet_push.py` 와 `~/pickle-memory/tools/fleet_push.py` 를 견준다: 다르면 새 파일을 `--dry-run`(보내지 않음, JSON 의 id 확인)으로 돌려 보고 옛 파일을 `.bak-hub` 로 남긴 뒤 바꿔 끼운다. 놓인 푸셔가 없으면 새로 깔지 않고, 시험에 떨어진 내용은 다시 시도하지 않는다. 기록 `pusher.json`. 끄기: `FOURAI_FLEET_PUSH=0`. | 없음 |
| Worker KV 쓰기 절감 | Worker KV 무료 쓰기는 하루 1,000건(00:00 UTC 초기화)이다. 2026-12-07 05:52 KST 부터 하루 예산(≈1,300)을 넘어 `/push` · `POST /4ai/state` 가 500(1101)이었다. 허브 몫: `pull` 은 `/4ai/health`(읽기)로 큐 수를 먼저 보고 비었으면 ack 를 부르지 않는다(빈 ack 도 KV 1건). `publish` 는 `pipeline_at` 만 다른 상태를 다시 올리지 않는다(30분 심장박동). 실패하면 다음 크론이 다시 올리고, 파이프라인은 Worker 와 상관없이 제 시한대로 진행한다. 크론 출력의 `push_skipped` 로 보인다. | 없음 |

중계 흐름 계약: 요청 `{agent, role, question, canonical_sha, instruction}` → 응답 `{"claims":[…], "next_actions":[…]}` 또는 `{"error": "…"}`.

| 무엇 | 어떻게 | 설정 |
|---|---|---|
| 차례마다 저장 | 파이프라인은 차례 하나를 기록하거나 건너뛸 때마다 `pipeline.json` 을 바로 저장한다. 1호기 회차 크론 `timeout 300` 이 다음 차례의 느린 중계 호출 중에 회차를 끊어도 이미 받은 답은 남는다. | 없음 |
| 배포 확인 | 게시 상태(`state.json` → Worker `/4ai/state`)의 `hub` 절 = `build`(설치본 지문 12자리) · `source_build`(저장소 사본 지문) · `in_sync` · `last_selfupdate`(`at` · `action` · `ok` · `changed` 개수). SSH 없이 `get_4ai_state(include_full_state=true)` 로 배포와 자동 업데이트를 확인한다. 경로 · 시험 출력은 싣지 않는다. | 없음 |
| 무료 몫 고르게 쓰기 | 하루 상한이 있는 차례는 하루에 고르게 쓴다: 쓴 양 ≥ 상한 × (오늘 지난 비율) + 3 이면 그 차례를 열지 않고 바로 건너뛴다(`quota_paced;skip_now`). chatgpt = 브리지 Workers AI(30/일, UTC). Worker 는 모델을 부르기 전에 세므로 실패한 호출(JSON 없음 · 502 등)도 장부에 1 을 적고 그 차례를 바로 건너뛴다(`bridge_error:<종류>;skip_now`, 10분마다 다시 불러 몫을 태우지 않게). 2026-12-08 실측: 장부 0/30 · Worker 30/30. 성공한 답에 실린 Worker 의 오늘 수(`quota.used`)로 장부를 맞추므로(2호기 · 다른 호출자 몫 포함) 고르게 쓰기가 실제 몫을 본다. 실패 이유에는 Worker 의 오류 낱말(`http_502:empty_response` 등)과 답이 max_tokens 에서 잘렸는지(`no_json:cut`)가 남는다. claude = 오라클 `claude_fire_watcher` 가 Fire 로 깨우는 Claude 예약 작업 — 장부 `claude_routine_runs` 22/일(감시 상한 24 보다 약간 낮게, 00:00 KST 초기화). 감시가 남기는 `~/AI-hub/fire-stats.json` 의 오늘 `fired`(실제 Fire 수 = 구독 사용량)를 그대로 따른다; 파일이 없을 때만 예약 작업이 낸 차례마다 1(2026-12-08: 제출 수로 1→16 부풀어 claude 차례가 막혔다). 차례가 열리지 않으니 감시도 Fire 를 보내지 않는다 — Fire 한 번은 Claude 세션 하나라 구독 사용량을 쓴다. 2026-12-07 실측: 감시 상한 24 가 14시께 바닥나 그 뒤 claude 차례가 매번 30분 시한까지 섰다. claude 차례가 열렸는데 감시가 회차 한 번(9분) 동안 Fire 를 보내지 않으면(`fired` 그대로) 30분을 기다리지 않고 넘긴다(`no_fire;skip_now`) — 감시가 자기 규칙으로 쉬는 동안 회차가 50분 간격으로 늘던 것(2026-12-08 10:04~12:40 KST). Fire 가 나갔으면 제출을 30분 시한까지 기다린다. 허브 안에 Claude 키 · 중계가 있으면 claude 는 고르게 쓰기 대상이 아니다. | `FOURAI_CHATGPT_PACE=0` · `FOURAI_CLAUDE_PACE=0` 으로 끔 |
| 1호기 장애 대신 돌기 | `ai_hub/lease.py`. 회차는 한 번에 한 호기만 돈다 — Neon 지휘봉 `hub-master`(만료 60분 · 남은 30분 미만일 때만 갱신 → 연산 노드를 30분에 한 번만 깨운다). 1호기(round 크론)는 임대를 잡고 돌며, 2호기가 쥐고 있으면 그 회차를 쉰다(`{"standby": true, "lease": "other_holds"}`). 2호기(mirror 크론)는 Worker `/status` 에서 1호기가 20분 넘게 조용할 때만 Neon 을 부르고, 임대를 받으면 베끼는 대신 회차를 백그라운드로 돌린다(`round --standby`, `timeout 300`, 잠금으로 하나만, 로그 `standby.log`). 1호기 소식이 10분 안으로 들어오면 임대를 돌려준다. Neon 이 없거나 죽었으면 1호기가 20분 넘게 조용하고 Worker 상태도 50분 넘게 묵었을 때만 혼자(solo) 돌고, 1호기 소식이 오면 바로 멈춘다. 2호기가 게시하려면 2호기 키 파일에도 `FOURAI_ORACLE_TOKEN` 이 있어야 한다(없으면 `bridge_unconfigured`). 누가 쥐었는지는 공개 상태 `hub.lease`(`holder` · `mode` · `term`). 끄기: `FOURAI_LEASE=0`. | `NEON_DATABASE_URL` (비밀값 — 키 파일에만), `FOURAI_LEASE_TTL_S=3600` |
| 허브 의사 · 백업 대조 | `ai_hub/doctor.py`. 1호기 round · 2호기 mirror 크론이 각자 30분에 한 번 공개 끝점(`/status` · `/4ai/state`)과 그 호기의 저장소 사본만 보고 살핀다(토큰 0): 호기 침묵 · 게시 상태 묵음 · 차례 멈춤 · 배포 멈춤(설치본 ≠ 사본 2시간, selfupdate 거절/되돌림) · 시험 실패 · 디스크 85% · 한도 쉼 · 2호기 대신 돌기 · Worker 닿지 않음 · 브리지 Worker 의 오늘 LLM 수(`/4ai/health`)가 허브 장부보다 5 넘게 많음(장부 밖 호출). · Worker 의 KV 쓰기 오류(`/health` 의 `kv_last_error`, 1시간 안): 무료 쓰기 1,000/일 소진이면 위급 `kv_quota`(09:00 KST 까지 상태 게시 · 호기 기록이 멈춘다), 그 밖은 `kv_write_failing` · 최근 3시간 안에 claude 차례가 Fire 없이(`no_fire`) 3번 넘게 연달아 넘어감(`fire_watcher_silent` — 1호기 claude_fire_watcher 가 죽었거나 막힘) · 상주 gemini_worker 심장 박동 5분 넘게 없음(`gemini_worker_down`) · Gemini API 호출 실패(`gemini_failing`, 코드 http_404 등). 공개 상태 `hub.gemini_worker` = `{state: ok|failing|quota_cooldown|silent, error?, last_turn_at, stale_code?, restart?}`. · 상주 워커가 설치본과 다른 옛 코드로 돎(`gemini_worker_stale`). 지키미 `ai_hub/gemini_watch.py`: 1호기 round 크론이 10분마다 워커를 보고 죽었거나(잠금 없음) · 멈췄거나(박동 5분 없음) · 옛 코드면(설치 10분 뒤에도 지문이 다름 — Reloader 가 없던 옛 프로세스) 그 워커만 끝내고 분리 세션으로 다시 띄운다. 30분에 한 번까지, 키 파일이 없는 호기는 손대지 않음, 끄기 `FOURAI_GEMINI_WATCH=0`. 백업 대조: 이 호기 사본 HEAD ≠ GitHub main(`git ls-remote`)이 2시간 넘게, 이 호기 기억 지문(HOT · WARM · RESTORE) ≠ 게시된 `canonical_sha` 가 2시간 넘게, 사본에서 커밋 안 된 기억 수정. 결과는 `doctor.json` 과 공개 상태 `hub.doctor`(수준 · 코드 — 다른 AI 가 차례에 읽고 돕는다). 경고 · 위급 목록이 바뀔 때만 Slack 에 한 번, 위급이 이어지면 6시간마다 한 번(올리는 쪽은 회차를 돌리는 호기 하나 — 평소 1호기, 1호기가 조용하면 2호기). 손으로: `ai_hub_cli.py doctor`. 끄기: `FOURAI_DOCTOR=0`. | `SLACK_WEBHOOK_URL` (비밀값 — `https://hooks.slack.com/` 만) |
| 하루 요약 | `ai_hub/digest.py`. 01:30 KST 뒤 첫 의사 회차가 어제(KST) 하루를 집계한다(토큰 0): 끝난 파이프라인 수, AI 별 차례 결과(done · quota_paced · quota_exhausted · daily_cap · overdue · bridge_error · no_fire · other), chatgpt · claude 의 시간대별 제출 · 시한 초과, 회차 수 · 평균 보상, 그날 의사가 본 경고 · 위급 코드, (있으면) Fire 감시가 남긴 `fire-stats.json`. 결과는 `daily.json` 과 공개 상태 `hub.daily`(하루 한 번 바뀐다), Slack 에 몇 줄. 피클은 매시 조회 대신 02:00 일괄 작업 때 이것만 읽는다. 재료: 파이프라인이 끝날 때마다 `pipelines.jsonl` 에 차례 결과만 한 줄(질문 · 제출 · 주장 없음, 3000줄 상한). Fire 감시 약속: `~/AI-hub/fire-stats.json` = `{"day":"YYYY-MM-DD","fired":N,"blocked":M,"by_hour":[24개],"prev":{어제 같은 모양}}` (KST 날짜 — 00:00 에 새 날로 넘길 때 어제 것을 `prev` 에 남긴다). | — |
| 자가 치유 | `ai_hub/heal.py`. 되풀이 장애 무늬를 태깅하고 사람이 보기 전에 1차 복구, 이력은 `heal.jsonl` · 공개 상태 `hub.heal` = `{count_24h, recurring, flags, last[5]}`(Worker `/4ai/brief` 의 `auto_healed`). 무늬 → 복구: `kv_quota`(의사 · `/health kv_last_error.quota`) → 게시 줄이기 24시간(바뀌어도 20분에 한 번) · `worker_dead\|hung\|stale`(지키미) → 상주 워커 다시 띄우기 · `mirror_lag`(의사 `state_stale`, 1호기) → 그 자리에서 강제 게시 · `steal_throttle`(회차 동안 `/proc/stat` steal ≥ 60%) → 느림 모드 30분(자동 배포 시험을 미룸, 최대 2시간) · `bridge_timeout`(chatgpt 중계 시간 초과 · 502/504/524) → 중계 쉬기 10→20→40분 … 2시간(그동안 chatgpt 차례를 부르지 않고 `backoff;skip_now`). 같은 무늬 · 복구가 1시간 안이면 횟수만 올리고, 7일 안 2번이면 `recurring`, 24시간 3번이면 의사 경고 `heal_recurring`(1차 복구로 안 풀림 → 사람 확인). 손으로: `ai_hub_cli.py heal`. 끄기 `FOURAI_HEAL=0`(태깅 · 기록만). | — |
| 피클 인수인계 큐 | `ai_hub/handoff.py`. 피클 하루 한도가 바닥나도 1 · 2호기는 회차 · 의사 · 지키미 · 하루 요약 · 자동 배포를 계속 돌리고, 본 일을 `~/pickle-memory/inbox-for-pickle.json`(폴더가 없으면 허브 루트, `FOURAI_PICKLE_INBOX` 로 바꿈)에 쌓는다: 자가 치유 사건 · 의사 경고/위급이 새로 생기거나 사라짐 · 하루 요약 · selfupdate 결과(updated · rejected · rolled_back). 무손실 — 순번(seq), 받기(ack) 전에는 지우지 않음, 같은 일은 횟수만, 상한 1,000 넘으면 info 만 덜고 `dropped` 로 셈. 공개 상태 `hub.pickle_inbox`(→ `/4ai/brief` 의 `pickle_inbox`) = `{node, pending, by_level, ack_upto, items(가장 오래된 6 — 순번이 이어짐), urgent(그 밖의 경고 · 위급 3)}`. 피클은 `get_4ai_brief` 한 번으로 받고 MCP `ack_pickle_inbox {node, seq: ack_upto}` → 회차(1호기) · 의사(2호기)가 Worker `/4ai/health` 의 `pickle_ack` 를 읽어 그 순번까지 지운다 — 보지 못한 항목은 지워지지 않는다. 손으로: `ai_hub_cli.py inbox [--ack SEQ] [--json]`. | — |
| 원격 브라우저 · 공용 기억 메모 · 캐글 중계 | `relay_worker.py`(상주) · `ai_hub/relay.py`(지키미 · Chromium 설치) · `wsclient.py`(표준 라이브러리 WebSocket) · `browse.py` · `browser_render.py` · `kaggle_run.py` · `browser_install.sh`. 피클 원격 브라우저(화면 통째)가 한도를 많이 써서, 웹 확인은 MCP `browse` 로 — Worker 가 정적 페이지는 edge 에서 본문만 뽑고, JS 앱 · 클릭 · 입력 · edge 가 막힌 곳은 Durable Object `BrowserRelay` 를 거쳐 1 · 2호기의 relay_worker 가 헤드리스 브라우저로 연다 — Lightpanda(1.0.7 고정 · sha256 확인, 2026-12-09 실측 최고 메모리 25~102MB, `--block-private-networks`, MemAvailable 120MB 미만이면 안 띄움)를 먼저, 못 띄우거나 · 못 열거나 · 글이 비면 Chromium(346~485MB, 220MB 미만이면 안 띄움)으로 다시(동작을 이미 했으면 다시 안 함). 둘 다 이미지 · 글꼴 · 영상 안 받음, 끝나면 닫음, oom_score_adj 1000. 결과 `via` · Lightpanda `peak_mb` · 넘김 까닭 `fallback`. 오라클은 `wss://<허브>/relay/connect` 로 밖을 향해 붙는다(인바운드 포트 없음, `FOURAI_ORACLE_TOKEN`). 사설망 · 루프백 · 메타데이터(169.254.169.254) 주소는 주소 · 리다이렉트 · 하위 요청마다 막는다. MCP `remember` 메모는 DO 가 받는 즉시 보내고 relay_worker 가 피클 큐(kind=memory, warn)에 넣는다 → 피클이 `inbox_append.py` 로 정식 기억에. `kaggle` 은 `~/.4ai-keys.env` 의 KAGGLE_USERNAME · KAGGLE_API_TOKEN 이 있을 때만(비공개 스크립트 커널, 하루 20번). 지키미: 회차(1호기 10분) · mirror(2호기 30분)가 `dead · hung · stale` 이면 다시 띄우고(쿨다운 15분, 자가 치유 이력 `relay`), Chromium 이 없으면 `browser_install.sh`(사용자 venv `~/.4ai-browser` 에 playwright · kaggle · Lightpanda, 비밀번호 없는 sudo 면 의존 라이브러리)를, Chromium 은 있고 Lightpanda 만 없으면 `browser_install.sh lightpanda` 를 하루 한 번까지 분리 실행(glibc 가 모자란 호기는 받지 않고 `~/.4ai-browser/lightpanda.status` 에 까닭만). 문서(PDF · docx · xlsx · pptx)는 받기(fetch) 뒤 MarkItDown 0.1.10(MIT · 2026-12-24, `~/.4ai-browser/md` 별도 venv — Chromium 이 준비되면 `browser_install.sh markitdown` 을 하루 한 번까지 분리 실행, 결과 `md/markitdown.status`)으로 마크다운 글이 된다: 하위 프로세스 · 비밀 없는 환경 · 20초 · 남은 메모리 250MB 이상(실측 최고 164~168MB) · LLM 안 붙임(바깥 API 0) · 8MB까지, 결과 `via: fetch+markitdown` · `doc`. Worker edge 는 문서를 글로 풀지 않고 오라클로 넘긴다. 끄기 `FOURAI_MARKITDOWN=0`(안 깔고 안 씀). 공개 상태 `hub.relay` = `{node, connected, browser, lightpanda, markitdown}`(→ `/4ai/brief` 의 `relay`), 스스로 시험 `selftest.render` 에 `via` · `peak_mb` — 새로 깔린 Lightpanda 는 느림 모드여도 곧바로 한 번 시험한다. 손으로: `ai_hub_cli.py relay [--ensure]` · `ai_hub_cli.py browse URL [--mode render] [--find 낱말] [--chars 1500] [--links] [--remote]` — **Claude Code 세션도 웹은 이것으로**(2026-12-10): 첫 줄 JSON(via · find 일치 수 · 잘림), 다음은 find 일치 줄(앞뒤 한 줄)만. 그 컴퓨터에 render 가 없어 JS 페이지를 다 못 읽었고 `FOURAI_BOARD_TOKEN`(슬롯) · `~/.4ai-keys.env` 오라클 토큰이 있으면 Worker MCP `browse`(오라클)로 넘긴다. 허브 안내(`/4ai/guide` 7장)에 "웹은 browse 로 · 감시는 brief 의 act" 규칙이 있다 — 피클 · Claude 예약 루틴이 읽는다. 끄기 `FOURAI_RELAY=0` · 설치만 끄기 `FOURAI_BROWSER_INSTALL=0` · Chromium 만 끄기 `FOURAI_BROWSER=0` · Lightpanda 만 끄기 `FOURAI_LIGHTPANDA=0`. | — |
| 협업 판 | `ai_hub/board.py`. Worker 판(`/4ai/board` · MCP `get_board` · `update_board`)에 서버 · AI 넷 · 할 일이 한 장으로 보인다(2026-12-10 사용자: «모든 AI 가 공유하고 협업»). 허브는 새 파이프라인을 열 때 판의 열린 질문(`kind=ask` · `todo` · owner `4ai`/`any`, 가장 오래 기다린 것)을 이번 회차 질문으로 받고(판에 doing + "p-… 회차 질문으로 받음"), 회차가 끝나면 결과(확정 두 줄 · 미검증 수 · 다음 할 일 하나 · 참여)를 note 로 달아 done 으로 닫는다. 공개 상태 `pipeline.board_task`. 판에 닿지 못하면 10분 쉬고(`board-state.json`) 기본 질문 차례로 — 회차는 막지 않는다. 손으로: `ai_hub_cli.py board`(마크다운) · `ai_hub_cli.py board status "하는 일"` · `ai_hub_cli.py board add "제목" --owner user` · `ai_hub_cli.py board add "질문" --kind ask` · `ai_hub_cli.py board update T3 --state done --note "…"` — 쓰기 토큰은 `FOURAI_BOARD_TOKEN`(슬롯 토큰) 또는 `~/.4ai-keys.env` 의 `FOURAI_ORACLE_TOKEN`(허브, `--as` 로 그 AI 대신). 끄기 `FOURAI_BOARD=0`(시험은 늘 끈다). | — |
| 단독 일 | `ai_hub/solo.py`. 판에서 ChatGPT · Gemini **하나에게** 맡긴 일(폰 `/m` · 다른 AI, `kind=task` · `todo` · 남이 맡긴 것)을 허브가 한다(2026-12-10 사용자: «각각 ai 단독으로 일을 시킬수 있게»). ChatGPT 는 허브 크론(`ai_hub_cli.py round --pipeline`, 출력 `solo`)이 회차 뒤에, Gemini 는 상주 워커가 쉬는 틈에 — AI 마다 10분에 하나. 장부 · 고르게 쓰기 · 자가 치유 쉼을 그대로 지켜 몫이 없으면 판에 쓰지 않고 todo 로 둔다. doing("허브가 …에게 맡김") → 한국어 답 ≤380자를 note 로 달고 done(그 AI 이름으로), 실패면 blocked + 짧은 코드. Claude 몫은 예약 루틴, 피클 몫은 피클 10분 점검(`brief.board.for_pickle`)이 본다. 맡긴 일에 웹 주소가 있으면(2026-12-12, 피클 요청 «4개 AI 모두 원격 브라우저») 허브가 그 주소 하나를 오라클 원격 브라우저(`browse.run_browse`, 공인 주소만 · auto)로 열어 본문 1,500자를 프롬프트에 자료로 붙인다 — 도구를 못 부르는 ChatGPT · Gemini 칸도 웹을 읽는다. 결과 `web`(via). 못 열면 모른다고 답하게 한다. 끄기 `FOURAI_SOLO_WEB=0`. 끄기 `FOURAI_SOLO=0`. | — |
| 정각 원탁(매시 00분) | `ai_hub_cli.py hourly` · `ai_hub/hourly.py`. 2026-12-12 사용자: «모든 ai는 매시 정각 예약 … 자동 병렬처리, 자동 최적화, 자동검증, 자동 적용, 자동 협업, 자동 공용 기억 공유». **LLM 호출 0** — AI 를 부르는 일은 10분 회차가 하고, 정각 원탁은 그 둘레를 한다. ① 병렬: Worker 상태 · 판, 한도 장부, 이 호기 기록을 스레드로 한꺼번에 읽고 읽기마다 ms · 성패를 남긴다. ② 검증: 지난 1시간에 끝난 파이프라인의 차례별 결과 · 놓친 겹(시한 초과 · 중계 오류 · Fire 없음), Worker 에 걸린 회차 = 이 호기 마지막 회차인지 재조회, 같은 질문이 연달아 2번 넘게 돌았는지. ③ 최적화: AI 마다 다음 1시간 몫(남은 양 ÷ 초기화까지 시간), 70% 넘었거나 쉬는 쪽은 '아낌'. ④ 협업: 판에서 1시간 넘게 아무도 안 잡은 `owner=any` 할 일 하나를 몫이 가장 넉넉한 허브 AI(ChatGPT · Gemini)에게 넘기고(단독 일 처리기가 푼다), 판에 ChatGPT · Gemini 와 허브(oracle) '지금' 한 줄씩 — Worker 는 허브 줄을 판 · brief 의 `정각 원탁:` 으로 보인다. ⑤ 공용 기억: 하루 안에 승격된 합의(`memory.jsonl`, 2명 이상 지지 · 충돌 없음) 가운데 안 나눈 것 최대 2건을 공용 기억 메모(`/memory/note`, oracle)로 — 모든 AI 가 `get_shared_memory` 로 보고 피클이 HOT · WARM 으로 옮긴다. ⑥ 적용: 설치본이 저장소 사본과 다르면 자동 업데이트를 바로 한 번. 기록 `hourly.json` · `hourly.jsonl`(30일). 공개 상태에는 싣지 않는다(KV 쓰기를 늘리지 않게 — 판은 Durable Object 저장소). 크론 `0 * * * *`(1호기 · 2호기는 `--standby` 로 1호기가 15분 넘게 조용할 때만) — `ai_hub/cronsync.py` 가 selfupdate 때마다 crontab 에 그 한 줄이 없으면 덧붙이고 다시 읽어 확인한다(다른 줄은 그대로, 틀리면 되돌림, SSH 불필요). 덤: 기본 질문 차례를 `rounds.jsonl` 줄 수(읽을 때 2,000줄에서 잘림) 대신 상태의 누적 회차 수로 센다 — 2,000회 뒤 같은 질문만 도는 일을 막는다. 끄기 `FOURAI_HOURLY=0` · `FOURAI_CRONSYNC=0`. | — |
| 중계 끄기 | 환경변수 `FOURAI_RELAY_OFF=1` 이면 중계를 부르지 않는다. 설치 검증 회차(`install_oracle.py` verify)가 이것으로 중계 비용 · 호출 간격을 쓰지 않는다. | 환경변수만 |

## 무료 플랜 연결 (2026-12 조사)

결제 없이 네 슬롯을 채우는 길. 한도는 바뀌므로 각 서비스 문서에서 다시 확인한다.

| 슬롯 | 무료 길 | 한도(조사 시점) | 설정(`~/.4ai-keys.env`) |
|---|---|---|---|
| chatgpt (키가 있을 때 우선) | [Groq](https://console.groq.com/docs/rate-limits) 무료 등급의 OpenAI 공개 모델 `openai/gpt-oss-120b` — OpenAI 호환 API. ChatGPT 제품은 아니므로 제출에 `model`(예: `openai/gpt-oss-120b via api.groq.com`)이 남는다 | 분당 30회 · 하루 1,000회 · 하루 20만 토큰(조직 단위). 한 차례 약 4천 토큰 | `FOURAI_LIVE=1`, `OPENAI_API_KEY=<Groq 키>`, `FOURAI_OPENAI_BASE_URL=https://api.groq.com/openai/v1`, `FOURAI_OPENAI_MODEL=openai/gpt-oss-120b`, `FOURAI_OPENAI_REASONING_EFFORT=low` |
| chatgpt (기본 · 키 없음) | 허브 브리지 Worker 의 [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/pricing/) 중계 — OpenAI 공개 모델 `@cf/openai/gpt-oss-120b`. 오라클 설치 기본값(`FOURAI_BRIDGE_URL` · `FOURAI_ORACLE_TOKEN`)만으로 켜지고 키 파일을 고칠 필요가 없다. 제출의 `model` 은 `openai/gpt-oss-120b via workers-ai` | 하루 10,000 뉴런 무료(UTC 0시). 한 차례 ≈ 200 뉴런, Worker 하루 상한 `LLM_DAILY_CAP` 30회 ≈ 6,000 뉴런. 파이프라인은 시간당 약 3번 부르므로(2026-12-07 실측) 상한은 저녁 7~8시 KST 에 닿고, 그 뒤 09:00 KST 까지 chatgpt 차례는 바로 skipped 다 | 없음. 끄기 `FOURAI_BRIDGE_AI=0`. Worker 에 `AI` 바인딩이 있어야 한다(fleet-hub `cf_deploy.py --code-only`) |
| gemini | Google AI Studio 무료 키 — 기존 `gemini_worker.py` | 무료 등급 | 기존 그대로 |
| claude | 무료 API 는 없다. 사용자의 Claude 이용권으로 도는 Claude Code 세션(예약 작업)이나 [claude-code-action](https://code.claude.com/docs/en/github-actions) 의 `claude_code_oauth_token`(구독 토큰)으로 추가 비용 없이 낸다 | 이용권 사용량 | 슬롯 토큰으로 `/4ai/submit` |
| pickle | 오라클 안 로컬 분신(`mode=local`) | 없음 | 기존 그대로 |

- GitHub Models 는 [2026-07-30 에 종료](https://github.blog/changelog/2026-07-30-github-models-is-now-retired/)됐다. 쓰지 않는다.
- Activepieces 중계(위 «중계 슬롯»)는 Activepieces 무료 사용량을 쓴다. 무료 플랜만 쓸 때는 끄고 위 길을 쓴다.

## 4/4 즉시 완주 (3/4 에서 10분 멈추지 않기)

`gemini_worker.py` 가 gemini 턴을 기록한 직후 같은 자리에서 `pickle_turn.advance()` 를 부른다.
사람이 허브 `/submit` 으로 올려 둔 pickle 제출(24시간, 아직 안 쓴 것)이 있으면 그것을 먼저 쓰고,
없으면 PickleAdapter(로컬 분신, `mode=local`, 과금 0)가 기준본 발췌를 근거로 제출한다.
제출은 `service.submit_pipeline_turn` 그대로라서 차례 검사·개인정보 치환·턴 기록·4/4 회차
계산(`rl_4ai_reward`)·기억 승격·브리지 게시가 기존 코드로 돈다. 파이프라인이 없거나 이미
completed 면 새 파이프라인을 만들지 않고 그대로 둔다(반복 재계상 금지). 동시 실행은
`pickle-turn.lock`(flock)으로 막는다. 끄기: `PICKLE_TURN_ON=0`.
```

## oracle-webcheck — 브라우저 진단 CLI + API, Lightpanda 기준 (2026-12-13)

호기마다 허브가 스스로 깔고 검증한다(SSH 없이). selfupdate 크론이 `ai_hub/webcheck_setup.py` 로
`webcheck/install.sh` 를 처음 · 코드가 바뀌었을 때 한 번 돌린다. 952MB 호기라 엔진은 Lightpanda(수십 MB)가 먼저,
안 되거나 비었을 때만 헤드리스 Chromium — 허브 원격 브라우저와 같은 길(`browse.render_page` → `browser_render.py`).

- 진단: 아키텍처 · 메모리 · 스왑 · OS · sudo → `~/AI-hub/webcheck/diag.json`
- CLI: `oracle-webcheck [URL]`(기본 https://example.com) — `/usr/local/bin`(sudo 가 없으면 `~/.local/bin`).
  HTTP 상태 · 응답 시간 · 제목 · 엔진을 찍는다. 끝 코드 0 = HTTP 400 미만 + 기대 제목 일치(example.com 이면 `Example Domain`,
  다른 주소는 `--expect-title`), 1 = 실패(stderr 에 까닭). `--json` · `--timeout`(기본 45) · `--engine chromium`(스크린샷
  `/tmp/oracle_webcheck.png`, `--no-sandbox`).
- API: `GET /health/browser`(기본 example.com · 제목 확인, `?url=…&expect_title=…`) + 헤더 `X-API-Key`
  → `{"status":"ok","http_code":200,"title":"Example Domain","elapsed_sec":1.2,"engine":"lightpanda"}`.
  401 키 없음 · 틀림 · 400 사설 · 메타데이터 주소 · 429 다른 확인이 도는 중 · 502 브라우저 · 사이트 오류. `GET /health` 는 서버만.
  systemd `oracle-webcheck.service`(enable — 재부팅 뒤에도 뜬다, MemoryMax 650M). `127.0.0.1:8790` 에만 연다
  (호기에 인바운드 포트를 열지 않는 규칙). 밖에서 직접 부르려면 유닛의 `ORACLE_WEBCHECK_HOST=0.0.0.0` 과 OCI 보안 목록 ·
  iptables 를 사람이 바꾼다. 밖에서는 MCP `browse {mode:"render"}` 가 같은 오라클 브라우저를 돌린다.
- 키: `~/.4ai-keys.env` 의 `ORACLE_WEBCHECK_API_KEY` — 없을 때만 새로 만든다. 출력 · 로그 · 상태 어디에도 값을 쓰지 않는다
  (공개 상태에는 지문 8자 `key_fp` 만). 호기에서 볼 때: `grep ORACLE_WEBCHECK_API_KEY ~/.4ai-keys.env`.
- 검증 로그: `~/AI-hub/webcheck/verify.log`(CLI 한 번 · curl 로 API 한 번 · 키 없이 401 · systemctl enabled/active).
- 상태 보고: 호기 보고 `note` = `webcheck ok (cli 200 · api 200 · nokey 401 · systemd)`(두 호기, `get_fleet_status`),
  허브 상태 `hub.webcheck` = arch · mem_total_mb · swap_total_mb · sudo · service · cli_check · api_check · api_nokey_http …
  (상태를 게시하는 1호기, `get_4ai_state`). systemd 가 enabled · active 가 아니면 `webcheck FAIL (… · systemd_…)`.

## 키 (한 파일, chmod 600)

`~/.4ai-keys.env`

```
FOURAI_LIVE=0
GEMINI_API_KEY=
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
FOURAI_COPILOT=0
COPILOT_GITHUB_TOKEN=
FOURAI_BRIDGE_URL=https://pickle-fleet-hub.watersun79.workers.dev
FOURAI_ORACLE_TOKEN=
FOURAI_LOCAL_TOKEN=
NEON_DATABASE_URL=
SLACK_WEBHOOK_URL=
CF_ANALYTICS_TOKEN=
CF_ACCOUNT_ID=
```

키를 채우고 `FOURAI_LIVE=1` 로 바꾸면 다음 회차부터 해당 어댑터가 실제 모델을 부른다.
값은 상태·로그·오류 어디에도 남지 않는다(`configured: true/false` 만 노출).

## 정직성 규칙

- `mode=mock` 제출은 `simulation` 블록에만 남고 `quorum`·합의·기억 승격에 **절대** 세지 않는다.
- 장기 기억 승격은 실제(live/local) AI 2명 이상이 같은 `확정` 주장을 지지하고 합의 ≥ 0.75, 충돌 없음일 때만.
- 개인정보는 들어오는 즉시 `[PII:kind]` 로 치환하고 원문을 저장하지 않는다.
- 전화·문자·메일·결제·광고 동의·공개 게시는 하지 않는다.

## 시험

```bash
python3 -m unittest discover -s tools/AI-hub/tests -p "test_*.py"
```
