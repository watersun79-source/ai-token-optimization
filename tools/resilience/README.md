# 꼬임 방지 · 자동 복구 · 백업 기반 (`tools/resilience`)

목표: AI 여럿이 같은 기억을 쓰고 지휘자가 바뀌어도 **꼬이지 않고**, 문제가 생기면 **스스로 고치고**,
**여러 곳이 동시에 멈춰도** 이상 없이 이어 간다. 표준 라이브러리만 쓰므로 오라클 1GB 호기에서 그대로 돈다.

> 상태: 기반 모듈과 시험(52개). 한도 장부의 429 쉼(cooldown)은 허브에 연결했다 — gemini_worker 와
> run_pipeline(`tools/4ai-hub/four_ai_hub/ledger.py`). Neon 지휘봉(`neon.py`)은 허브의 지휘 임대
> (`tools/4ai-hub/four_ai_hub/lease.py`)에 연결했다 — 키 파일에 `NEON_DATABASE_URL` 이 들어가면 켜진다.
> 나머지는 아래 "남은 일".

## 꼬임 방지 규칙 7개

| 규칙 | 막는 사고 | 모듈 |
|---|---|---|
| 지휘봉은 하나. 만료 시각과 번호(term)가 붙는다 | 두 AI 가 동시에 지휘 | `baton.acquire` |
| 옛 번호로 온 지시는 거절 | 물러난 지휘자가 늦게 보낸 지시 | `baton.fence_ok` |
| 일은 잠그고 가져간다. 잠금이 만료되면 다른 AI 가 이어받는다 | 같은 일 중복, 멈춘 일 | `tasks.claim` |
| 끝내기·실패 기록은 지금 주인만 | 늦게 끝난 옛 주인이 결과를 덮어씀 | `tasks.complete` · `tasks.fail` |
| 모든 일·기록에 고유 번호. 같은 번호는 한 번만 | 재시도로 두 번 반영 | `tasks.enqueue` · `outbox.append` |
| 부르기 전에 한도부터 잡는다 | 무료 한도 초과, 동시 호출로 한도 넘김 | `quota.use` |
| 목록에 없는 행동은 사람 승인 | AI 가 위험한 일을 혼자 실행 | `playbook.safety_class` |

모든 '읽고 → 고치고 → 쓰기'는 `store.tx()` 안에서 쓰기 잠금을 먼저 잡는다. 지휘봉은 반드시
한 곳에서 원자적으로 바뀌는 저장소(Neon 또는 한 호기의 SQLite)에 둔다. **Cloudflare KV 에는 두지 않는다**
(바뀐 값이 퍼지는 데 수십 초가 걸려 두 AI 가 동시에 잡을 수 있다).

## 1곳 · 2곳 · 3곳이 멈췄을 때 (`failover.plan`)

| 멈춘 곳 | 허브 본체 | 정문 | 기록 | 모드 |
|---|---|---|---|---|
| 없음 | h1 | worker | neon | normal |
| h1 | h2 | worker | neon | degraded |
| neon | h1 | worker | h1 로컬 outbox → 복구 뒤 몰아서 반영 | degraded (지휘자 교체 멈춤) |
| h1 + worker | h2 | h2 직접 | neon | degraded |
| h1 + h2 + worker | GitHub Actions | 없음 | neon | minimal (읽기·검증·기록만) |
| 전부 | 없음 | 없음 | 없음 | manual — 어느 AI 든 RESTORE.md·LIFELINE.md 로 다시 시작 |

시험이 5곳의 32가지 조합을 모두 돌려 다음을 확인한다: 허브는 언제나 한 곳 이하, 1호기가 살아 있으면
2호기는 허브를 맡지 않음, 지휘자 교체는 neon 이 살아 있을 때만, 허브가 있으면 기록할 곳도 있음.

## 문제가 생기면 (`playbook`)

1. 오류 문장에서 시각·번호·해시를 지운 **증상 지문**을 만든다.
2. 같은 지문의 **믿을 만한 해결책**(성공 ≥ 1, 성공 > 실패, 실패 < 2)이 있으면 AI 없이 그대로 쓴다(토큰 0).
3. 없으면 사다리를 오른다: 작은 무료 모델 → 다른 AI → Claude → 사람. 한도가 남은 칸만 오른다.
4. 결과를 기록한다. 계속 실패하는 해결책은 빠지고, 새로 성공한 해결책으로 바뀐다.

