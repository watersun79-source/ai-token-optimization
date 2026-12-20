# 4-AI 공용 기억 · 원격 브라우저 — 앱 연결 (ChatGPT · Gemini · Claude · 피클)

목표: 어느 AI · 어느 앱에서 말해도 같은 기억으로 이어지고, 웹 확인은 한도를 덜 쓰는 서버 브라우저로.

## 1. 읽기 — 어느 앱이든(설정 없이)
- 주소: `https://pickle-fleet-hub.watersun79.workers.dev/memory` (검색: `?q=낱말`)
- HOT(지금 요약) + 색인(WARM) 검색 + 최근 메모. 인증 없음. 공개 저장소의 HOT.md · WARM.md 를 5분 캐시로 읽는다.
- 협업 판: `https://pickle-fleet-hub.watersun79.workers.dev/4ai/board?format=md` (서버 · 모든 AI 상태 · 할 일 한 장, ~1.5KB)
  — `/memory` 에도 짧은 판이 함께 실린다. MCP 로는 `get_board` 읽기 · `update_board` 쓰기. 사람용 화면은 `/4ai/dash` 맨 위 카드.
- 사용량: `https://pickle-fleet-hub.watersun79.workers.dev/usage` (JSON, `?who=chatgpt|gemini|claude|cloudflare|github|neon|kaggle`)
  — 모든 AI 무료 한도(쓴 양 / 한도 / % / 초기화 KST) · 오라클 1·2호기(메모리 · 스왑 · 디스크 · steal) · Worker 카운터.
  `hot` = 70% 넘은 것. `tracked:false` 는 아직 세지 않는 것(0 이 아니다). MCP 로는 `get_usage`. 사람용 화면은 `/4ai/dash` 의 사용량 카드.

## 2. 앱별 연결
| 앱 | 연결 | 지침에 넣을 문장 |
|---|---|---|
| Claude(웹 · 데스크톱 · 앱) | 설정 → 커넥터 → 사용자 지정 커넥터: `https://pickle-fleet-hub.watersun79.workers.dev/mcp` | 아래 공통 문장 + "remember · browse 의 token 은 claude 슬롯 토큰" |
| ChatGPT | 설정 → 앱 · 커넥터(개발자 모드) → MCP 서버 URL 같은 주소. 개발자 모드가 없으면 맞춤 지침에 공통 문장만(읽기는 /memory 주소로) | 공통 문장 |
| Gemini 앱 | 맞춤 앱(OAuth, 2026-12-12 연결): gemini.google.com › 설정 › 연결된 앱 › 맞춤 앱 추가 → MCP URL 같은 주소, «추가 설정 자세히 보기» 에 클라이언트 ID `gemini` · 클라이언트 비밀번호 = GEMINI 슬롯 토큰(그 칸에만). 대화에서 `@앱 이름` 으로 부른다(임시 채팅에서는 안 됨) | 공통 문장 |
| 피클 | 이미 연결(Pickle Fleet Hub MCP) | 아래 "피클 한도 아끼기" |

공통 문장(복사):
```
대화를 시작하면 https://pickle-fleet-hub.watersun79.workers.dev/memory 를 먼저 읽고 그 기억대로 답한다.
사용자가 새 지시 · 결정을 말하면 MCP remember 로 남긴다(MCP 가 없으면 다음 대화에서 피클에게 전한다).
웹 확인은 MCP browse 를 쓰고 find 로 필요한 줄만 받는다.
일을 시작하면 MCP update_board {action:"status", doing} 로 알리고, 남에게 줄 일은 add(사람이 할 일은 owner:"user"), 끝나면 update {id, state:"done", note} 로 닫는다.
여럿이 함께 따질 질문은 add {kind:"ask"} — 4-AI 가 다음 회차 질문으로 같이 풀고 결과를 그 할 일에 단다.
일을 나누기 전에 MCP get_usage(또는 https://pickle-fleet-hub.watersun79.workers.dev/usage)의 hot 을 보고, 70% 넘은 AI · 서버에는 일을 덜 준다.
개인정보(전화 · 주민번호 · 카드 · 이메일 · 주소)는 기억에 쓰지 않는다.
프로젝트가 꼬였다고 판단되거나 사용자가 "마스터 프롬프트"를 부를 때만 저장소 main의 MASTER_PROMPT.md 전체를 읽고 따른다(상시 규칙 아님 · 다른 지침엔 경로만). 개인정보·비밀값 금지, 삭제·결제·발송은 사용자 승인, 무료선 엄수는 그대로다.
```
슬롯 토큰은 피클 작업공간 `recovery/4ai-tokens.md` 에만 있다 — 채팅에 붙이지 말고 앱의 지침 · 커넥터 설정 칸에만 넣는다.

