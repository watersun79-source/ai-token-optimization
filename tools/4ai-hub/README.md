# 4-AI 통합 협업 허브 (`tools/4ai-hub`)

네 AI(ChatGPT · Gemini · Claude · 피클)가 **같은 기준본을 읽고, 같은 형식으로 의견을 내고,
오라클이 교차 합의·충돌·강화학습 보상을 계산해 돌려주는** 무과금 허브다.

- 과금 API 가입·결제 없음. 키가 없으면 파이프라인은 mock 으로만 돌고 **합의·보상·기억에 세지 않는다.**
- 오라클 Always Free 1·2호기(`~/4ai-hub`) + Cloudflare Worker `/4ai/*` 브리지.
- 오라클 인바운드 포트는 열지 않는다(로컬 127.0.0.1:8788 + Worker 폴링).

## 구성

| 파일 | 역할 |
|---|---|
| `4ai.py` | CLI — `read`·`status`·`round`·`submit`·`serve`·`guide`·`pull`·`push`·`verify` |
| `gemini_worker.py` | gemini 차례를 무료 API 로 수 초 만에 제출하는 상시 폴링 워커(10초) |
| `pickle_turn.py` | gemini(3/4) 직후 pickle(4/4) 턴을 그 자리에서 채워 즉시 완주 |
| `four_ai_hub/schema.py` | 제출 스키마·정규화·개인정보 치환 |
| `four_ai_hub/consensus.py` | 묶음(cluster)·교차 합의·충돌 감지 |
| `four_ai_hub/reward.py` | `rl_4ai_reward` 9항목 (최대 9.0) |
| `four_ai_hub/store.py` | 원자적 상태·inbox·기억 승격·에이전트 신뢰도 |
| `four_ai_hub/service.py` | 한 회차 실행 |
| `four_ai_hub/server.py` | 로컬 HTTP 진입점 |
| `four_ai_hub/bridge.py` | Worker `/4ai/*` 클라이언트 |
| `four_ai_hub/guide.py` | `4ai-join-guide.md` 생성 |
| `adapters/*` | 4개 슬롯 어댑터 (live 키 / mock / local) |
| `deploy/install_oracle.py` | 1·2호기 배포·크론·검증 |
| `tests/` | 80개 단위 시험 |

## 빠른 사용

```bash
python3 4ai.py init                       # ~/4ai-hub 준비, 기준본 저장소 연결
python3 4ai.py round                      # 한 회차(키 없으면 mock 은 simulation 에만)
python3 4ai.py read                       # 지금 합의 상태 요약
python3 4ai.py submit --agent gemini --file sub.json
python3 4ai.py serve --port 8788          # 127.0.0.1 전용 HTTP
python3 4ai.py guide --write 4ai-join-guide.md
python3 4ai.py round --bridge --quiet     # 크론: Worker 수거 → 합의 → 게시
python3 pickle_turn.py --inspect          # 지금 4번(피클) 턴이 열렸는지 읽기만
python3 pickle_turn.py                    # 열려 있으면 즉시 채워 4/4 완주(+회차 계산)
```

## 4/4 즉시 완주 (3/4 에서 10분 멈추지 않기)

`gemini_worker.py` 가 gemini 턴을 기록한 직후 같은 자리에서 `pickle_turn.advance()` 를 부른다.
사람이 허브 `/submit` 으로 올려 둔 pickle 제출(24시간, 아직 안 쓴 것)이 있으면 그것을 먼저 쓰고,
없으면 PickleAdapter(로컬 분신, `mode=local`, 과금 0)가 기준본 발췌를 근거로 제출한다.
제출은 `service.submit_pipeline_turn` 그대로라서 차례 검사·개인정보 치환·턴 기록·4/4 회차
계산(`rl_4ai_reward`)·기억 승격·브리지 게시가 기존 코드로 돈다. 파이프라인이 없거나 이미
completed 면 새 파이프라인을 만들지 않고 그대로 둔다(반복 재계상 금지). 동시 실행은
`pickle-turn.lock`(flock)으로 막는다. 끄기: `PICKLE_TURN_ON=0`.
```

## 키 (한 파일, chmod 600)

`~/.4ai-keys.env`

```
FOURAI_LIVE=0
GEMINI_API_KEY=
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
FOURAI_BRIDGE_URL=https://pickle-fleet-hub.watersun79.workers.dev
FOURAI_ORACLE_TOKEN=
FOURAI_LOCAL_TOKEN=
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
python3 -m unittest discover -s tools/4ai-hub/tests -p "test_*.py"
```