## 서로 돕기 (`tasks.ask_help` · `tasks.ask_verify`)

- 막힌 AI 는 도움 요청을 올린다. **같은 증상이면 요청은 하나만** 생긴다(여러 AI 가 같은 문제에 부딪혀도 겹치지 않음).
- 이미 기록된 해결책이 있으면 요청을 올리지 않고 그 해결책을 바로 돌려준다(토큰 0).
- 도움 요청(help)과 검증 요청(verify)은 **올린 AI 가 직접 가져갈 수 없다** — 다른 AI 가 돕고, 다른 AI 가 검증한다.
- 해결한 AI 가 `playbook.record` 로 남기면 모든 AI 가 같은 해결책을 공유한다.

## 토큰·사용량 아끼기

| 장치 | 아끼는 것 |
|---|---|
| `cache` 답 저장소 | 같은 질문(모델 + 공백 정리한 질문)은 다시 묻지 않는다. 한 AI 가 받은 답을 다른 AI 도 쓴다. `saved_calls` 로 아낀 호출 수를 센다 |
| `playbook` 해결책 기록 | 한 번 고친 문제는 AI 없이 고친다 |
| `quota` 한도 장부 | 부르기 전에 자리를 잡고, 자리가 없으면 다음 AI 로. `record` 로 실제 사용량도 적는다. 제공자 429 는 `mark_limited` — 하루 한도면 초기화까지, 분당이면 알려 준 초, 모르면 2·4·8분 쉰다 |
| 사다리 순서 | 싼 칸(기록 → 작은 무료 모델)부터, 귀한 칸(Claude)은 마지막 |

호출 횟수로 한도가 정해진 무료 모델은 **작은 일 여러 개를 한 번에 묶어** 보내는 것이 가장 크게 아낀다
(요약 10건 → 호출 1번).

## 백업 (`backup`)

- 정본 지문(sha256)으로 모든 사본을 대조한다. 멀쩡한 사본이 2곳 미만인 파일은 `at_risk` 로 알린다.
- 되살릴 때는 정본 지문과 같은 사본만 쓴다. 지문까지 잃었으면 **2곳 이상이 같고 다른 내용보다 많을 때만**
  다수결로 고른다. 동점이거나 1곳뿐이면 멈추고 사람에게 넘긴다.

## 쓰는 법

```bash
python3 tools/resilience/res.py status --health '{"h1":120,"h2":90,"worker":30,"neon":60,"github":10}'
```

```bash
python3 tools/resilience/res.py baton acquire --agent pickle --ttl 3600
```

```bash
python3 tools/resilience/res.py quota use gemini_flash_lite
```

저장소 위치는 `--db` 또는 `RESILIENCE_DB`, 없으면 `~/.resilience/state.db`.
한도 수치는 `quotas.json` 에 있다(보고된 무료 한도보다 약 10% 낮게). 계정 화면과 다르면 그 파일만 고친다.

## 남은 일

1. 허브의 회차·제출 전에 `baton.fence_ok` 연결(429 쉼 · 사용량 기록은 연결됨: `four_ai_hub/ledger.py`)
2. ~~Neon 지휘봉~~ 됨: `neon.py` — 표준 라이브러리 HTTPS(SQL-over-HTTP, 공식 드라이버
   `@neondatabase/serverless` 1.2.2 의 형식), 지휘봉 획득은 한 문장 원자 upsert(`ON CONFLICT … WHERE …
   RETURNING`). 연결 문자열은 헤더로만 보내고 오류에 넣지 않는다. 만료 1시간 · 남은 30분 미만일 때만 갱신
   (월 약 30 CU-시간 추정, 장부 `neon_cu_hours` 에 적는다). 나머지 표(작업 · 기록)의 Neon 이전은 아직.
3. 1분 생존 점검 → `failover.plan` → 모드 전환을 크론에 연결(서버 쪽)
4. 해결 사다리의 AI 칸 호출과 Slack 승인 연결
5. 기억 사본 대조 — GitHub main · 1호기 · 2호기 사본은 허브 의사(`tools/4ai-hub/four_ai_hub/doctor.py`)가
   30분마다 대조한다(HEAD · 기억 지문 · 커밋 안 된 수정). Drive 사본은 아직.

## 시험

```bash
python3 -m unittest tests.test_resilience -v
```
