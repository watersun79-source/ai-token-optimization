# 사용자 · 피클이 할 일 (2026-12-08 기준)

Claude 가 자동으로 할 수 없는 단계만 모았다: 가입 · 비밀값 · SSH · 결제 · 외부 발송 · 데이터 내보내기.
비밀값(연결 문자열 · 웹훅 주소 · 토큰)은 **채팅에 붙여 넣지 않는다**. 아래 명령은 화면에 보이지 않게 입력받아
서버 키 파일(`~/.4ai-keys.env`, 권한 600)에만 적는다. 저장소 · 허브 상태 · 로그에는 남지 않는다.

순서(급한 것부터): ① 1호기 시험 실패 확인 → ② 2호기 키 맞추기 → ③ Neon → ④ Slack → ⑤ ChatGPT 내보내기(12/19 전)
→ ⑥ Claude 차례 정하기(2027-01-05 전, 라. Copilot 켜기 추천). 예비: ⑦ 배포가 멈췄을 때.
선택: ⑧ Cloudflare 사용량 숫자(Workers 요청 · KV 읽기/쓰기)까지 보기.
선택: ⑨ Claude 구독 사용량(5시간 · 주)을 Orca 처럼 허브에 보내기 — Claude Code 를 쓰는 컴퓨터에서.