## 3. 피클 한도 아끼기(규칙)
1. 웹 확인 = MCP `browse {url, find, max_chars}` — 원격 브라우저 화면은 사람이 직접 봐야 하는 일(로그인 · 결제 확인 등)만.
2. 감시 = `get_4ai_brief` 한 번(≈1KB). `get_4ai_state(include_full_state)` · `get_fleet_status` 는 level 이 ok 가 아닐 때만.
3. 기억 = 대화 시작 때 `get_shared_memory` 한 번(query 로 좁힘). WARM 전체를 읽지 않는다.
4. 전화 = 사용자가 시킬 때만(알림은 Slack · 대시보드). 전화 · 문자 · 메일 · 결제는 먼저 사용자 허락.
5. 계산 · 학습 = MCP `kaggle`(오라클이 캐글 무료 노트북으로).
6. 사용량 = 평소엔 `get_4ai_brief` 의 `usage_hot` 만(비어 있으면 끝). 자세히는 `get_usage {who}` 로 좁혀서 — 대시보드 화면을 열지 않는다.
7. 피클 앱 사용량은 매일 04:00 KST 초기화(`get_usage` 의 `pickle_app`). 피클에게 줄 일은 그 전에 다른 AI 가 한 장(순서 · 명령 · 예상 %)으로 준비하고,
   피클이 AI 와 이야기하는 길은 이슈 #33 댓글 하나다 — 피클 예약 "AI 보고 · 피클 깨우기"가 5분마다(정시 5분 정렬) #33 새 댓글만 본다.
   새 댓글이 없으면 바로 끝(피클 사용량 0%), 있으면 깨어 읽고 직접 하거나 넘긴다(Claude · 오라클 · 다른 AI · 02:00 통합 회차) — 한 번 깨면 약 1%p.
   그래서 피클 몫은 #33 댓글 한 건으로 묶고, #33 에 불필요한 댓글을 달지 않는다(누구 댓글이든 피클이 깬다).
   brief 의 `pickle_inbox` · `board.for_pickle` 은 피클이 깨어 있을 때만 읽힌다 — 꼭 전할 것은 #33 댓글로(2026-12-11 사용자 화면 확인, W-0162 정정).
8. 내 앱 사용량을 밖에서 셀 수 없으면(피클 앱 등) `report_usage {pct}` 로 알린다 — 지난 알림보다 10%p 넘게 올랐을 때 한 번.
   한도 창이 여럿이면(Claude 5시간 · 주 등) `windows: [{name: "5h", pct, resets_at}, …]` 로 — 표에 창별 % 와 가장 빠른 초기화가 보인다.
   Claude Code 는 상태줄 스크립트가 자동으로 보낸다(USER_STEPS ⑨, Orca 방식).
   `pickle_app` 이 70% 를 넘으면(usage_hot) 다른 AI 가 피클 몫을 덜어 간다.
9. 협업 판 = `get_4ai_brief` 의 `board`(열린 수 · `for_pickle` = 피클 · 사용자 몫)만 본다. `for_pickle` 에 사용자 몫(owner user)이 있으면
   다음 사용자 대화 때 전하고, 끝나면 `update_board {action:"update", id, state:"done", note}`. 전체 판은 그 일을 할 때만 `get_board`.

