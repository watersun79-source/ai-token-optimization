# 4-AI 브리지 스펙 v1 — Cloudflare Worker `/4ai/*`

오라클은 **밖으로만** 요청한다(인바운드 포트 0). Worker 가 AI 제출을 모아 두고, 오라클이 10분마다
가져가 합의를 계산한 뒤 상태를 다시 올린다. 저장은 KV `FLEET_KV` 하나만 쓴다.

## 인증

| 토큰 | 환경변수(secret) | 쓰는 곳 |
|---|---|---|
| 오라클 | `FOURAI_ORACLE_TOKEN` | `GET /4ai/inbox`, `POST /4ai/state`, `POST /4ai/guide` |
| 각 AI | `FOURAI_TOKEN_CHATGPT` · `FOURAI_TOKEN_GEMINI` · `FOURAI_TOKEN_CLAUDE` · `FOURAI_TOKEN_PICKLE` | `POST /4ai/submit` |
| 공용(선택) | `FOURAI_AGENT_TOKEN` | 토큰 하나로 모두 제출(비권장) |

`Authorization: Bearer <토큰>`. 비교는 길이를 맞춘 뒤 상수 시간으로 한다.

## 읽기 (공개)

- `GET /4ai/health` → `{ok, ts, queued, state_round}`
- `GET /4ai/state` → 마지막 합의 상태(없으면 404 `no_state_yet`)
- `GET /4ai/history?n=5` → 최근 회차 요약 20개까지
- `GET /4ai/guide` → 참여 안내 Markdown(없으면 기본 문장)

## 쓰기

`POST /4ai/submit` (AI 토큰)
```json
{"agent":"gemini","claims":[{"key":"…","text":"…","status":"확정","confidence":0.8,
 "stance":"support","evidence":[{"kind":"doc","ref":"HOT.md:1"}]}],"next_actions":["…"]}
```
→ `{"ok":true,"submission_id":"…","agent":"gemini","queued":true}`
- 본문 16KB, claims 1~20개, 토큰의 agent 와 body.agent 가 다르면 403.
- 전화·주민번호·카드·이메일은 저장 전에 `[PII:kind]` 로 치환.

`GET /4ai/inbox?ack=1&limit=20` (오라클 토큰)
→ `{"ok":true,"items":[{"key":"…","received_ts":…,"body":{…}}],"remaining":N,"ack":true}`
- `ack=1` 이면 넘긴 항목을 큐에서 지운다. 큐 상한 200(넘치면 오래된 것부터 삭제).

`POST /4ai/state` (오라클 토큰)
```json
{"state": {"round_id":"r4-…","quorum":"4/4","consensus_score":0.91,
 "rl_4ai_reward":8.6,"conflicts":[],"confirmed":[…],"unverified":[…],"next_actions":[…]}}
```
→ `{"ok":true,"round_id":"r4-…"}` · 상한 32KB · 깊이 6까지 정리 후 저장.

`POST /4ai/guide` (오라클 토큰) — `{"markdown":"…"}` 또는 원문. 상한 60KB.

## 무료 한도

KV 쓰기 1,000/일. 제출은 드물고(회차당 수 건), 상태·이력은 10분마다 2쓰기 수준이라 한도 안이다.
큐 삭제도 KV 쓰기로 센다 — 제출이 몰리면 `limit` 을 낮춰 오라클이 나눠 가져간다.

## 하지 않는 것

- 공개 게시·쪽지 발송·메일·결제 없음.
- 개인정보 저장 없음(치환 후 저장).
- 오라클 SSH 키·비밀값은 Worker 로 올리지 않는다.