> **피클 시간표:** 피클 앱 사용량은 매일 **04:00 KST** 에 초기화된다(W-0160). 피클 몫은 Claude 가 그 전에 한 장으로
> 묶어 둔다(이슈 #33 의 `[피클 04:00]` 댓글 — 순서 · 명령 · 예상 사용량 %). 피클은 예약 "AI 보고 · 피클 깨우기"로
> 5분마다 #33 새 댓글만 확인한다 — 새 댓글이 없으면 바로 끝(사용량 0%), 있으면 깨어 처리(한 번에 약 1%p). 그 한 장이
> 새 댓글이라 따로 깨울 필요는 없다(2026-12-11 사용자 화면 확인, W-0162 정정). #33 에 다른 댓글을 달면 그때마다 피클이 깨므로
> 피클 몫은 한 건으로 묶는다. 지난 댓글은 다시 읽지 않는다. 피클은 깨었을 때 앱 사용량 % 가 10 이상 올랐으면 MCP `report_usage {pct}` 로 한 번
> 알린다 — 사용량 표(`get_usage` 의 `pickle_app`)와 brief `usage_hot` 에 보여 다른 AI 가 미리 일을 넘겨받는다.

---

## ① 1호기 시험 실패 원인 (피클 · SSH 1호기 · 5분)

1호기만 `tests_ok=false`(2호기는 같은 커밋에서 true). 출력에는 시험 이름만 나온다.

피클에게 줄 프롬프트:

> 1호기에 SSH 로 들어가서 아래를 실행하고, 나온 줄을 그대로 Claude 에게 전해 줘. 키 파일은 열지 마.
>
> ```bash
> cd ~/pickle-memory/repo && timeout 600 python3 -m unittest discover -s tests 2>&1 | grep -E "^(FAIL|ERROR):|^Ran |^OK|^FAILED" | head -20
> ```

(#48 이 배포되면 SSH 없이도 `get_4ai_state(include_full_state=true)` 의 `hub.repo_tests` 에 같은 요약이 보인다.)

## ② 2호기 키 맞추기 (피클 · SSH · 5분)

2호기가 1호기 대신 회차를 돌리려면(#49) 2호기 키 파일에도 게시 토큰과 모델 키가 있어야 한다.
없으면 2호기는 대신 돌지 않고 `bridge_unconfigured` 라고만 적는다.

피클에게 줄 프롬프트:

> 피클 PC 에서 1호기의 키 몇 줄을 2호기로 옮겨 줘. 값은 화면에 나오지 않고, 2호기에 이미 있는 키는 건드리지 않아.
> 마지막에 2호기 키 파일의 줄 수만 보여 줘. (h1 · h2 는 평소 쓰는 SSH 이름으로 바꿔서)
>
> ```bash
> ssh h1 "grep -E '^(FOURAI_ORACLE_TOKEN|GEMINI_API_KEY|FOURAI_LIVE|FOURAI_RELAY_URL|FOURAI_RELAY_SECRET)=' ~/.4ai-keys.env" | ssh h2 'f=$HOME/.4ai-keys.env; touch "$f"; chmod 600 "$f"; while IFS= read -r line; do k=${line%%=*}; grep -q "^$k=" "$f" || printf "%s\n" "$line" >> "$f"; done; grep -c "=" "$f"'
> ```

## ③ Neon 연결 — 1호기 장애 시 2호기 자동 인계 켜기 (사용자 가입 2분 + 피클 SSH 3분)

넣기 전까지는 예전처럼 돈다. 넣으면 1호기가 지휘 임대를 잡고, 1호기가 20분 넘게 조용하면 2호기가 이어받는다.
돌아오면 돌려준다. 비용은 Neon Free 한도(월 100 CU-시간) 중 약 30 CU-시간으로 추정한다. 한도 장부
`neon_cu_hours` 에 적고, 한도가 차면 Neon 을 부르지 않는다.

사용자가 할 일:
1. neon.tech 로그인. 이미 쓰는 프로젝트가 있으면 그대로 쓴다. 없으면 Free 로 새 프로젝트를 만들고 지역은 가까운 아시아로 고른다.
2. 대시보드 **Connect** → 연결 문자열(`postgresql://…`)을 복사한다. 채팅에는 붙이지 않는다.

피클에게 줄 프롬프트:

> 1호기와 2호기에 각각 SSH 로 들어가서 아래를 실행해 줘. 첫 줄에서 커서가 멈추면 내가 복사한 Neon 연결 문자열을
> 붙여 넣고 Enter 를 친다(화면에 안 보이는 게 정상). 끝나면 `1` 이 보이면 된다.
>
> ```bash
> read -rs NEON_URL; f=$HOME/.4ai-keys.env; sed -i '/^NEON_DATABASE_URL=/d' "$f"; printf 'NEON_DATABASE_URL=%s\n' "$NEON_URL" >> "$f"; chmod 600 "$f"; unset NEON_URL; grep -c '^NEON_DATABASE_URL=postgres' "$f"
> ```
>
> 10분 뒤 확인: 1호기 `tail -1 ~/AI-hub/cron.log` 에 `"lease": "lease_acquired"` 또는 `"lease_fresh"`,
> 2호기 `tail -1 ~/AI-hub/cron.log` 에 `"lease": "h1_alive"` 가 보이면 정상이다.

확인(SSH 없이): `get_4ai_state(include_full_state=true)` → `hub.lease` = `{"holder": "h1", "mode": "neon", "term": 1}`.
끄기: 키 파일에 `FOURAI_LEASE=0`.

## ④ Slack 알림 켜기 (사용자 3분 + 피클 SSH 3분)

허브 의사(#50)가 30분마다 허브를 살핀다. 경고 · 위급 목록이 **바뀔 때만** 한 번 올리고, 위급이 이어지면
6시간마다 한 번 다시 올린다. 웹훅을 넣는 것이 "자동 발송해도 된다"는 동의다. 넣기 전에는 기록만 한다.

사용자가 할 일:
1. api.slack.com/apps → **Create New App** → From scratch → 이름 `4AI Hub Doctor` → 내 워크스페이스.
2. **Incoming Webhooks** 켜기 → **Add New Webhook to Workspace** → 채널을 고른다(예: `#4ai-alerts`, 새로 만들어도 된다).
3. `https://hooks.slack.com/services/…` 주소를 복사한다. 채팅에는 붙이지 않는다.

피클에게 줄 프롬프트:

> 1호기와 2호기에 각각 SSH 로 들어가서 아래를 실행해 줘. 커서가 멈추면 Slack 웹훅 주소를 붙여 넣고 Enter.
>
> ```bash
> read -rs HOOK; f=$HOME/.4ai-keys.env; sed -i '/^SLACK_WEBHOOK_URL=/d' "$f"; printf 'SLACK_WEBHOOK_URL=%s\n' "$HOOK" >> "$f"; chmod 600 "$f"; unset HOOK; grep -c '^SLACK_WEBHOOK_URL=https://hooks.slack.com/' "$f"
> ```
>
> 1호기에서만 시험 한 번 실행: `cd ~/AI-hub && python3 ai_hub_cli.py doctor`. 지금 경고(1호기 시험 실패)가 있으면
> `"posted": true` 가 나오고 Slack 채널에 글이 하나 올라온다.

## ⑤ ChatGPT 데이터 내보내기 — 12/19(Plus 만료) 전 (사용자 5분)

허브의 ChatGPT 차례는 Plus 가 아니라 무료 Workers AI(gpt-oss) 중계로 채워지므로 만료돼도 그대로 돈다.
다만 Plus 에서만 되는 ChatGPT 앱의 예약 작업은 멈춘다.

1. ChatGPT → 설정 → **데이터 제어** → **데이터 내보내기** → 확인.
2. 메일로 온 링크(24시간 유효)에서 zip 을 받아 Google Drive 의 `4ai-backup/chatgpt-export-2026-12` 에 올린다.
3. (선택) 기억으로 옮기기 — 피클 PC 에서 압축을 풀지 않고 후보만 뽑는다(토큰 절약, 개인정보는 가려져 나온다):

   ```bash
   cd ~/pickle-memory/repo && git pull -q --ff-only && python3 -I tools/long-memory/chatgpt_pick.py ~/Downloads/<내보내기>.zip > /tmp/picked.txt; tail -1 /tmp/picked.txt
   ```

   `picked.txt` 에서 사람 지시 · 결정인 줄만 골라 `inbox_append.py --raw "<그 줄 문장>" --ts "<[ ] 안 시각>"
   --type rule|decision --applied chatgpt-export-2026-12` 로 넣는다. `(이미 기억)` · `(개인정보:…)` 줄은 넣지 않는다.
   이름 · 주소는 패턴으로 못 잡으니 눈으로 본다. 끝나면 `rm /tmp/picked.txt`(원본 zip 은 드라이브에만).

## ⑥ Claude 차례 — 2027-01-05(Pro 만료) 전에 정하기 (사용자 결정)

Pro 가 끝나면 이 세션 같은 Claude 예약 작업(점검 · PR)이 멈춘다. 허브는 claude 차례를 시한(30분) 뒤
건너뛰고 나머지 AI 로 계속 돈다. 고르는 시점은 12/28 쯤이 좋다.

- 가. Pro 갱신 — 유료라 사용자 결정. 지금처럼 Claude 가 점검 · 수정 · PR 을 계속 맡는다.
- 나. claude.ai 무료 + Pickle Fleet Hub 커넥터 — 가끔 손으로 `submit_4ai_turn` 차례를 낸다.
- 다. 그대로 둔다 — claude 차례는 건너뛰기로 닫히고 3-AI 로 돈다.
- 라. (추천 · 가~다와 같이) GitHub Copilot CLI — 무료 · 자동. 허브 코드는 준비돼 있고 꺼져 있다
  (`adapters/copilot_adapter.py`). 켜면 claude 차례를 하루 1번(달 45번 상한) Copilot 이 채우고,
  상한 · 실패 때는 예전 경로(예약 작업 Fire)로 돌아간다. Pro 가 끝나도 바꿀 것이 없다.
  주의: Copilot Free 는 모델을 고를 수 없고 자동 선택만 된다 — 그래서 답한 모델이 Claude 가 아닐 수 있다.
  제출에 `model: copilot:auto` 로 남는다. 유료 플랜이면 `FOURAI_COPILOT_MODEL=claude-haiku-4.5` 로 고정할 수 있다.

Pro 를 갱신하지 않기로 했으면(나 · 다 · 라) 피클이 1 · 2호기 키 파일에 끝나는 날을 한 줄 넣는다.
안 넣어도 허브가 Fire 없는 claude 차례를 6시간 보고 스스로 '잠듦'으로 넘기지만(그동안 9분씩 서고 경고가 뜬다),
넣으면 그날부터 경고 없이 바로 넘긴다. 갱신했으면 넣지 않는다(넣었으면 지운다).

> ```bash
> for h in h1 h2; do ssh $h 'f=$HOME/.4ai-keys.env; grep -q "^FOURAI_CLAUDE_ROUTINE_END=" "$f" || echo "FOURAI_CLAUDE_ROUTINE_END=2027-01-05" >> "$f"; grep -c "^FOURAI_CLAUDE_ROUTINE_END=" "$f"'; done
> ```

### 라. 켜는 법 (12/28 쯤 · 사용자 1분 + 피클 10분)

1. **사용자** — GitHub 계정에서 Copilot Free 를 켠다(무료지만 가입 성격이라 직접): github.com → Settings → Copilot.
2. **피클** — 아래 프롬프트를 그대로 준다.

> GitHub 에서 fine-grained personal access token 을 하나 만들어 줘. 소유자는 내 개인 계정, 만료 90일,
> 저장소 권한은 없음, Account permissions 에서 "Copilot Requests" 만 Read-only 로. classic 토큰(ghp_)은 안 된다.
> 토큰 값은 화면 · 채팅 · GitHub 어디에도 붙이지 말고 1호기 키 파일에만 넣어 줘. 그다음 1호기에서:
>
> ```bash
> command -v copilot >/dev/null || curl -fsSL https://gh.io/copilot-install | bash
> B=$(command -v copilot || ls ~/.local/bin/copilot 2>/dev/null); echo "bin=$B"
> f=$HOME/.4ai-keys.env; chmod 600 "$f"
> grep -q '^FOURAI_COPILOT_BIN=' "$f" || echo "FOURAI_COPILOT_BIN=$B" >> "$f"
> grep -q '^FOURAI_COPILOT=' "$f" || echo "FOURAI_COPILOT=1" >> "$f"
> read -rs -p "token: " T && echo && { grep -v '^COPILOT_GITHUB_TOKEN=' "$f"; echo "COPILOT_GITHUB_TOKEN=$T"; } > "$f.new" && mv "$f.new" "$f" && chmod 600 "$f"; unset T
> cd ~/AI-hub && python3 ai_hub_cli.py copilot --check
> ```
>
> 마지막 줄의 JSON(토큰은 없다)만 Claude 에게 전해 줘. `"ok": true` 면 끝.
> `why_not`/`err` 가 있으면: `no_cli` 설치 경로, `copilot_auth` 토큰 권한, `copilot_args` CLI 버전, `low_mem` 메모리.

- 끄기: 키 파일의 `FOURAI_COPILOT=1` 을 지우거나 0 으로. 상태는 `/4ai/brief` · `hub.copilot`
  (하루 · 달 사용 수, 마지막 결과)에 보인다.
- 2호기가 대신 돌 때도 쓰려면 2호기에서 같은 단계를 한 번 더(토큰은 같은 것).

## ⑦ 예비 — 배포가 멈췄을 때만 (피클 · SSH 1호기)

허브 의사가 `deploy_stuck` 을 알리고 2시간 넘게 이어질 때만 쓴다. 평소에는 자동 배포가 한다.

> ```bash
> git -C ~/pickle-memory/repo pull --ff-only -q && cd ~/AI-hub && timeout 900 python3 ai_hub_cli.py selfupdate --restart-serve; tail -2 ~/AI-hub/selfupdate.jsonl
> ```

## ⑧ Cloudflare 사용량 숫자 켜기 — 선택 (피클 · 대시보드 3분 + SSH 1호기 2분)

허브가 모든 AI · 서버 사용량을 `…/usage` · MCP `get_usage` · `/4ai/dash` 사용량 카드에 올린다. Cloudflare 숫자
(Workers 요청 · KV 읽기 · KV 쓰기 — 2026-12-07 KV 쓰기 소진 사고가 난 곳)는 **읽기 전용 분석 토큰**이 있어야 잰다.
없으면 "미측정"으로 둔다(0 으로 지어내지 않는다). 허브는 1시간에 한 번만 묻는다.

피클에게 줄 프롬프트:

> 1. Cloudflare 대시보드 → 오른쪽 위 프로필 → **My Profile → API Tokens → Create Token → Create Custom Token**.
>    이름 `4ai-usage-read`, 권한은 **Account · Account Analytics · Read 하나만**, Account Resources 는 이 계정만.
>    Edit 권한은 하나도 넣지 않는다(Worker 배포용 임시 토큰과 다른 것 — 이건 오래 둬도 되는 읽기 전용).
> 2. **Workers & Pages** 첫 화면 오른쪽의 **Account ID** 를 복사해 둔다.
> 3. 1호기에 SSH 로 들어가서 아래를 실행. 커서가 멈추면 첫 줄에 토큰, 둘째 줄에 Account ID 를 붙여 넣고 각각 Enter.
>
> ```bash
> read -rs T; read -rs A; f=$HOME/.4ai-keys.env; sed -i '/^CF_ANALYTICS_TOKEN=/d;/^CF_ACCOUNT_ID=/d' "$f"; printf 'CF_ANALYTICS_TOKEN=%s\nCF_ACCOUNT_ID=%s\n' "$T" "$A" >> "$f"; chmod 600 "$f"; unset T A; cd ~/AI-hub && python3 ai_hub_cli.py usage --cf-check
> ```
>
> `"requests"` 와 `"kv"` 숫자가 나오면 끝. `"error"` 가 `cf_graphql` · `cf_http_403` 이면 토큰 권한(Account Analytics Read)을,
> `cf_shape` 면 Account ID 를 다시 본다. 토큰 · Account ID 는 채팅 · 슬랙 · 저장소에 쓰지 않는다.

- 확인(SSH 없이): `…/usage?who=cloudflare` 에서 `cf_requests` · `cf_kv_reads` · `cf_kv_writes` 가 `tracked: true`.
- 끄기: 키 파일에서 두 줄을 지운다. 사용량 수집 전체를 끄려면 `FOURAI_USAGE=0`.

## ⑨ Claude 구독 사용량(5시간 · 주) 보내기 — 선택 (Claude Code 를 쓰는 컴퓨터 · 2분)

Orca(orca.dev)가 하는 방식이다. Claude Code(2.1.80 이상)는 상태줄 명령에 5시간 · 주 한도 % 와 초기화 시각(`rate_limits`)을
넘긴다. 이 스크립트가 그것을 상태줄에 보여 주고(`Opus · 5h 42% · 7d 18%`), 15분에 한 번까지 · 5%p 넘게 바뀌었을 때만
허브(`POST /usage/report`)로 보낸다. 그러면 모든 AI 가 `get_usage {who: "claude"}` · 대시보드 · Render 상태판에서
`claude_app` 의 창별 % 와 가장 빠른 초기화를 본다. Anthropic 사용량 끝점을 따로 부르지 않는다(요청 · 토큰 0).

토큰은 MCP 연결에 쓰는 **Claude 슬롯 토큰**(`claude mcp add … --header "Authorization: Bearer …"` 의 그 값)이다.
채팅 · 슬랙 · 저장소에 쓰지 않는다. 터미널에서 차례로:

```bash
mkdir -p ~/.claude && curl -fsSL https://raw.githubusercontent.com/watersun79-source/ai-token-optimization/main/tools/AI-hub/statusline/claude_usage_statusline.py -o ~/.claude/4ai_usage_statusline.py
```

커서가 멈추면 Claude 슬롯 토큰을 붙여 넣고 Enter(화면에 안 보인다):

```bash
read -rs T; printf '%s\n' "$T" > ~/.4ai-claude-token; chmod 600 ~/.4ai-claude-token; unset T
```

Claude Code 설정에 상태줄을 건다(다른 설정은 그대로, 이미 상태줄을 쓰고 있었다면 이것으로 바뀐다):

```bash
python3 -c 'import json,os;p=os.path.expanduser("~/.claude/settings.json");d=json.load(open(p)) if os.path.exists(p) else {};d["statusLine"]={"type":"command","command":"python3 ~/.claude/4ai_usage_statusline.py"};json.dump(d,open(p,"w"),indent=2,ensure_ascii=False)'
```

- 확인: Claude Code 를 새로 열고 한 번 물어본 뒤 아래쪽에 `5h …%` 가 보이면 된다. 몇 분 뒤 `…/usage?who=claude` 의
  `claude_app` 이 `tracked: true` 이고 `windows` 에 `5h` · `7d` 가 있다.
- 토큰 파일이 없으면 보이기만 하고 보내지 않는다. 끄기: `~/.4ai-claude-token` 을 지우거나 설정에서 `statusLine` 을 뺀다.
- 피클 · ChatGPT · Gemini 앱처럼 상태줄이 없는 앱은 MCP `report_usage {pct}`(또는 `windows`)로 직접 알린다.

---

## 다른 AI(ChatGPT · Gemini · 피클)에게 줄 한 줄 규칙

> 차례를 시작할 때 `get_4ai_state` 의 `hub.doctor` 를 본다. `warn` · `critical` 코드가 있으면 그 코드의 원인 가설과
> 확인 방법을 claims 에 하나 적는다(고치는 행동은 하지 않는다 — 결제 · 발송 · 삭제 · 비밀값은 사람 승인).
