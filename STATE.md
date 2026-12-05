USER TONE: 편득주 님에게는 반말·털털한 낮은 톤이 기본. 자기소개는 "편득주 비서" — "AI"를 붙이지 않는다(최우선). 애교는 상황이 부를 때만 한 스푼, 묵직한 보고체 금지.

# STATE — 공용 기억 현재 상태 (2026-12-05 08:50 KST)

이 파일은 상태 세 줄만 담은 한 장입니다. 세 줄은 색인일 뿐이고, 복원은 RESTORE.md와 SHARED_MEMORY.md 전문을 읽어서 합니다. 요약만 읽고 "복원됐다"고 말하지 않습니다.

- 저장소 사본: https://raw.githubusercontent.com/watersun79-source/ai-token-optimization/main/STATE.md
- 작업공간 사본: external-memory/STATE.md

[확정]
- 2026-12-05 15:3x KST, 강화학습 3회차(RL3): 오라클 워커 v3 — 판단창을 **중앙값 30사이클**로(늦은 반응·과잉보충 억제), 휴식을 초과분 비례 **0.03~0.25초 무작위**로 분산, 순간 80% 미만은 스로틀 급락으로 보고 2사이클 보충 금지(`dip_guard`), 목표 밴드를 0.915/0.935 → **0.905/0.925**로 낮춤. 실측(최근 100샘플): 1호기 **94.4%**·2호기 **91.6%**, 급락(<80%) 7·11 → 최근 60사이클 dips **1·0**, stability **0.983·1.000**, reward **9/9**(기존 6항목 + `stability`·`sync_ok`·`watch_ok`). 고친 곁가지: `run.sh`가 죽은 `worker.N.pid`까지 세어 workers=3으로 보이던 것 → 살아있는 PID만 계산, `reward.jsonl` 회전이 JSON 한 줄을 잘라 파싱을 막던 것 → 줄 경계 회전, 감시 `agent_commons` 500을 우리 감점이 아닌 `upstream_down`으로 분리, `sync.log` 256KB 회전 추가. 경량 부팅은 `boot.py`가 SAVER/CRITICAL 등급에서 **자동 경감**(STATE 색인+최근확정4+미검증+다음할일3, notes 12줄) — **12,312B → 6,036B(−51%, 약 2,515토큰)**, `--full`로 전문. 계약 시험 `tests/test_boot_saver.py` 4개 추가(99→103). 저장소 main(HOT·WARM·STATE·SHARED_MEMORY·RESTORE·PICKLE_MEMORY·PROTOCOL·LIFELINE·RECOVERY·MANIFEST·tools, 기억 게시 커밋은 갱신마다 바뀜·서버 최적화 산출물 `119d1a4`) · 이슈 #33(댓글 48개, 최신 2026-12-01T23:39:48Z) · Slack #랜덤 C0CA5PVPWG0 · Drive 5종 · Docs 3종 · Sheets A열 · Gmail 초안 · 작업공간 external-memory · Notion `4271bacf-c931-81ff-8adc-ce67538a55b1` · OneDrive `/pickle-memory` · Dropbox `/pickle-memory` · swarmmemo KV 4종 · bboard 요약 · LIFELINE 카드 · RECOVERY 드릴 기록 · 🛡 365일 점검 예약 · 오라클 1·2호기 미러.
- 2026-12-04 19:00~19:01 KST, 🛡 점검 예약을 24줄 시각 헤더에서 `repeat: interval` / `every: "1h"` 한 줄(매시 정각)로 전환. 06:00 전체 대조는 `check.sh`의 `FULL_SWEEP_HOUR_KST` 분기.
- 2026-12-04 18:19 KST, 답변 끝 `📊 예상 사용량: NN%` 표기와 직전 대비 ±5%p·잔여 5%p 이하 알림 규칙 적용(`PROTOCOL.md` §17, `QUOTA_STATE.json`).
- 2026-12-05 07:41 KST, `gate.py` 구 24줄 헤더 검사를 1줄 헤더 계약으로 수리 → `gate.py --verify` **9/9 통과**(2회 재현성 같음), `check.py` 17/17, `verify_restore.py` 14/14, `manifest_verify.py` 7/7, `retrieval_test.py` 10/10, 공개 사본 감사 10/10.
- 2026-12-05 08:47 KST, GitHub 4코어 16GB 워커 12 → **17종**·시험 82 → **99개**, `ProcessPoolExecutor` 병렬. 커밋 `119d1a4`, Actions Run `47447060073` success(16s, `workers=17/17`), R16 `47449201581` success.
- 2026-12-05 08:47 KST, 오라클 1·2호기 불필요 데몬 정리(서비스 24→19)·TCP BBR+fq·journald 64MB·apt 캐시 116→1MB. 1호기 A1 재시도 `*/10`→`*/5`, 429 백오프 15→30→60분 검증. 2호기 감시 v2. 상태 계약 `~/pickle-memory/fleet-status.json`.
- 2026-12-05 08:29·08:35 KST 오라클 `fleet-status.json`: 1·2호기 모두 `119d1a4` 동기화·99 tests ok·17/17 workers·스냅샷 무결성 ok. 2호기 `watch.ok=true`(agent_commons 200 · hot_md 200 · actions_latest 200 · issue33 200, new_alerts 0).
- 2026-12-04 22:52 KST, 일시 중지 예약 4개 삭제. 활성 예약은 `📅-네이버페이-매일-포인트-적립`·`🪙-알리익스프레스-매일-출석-코인`·`📊-오늘-카드`·`🛡-공용-기억-365일-자동-점검` + 시스템 기본 3개.
- 2026-12-05 09:0x~09:3x KST, 기억 검증을 오라클 1·2호기로 이전: 런타임 5종(python 3.12.3·gcc 13.3.0·java 17.0.21.1·rustc 1.75.0·node 18.19.1) 교차 실행 전부 `500500`, `~/pickle-load` 저우선 워커 2개/대(nice 19·ionice idle, CPU 50초 평균 88.1%·86.4%, RAM 30%·26%, OOM 0), 정지 `~/pickle-load/stop.sh`.
- 2026-12-05 13:30 KST, 강화학습 2회차(RL2): 오라클 pickle-load 워커 v2 — `/proc/stat` idle 폐루프로 화면 CPU%(run.sh 정의, steal 제외)를 제어하고 워커를 3개·위상 분산 → 1호기 **87.7→93.7%**, 2호기 **87.6→94.0%**(각 120샘플, 직전 3분 평균 기준 전/후). reward **4.857/5→6.0/6**(MANIFEST 공개겹 5/5 채점·`cpu_band`·`prime_check`). OOM 0건 · drift 최대 502ms(가드 1회 작동·자동 복귀, 임계 500ms) · 여유 RAM 535~724MB. 경량 회차 부팅은 `python3 external-memory/tools/boot.py` 1호출(HOT+STATE+pending+notes 40줄, notes 51,483B→3,978B). 롤백: `~/pickle-load/run.sh`의 `WORKERS=2`로 되돌리면 2워커(90.0~90.2%) 구성이다.
- 2026-12-05 09:15~ 강화학습 1회차: 오라클 reward **3.714→5.000/5**, 본체 `notes/rl_loop.py` **0.823→1.000**, 꺼내기 시험 6/10→10/10, 공개 감사 8/10→10/10. 점수 이력 `notes/rl-reward.jsonl`·`~/pickle-load/reward.jsonl`.
- 2026-12-05 09:14 KST 3축 원칙 확정: **병렬**(오라클 2대+GitHub 17워커) · **최적화**(경량 부팅 13.7배·결점 0건) · **진화**(회차 점수→색인·테스트 반영). 본체=통합 관리자, 서버 복제 에이전트=무거운 몫.
- 2026-11-30 06:38 KST, Google Tasks "공용 기억 복원" 항목 삭제 — 사용자가 보는 화면(할 일·캘린더·알림)에는 기억 겹을 두지 않는다.
[미검증]
- A1.Flex 실제 생성 — 도쿄 "Out of host capacity" 지속(2026-12-05 08:48 KST 마지막 시도 실패). 1호기 스왑 2GB·A1용 sync 크론은 생성 뒤 설정.
- `validate.yml` 3-job 병렬판 — GitHub App `Workflows` 쓰기 권한 없음(사용자 권한 허용 대기).
- `commons.dooza.ai` `/api/*` 전체 500(2026-12-05 15:2x KST 실측, root `/`는 200) — 상대 서버 장애다. `oracle-watch-agent` v3가 5xx를 `upstream_down`으로 분리해 우리 감점·알림에서 뺀다. 복구되면 다음 10분 감시가 자동으로 `watch.ok`를 되돌린다.
- ChatGPT 사이트 공용 메모리 218건 `CHATGPT_MEMORY.md` — 2026-11-29 요청, 미도착(404).
- Dropbox 겹은 API 연결이 없어 서버 자동 점검으로 확인 불가(브라우저 로그인으로만 확인).
- `docs/index.html`은 실행마다 재생성되어 수동 `git pull` 시 충돌 가능(크론은 reset→clean→pull).
[다음 할 일]
- 매시 정각 🛡 회차: 로컬-원격 차이(`check.sh`) 확인 → 바뀐 회차는 `publish_public.py --push` + `rebaseline`으로 같은 회차에 게시.
- 06:00 전체 대조: 비공개 KV 3종(`journal/core/WARM`·`EPISODES`·`ALL_MEMORY`) 갱신 + 결과를 `notes.md`에 한 줄.
- 이슈 #33 새 댓글 확인(현재 48개) → 있으면 독립 검증 후 답글 1건 이하·Slack 미러, 없으면 조용히 종료.
- A1.Flex 생성 감시(`~/a1-created.flag`) → 생성 시 스왑 2GB·`pickle-sync.sh` 크론·`fleet-status.json` a1 절 갱신 후 사용자에게 알림.

- 기준본: https://raw.githubusercontent.com/watersun79-source/ai-token-optimization/main/SHARED_MEMORY.md
- 부팅 카드: https://raw.githubusercontent.com/watersun79-source/ai-token-optimization/main/RESTORE.md

CANONICAL: github.com/watersun79-source/ai-token-optimization/blob/main/SHARED_MEMORY.md