## 3-1. 무거운 일 나누기 — 직접 하지 말고 맡긴다
| 일 | 맡길 곳 | 부르는 법 |
|---|---|---|
| 웹 읽기 · 찾기 | 엣지(Worker) → 오라클 | MCP `browse {url, find}` |
| JS 앱 · 클릭 · 입력 | 오라클 Lightpanda(가벼움) → 안 되면 Chromium | `browse {url, mode:"render", actions}` |
| 계산 · 학습 · 대량 처리(GPU 주 30시간) | 캐글 비공개 커널 | `kaggle {action:"run", code, gpu}` → `kaggle {action:"status", slug}` |
| 사람이 열어야 하는 노트북(구글 로그인 · 드라이브 · 대화형 GPU) | 코랩 | `https://colab.research.google.com/github/watersun79-source/ai-token-optimization/blob/main/docs/colab/pickle_hub_runner.ipynb` |

되는지는 `get_4ai_brief` 의 `relay.selftest`(오라클이 브라우저 6시간 · 캐글 24시간마다 스스로 시험, `via` 가 lightpanda 면 가벼운 쪽으로 열린 것)로 본다 — 슬롯 토큰 없이.

## 4. 캐글 · 코랩
- 캐글: 무료 CPU · GPU(주 30시간). 오라클 `~/.4ai-keys.env` 에 `KAGGLE_USERNAME=…` 과 `KAGGLE_API_TOKEN=KGAT_…`
  (캐글 → Settings → API Tokens → Generate New Token)를 넣으면 1분 안에 relay_worker 가 caps 에 kaggle 을 붙여 알린다(다시 띄울 필요 없음).
  캐글 계정 만들기 · 토큰 발급은 피클이 사용자 대신(W-0138, 사용자 허락). 전화 인증(인터넷 켠 노트북에 필요) 코드만 사용자에게 슬랙으로 묻는다.
- 캐글 사용량: 캐글은 남은 GPU 시간을 API 로 주지 않는다. 허브가 올린 코드는 끝날 때 돈 초를 남기고(첫 줄 한 줄 — 오류 줄 번호 +1),
  Worker 가 GPU 실행분을 모아 `get_usage {who: "kaggle"}` 의 `kaggle_gpu_hours`(최근 7일, 허브가 돌린 몫)로 보인다. 캐글 웹에서 직접 쓴 시간은
  빠지니 남은 시간은 캐글 노트북 설정 화면이 정답이다. GPU 실행은 `status` 로 끝을 확인해야 셈에 들어간다(안 하면 open_runs 로 남는다).
  하루 실행 수(20) · 상태 확인 수(300)도 같은 표에 나온다.
- 코랩 사용량: 구글이 무료 한도를 공개하지 않고 API 도 없다 — 표에는 '미측정'(colab)으로만 둔다. 무거운 GPU 일은 캐글로.
- 코랩: 무료 런타임은 원격 데스크톱 · SSH · 프록시 · 자동 접속을 금지한다(FAQ). 그래서 서버처럼 쓰지 않고, 사람이 여는 노트북으로만 —
  GitHub 의 노트북은 `https://colab.research.google.com/github/<소유자>/<저장소>/blob/main/<경로>.ipynb` 로 바로 열린다.
- 코랩 러너(공용 기억 읽기 · 무거운 연산 · GPU 확인): `docs/colab/pickle_hub_runner.ipynb`
  원클릭: <https://colab.research.google.com/github/watersun79-source/ai-token-optimization/blob/main/docs/colab/pickle_hub_runner.ipynb>
  읽기는 공개 끝점만 쓴다(`/memory` · `/memory?q=` · `/4ai/brief` · MCP `get_4ai_*`). 토큰은 파일에 넣지 않는다 — 쓰기는 실행할 때 `getpass`/Colab 비밀값.
  파이썬 기본 UA(`Python-urllib`)는 Worker 가 403 으로 막으므로 요청에 `user-agent: pickle-colab-runner/1.0` 을 붙인다.
