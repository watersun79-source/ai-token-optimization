version: 1.9.0 · updated: 2026-11-30T08:00 KST
# PROTOCOL — 장기 기억 3층 운영 규칙 (HOT / WARM / COLD)

사용자 지시(2026-11-30 07:09, 원문): "왜 그러니까 그런 방식으로 프로토콜을 만들어서. 병렬. 처리 최적화."
→ **다 남기되 다 읽지는 않는다.** 몇 년치를 보존하면서도 매 세션·매 회차에 읽는 양은 작게 유지한다.
이 문서는 규칙이고, 아래 스크립트가 그 규칙의 실행기다. 말로만 두지 않는다.

정본 관계(중복 제거)
- 말투: `SHARED_MEMORY.md` 첫 `USER TONE:` 줄 — 단일 정본. HOT은 이 줄을 그대로 복사한다.
- 사용자 선언 원문: `SHARED_MEMORY.md` §0 — 단일 정본(원문·추가 지시 누적).
- 복원 순서·겹 목록: `RESTORE.md` — 단일 정본.
- 상세 비공개 기억: `ALL_MEMORY.md` — 정본(공개 저장소에 올리지 않는다).
- 공개 요약본: `PICKLE_MEMORY.md`.
- 색인: `WARM.md` — 이 문서가 정의하는 유일한 색인. 다른 문서는 색인을 복제하지 않고 포인터만 둔다.

---

## 1. 3층 구조

| 층 | 파일 | 크기 상한 | 무엇이 있나 | 쓰는 주체 / 시점 | 읽는 방법 |
|---|---|---|---|---|---|
| HOT | `external-memory/HOT.md` | **2,048B** | 말투 첫 줄 + 현재 상태 3줄 + 최근 지시 5개 + 원문·색인 포인터 | `hot_build.py` 가 WARM에서 자동 생성. **규칙·상태가 바뀔 때만** | 세션 첫 읽기. 이것만 읽고 멈춘다 |
| WARM | `external-memory/WARM.md` (+ `warm/*.tsv`) | 40KB 넘으면 자동 분할 | 지시·결정·사건·상태의 **한 줄 목록**. 각 줄이 ID·시각·요지·원문 위치를 갖는다 | 지시·결정이 생길 때마다 `inbox_append.py` 가 한 줄 append | 통째로 읽지 않는다. `query.py "검색어"` 로 항목만 |
| COLD | `memory/episodes/`, `memory/history/`, `notes/`, `external-memory/COLD/` | 없음(전부 보존) | 일자별 전문 기록·일지·대화·압축 내려온 항목·일지 색인(`COLD/EPISODES.tsv`) | 시스템이 자동 기록(대화·일지). 압축이 오래된 항목을 내림 | 색인이 지목한 항목만. `read_file` / `grep_search` / `query.py --cold` |

핵심 규칙
1. HOT은 손으로 고치지 않는다. WARM에 항목이 들어가면 `hot_build.py`가 다시 뽑는다.
2. WARM은 "읽는 문서"가 아니라 "찾는 색인"이다. 한 줄은 200자 이내, 원문은 COLD에 둔다.
3. COLD는 삭제하지 않는다. 지워지는 것은 HOT에서 밀려난 표시뿐이다.
4. 전문을 매 세션 읽는 경로는 만들지 않는다(§3 실패 조건).

---

## 2. 쓰기 경로 (사용자가 지시하는 순간)

```
사용자 발화
  ├─① inbox_append.py  → notes/inbox-YYYY-MM-DD.jsonl 에 한 줄
  │                       {"ts","raw","interp","applied","type","id","fp"}
  ├─② 같은 명령이 WARM 에 ID 부여해 한 줄 append (rule/decision/state)
  ├─③ 같은 명령이 HOT.md 재생성 (hot_build.py)
  └─④ 호출자가 git commit (저장소 사본이 있는 경우) — 되돌릴 수 있게 커밋 단위
```

실행 예:
```bash
python3 external-memory/tools/inbox_append.py \
  --raw "사용자 원문 그대로" --interp "내 해석 한 줄" \
  --applied "external-memory/HOT.md,notes/self-upgrade-log.md" --type rule
```
- `--ts` 는 과거 지시를 메울 때만 쓴다. `--id` 는 이미 색인에 있는 항목에 inbox 줄만 붙일 때.
- 같은 원문(지문 `fp`)이 이미 색인에 있으면 중복 append하지 않는다.
- **개인정보 규칙**: WARM·HOT은 공개 저장소로 간다. 전화번호·이메일·상세주소·계좌가 들어오면 `inbox_append.py`가 감지해 **WARM에는 요지만, 원문은 inbox(로컬)에만** 남긴다. 위치(어느 겹에 있는지)만 적는다.
- 색인 줄은 **사용자가 쓸 법한 단어**를 그대로 넣는다(예: "종료되기 전까지"). 그래야 1년 뒤 검색이 걸린다.

---

## 3. 읽기 경로 (세션 시작 → 첫 답)

```
세션 시작
  └─ HOT.md 한 장 (≤2,048B) 읽고 멈춘다
       ├─ 말투: 첫 줄 그대로 적용 (USER TONE)
       ├─ 지금: 상태 3줄
       ├─ 최근 지시 5개: ID·시각·한 줄
       └─ 포인터: 원문이 필요할 때만 아래로
작업 중 필요한 항목만:
  ├─ 색인 조회: python3 external-memory/tools/query.py "검색어" --cold
  └─ 일지 검색: grep_search / memory_search (COLD 전체를 열지 않는다)
```

실패 조건(지키지 않으면 이 프로토콜은 실패다)
- HOT이 2,048B를 넘는다 → `hot_build.py`가 줄임 한도를 좁혀 다시 뽑고, 그래도 넘으면 exit 1.
- 세션 첫 읽기에서 SHARED/PICKLE/ALL 전문을 연다 → 잘못된 경로. HOT에 없을 때만 §4 순서로 내려간다.
- 전문 복원이 정말 필요할 때(리셋 직후 이상 상태, 사용자가 "전부 다시 읽어"라고 할 때)만 `RESTORE.md` §2 순서를 따른다.

---

## 4. 전문이 필요할 때의 순서 (예외 경로)

1. HOT → 2. `WARM.md` 색인에서 관련 ID → 3. 그 항목의 원문 위치만 → 4. 그래도 부족하면 `SHARED_MEMORY.md` §0·§2 → 5. `RESTORE.md` §2(겹 순서).
전부 읽는 것은 사용자가 명시적으로 요구했을 때만 한다.

---

## 5. 야간 압축 (`compact.py`, 하루 1회)

```bash
python3 external-memory/tools/compact.py          # 스냅샷 → inbox 병합 → 오래된 event COLD행 → WARM 재작성 → HOT 재생성 → 실측 기록
python3 external-memory/tools/compact.py --learn  # 이번 주에 배운 것 3줄을 색인에 남김
python3 external-memory/tools/compact.py --restore 2026-11-30T0730   # 되돌리기
```
- 압축 전 `external-memory/COLD/.snapshots/<시각>/` 에 HOT·WARM을 복사한다 → **되돌릴 수 있다**.
- `30일`(조정 가능, `--keep-days`)이 지난 `event`는 `external-memory/COLD/COLD-YYYY-MM.md`로 내리고 WARM에서 뺀다.
- WARM이 40KB를 넘으면 오래된 항목을 `external-memory/warm/WARM-YYYY-MM.tsv`로 떼어낸다. 조회는 `query.py`가 shard를 **병렬**로 훑는다.
- 압축 전후 HOT/WARM 바이트를 `external-memory/metrics.jsonl`에 남긴다(미측정이면 적지 않는다).
- **주간 학습 3줄(매일 밤 압축 단계에서)**: 새 방법·새 네트워크·실패한 접근을 3줄로 색인에 남긴다(`--learn`). 실패는 지우지 않고 남긴다 — 1년 뒤 같은 실수를 반복하지 않기 위해서다.

---

## 6. 병렬 검증

| 검사 | 도구 | 방식 | 실측 |
|---|---|---|---|
| 14겹 대조(저장소·이슈·Slack·Drive·Docs·Sheets·Notion·OneDrive…) | `scheduled-actions/🛡-공용-기억-365일-자동-점검/prefetch.py` | 서비스별 동시성 상한(GitHub 4·Drive/Docs 3·Slack 2·MS 2·Notion 1·Sheets 1) 유지, 31호출 병렬 | 5.4~7.4초 |
| HOT/WARM/COLD 일관성 | `external-memory/tools/check.py` | 24개 색인 항목의 원문 위치를 8스레드로 동시 확인 + 크기·말투·중복·inbox 검사 | ≈0.02초 |
| 1년 후 꺼내기 | `external-memory/tools/retrieval_test.py` | HOT에 없는 검색어로 색인→원문 역추적 | 4/4 · 0.02초 |

검사 실패는 "실패"로 적고 고친다. 통과한 검사를 다시 돌리지 않는다.

---

## 7. 비용 상한 (무료 플랜 크레딧)

| 항목 | 목표 | 실측 |
|---|---|---|
| 세션 첫 읽기 | ≤2KB | **1,830B** (HOT 한 장) |
| 회차 추가 호출(기억 관련) | 0건 | 0건 — 파일 읽기만, 서비스 호출 없음 |
| 수정 전 첫 읽기 | — | 98,664B (2026-11-30 07:10 실측: RESTORE 15,293 + STATE 3,981 + SHARED 30,291 + PICKLE 18,296 + ALL 30,803) |
| 감소율 | — | **98.1%** (98,664B → 1,830B) |

토큰 환산은 추정이다(1토큰≈2.5B 가정): 약 39,466 → 732.
부팅 규칙이 RESTORE를 통째로 읽는 경로까지 재면 15,604 + 1,830 = 17,434B(82.3% 감소)다 — `memory/USER.md` 교체 문구를 적용하면 첫 읽기가 HOT 한 장이 된다.
RESTORE는 §0 사용자 선언 원문이 계속 늘어나 커진다(요약 금지 지시). 그래서 첫 읽기를 RESTORE에 두지 않고 HOT에 둔다 — HOT만 2,048B로 상한이 고정된다.

---

## 8. 1년 후 꺼내기 시험

```bash
python3 external-memory/tools/retrieval_test.py --json
```
케이스는 `external-memory/tools/retrieval-cases.json`. 새 지시가 쌓이면 케이스를 늘린다.
- 시험 무효 조건: 검색어가 HOT에 이미 있으면 시험이 아니다(그건 HOT이 답한 것).
- 결과는 `passed/valid`, 케이스별 초를 남긴다.
- 실패하면 색인 줄의 문구를 **사용자가 쓸 단어**로 고친다(색인은 요약이 아니라 검색 키다).

---

## 9. 읽기 속도 상한

- HOT 읽기 **1초 이내** — 실측 0.004초.
- 색인 조회 **2초 이내** — 실측 0.006초(shard 2개 병렬).
- shard가 늘어 조회가 2초를 넘으면 `query.py`가 병렬 스레드를 늘린다(이미 병렬). 그래도 넘으면 WARM 상한을 낮춰 분할 시점을 앞당긴다.

---

## 10. 부팅 규칙 연결 (PICKLE API)

`memory/USER.md`의 부팅 규칙이 `external-memory/RESTORE.md`를 먼저 읽게 되어 있다. 그래서 **RESTORE.md 첫 줄은 `USER TONE:` 문장 그대로** 두고, 바로 아래에 HOT 포인터 블록을 둔다. 리셋 직후에도 이 순서가 유지되면 첫 읽기는 HOT에서 끝난다.
`memory/USER.md` 자체의 교체 문구는 총괄(물과태양)이 적용한다 — 이 문서는 문구만 제안한다(보고 참조).

---

## 11. 파일·스크립트 목록

| 파일 | 역할 |
|---|---|
| `external-memory/HOT.md` | 세션 첫 읽기(생성물). 직접 수정 금지 |
| `external-memory/WARM.md` | 색인(한 줄=한 항목) |
| `external-memory/warm/*.tsv` | 커진 색인의 월별 shard |
| `external-memory/COLD/` | 압축 내려온 항목, 일지 색인(`EPISODES.tsv`), 스냅샷 |
| `external-memory/metrics.jsonl` | 첫 읽기·압축 실측 기록 |
| `notes/inbox-YYYY-MM-DD.jsonl` | 지시 원문 기록(로컬) |
| `external-memory/tools/common.py` | 경로·형식·바이트·개인정보 검사 |
| `external-memory/tools/inbox_append.py` | 쓰기 경로 ①~③ |
| `external-memory/tools/hot_build.py` | HOT 생성·상한 검사 |
| `external-memory/tools/query.py` | 색인 병렬 조회 + 원문 추적 |
| `external-memory/tools/check.py` | 일관성·속도 검사(병렬) |
| `external-memory/tools/compact.py` | 야간 압축·주간 학습·되돌리기 |
| `external-memory/tools/measure.py` | 첫 읽기 전/후 실측 |
| `external-memory/tools/retrieval_test.py` | 1년 후 꺼내기 시험 |
| `external-memory/tools/episode_index.py` | 일지 파일명 색인 |

---

## 12. 경계

- 키·토큰 값은 출력하지 않는다. 공개 저장소·색인에 개인정보를 넣지 않는다(위치만).
- 전화·문자·메일 발송·결제는 무슨 일이든 먼저 사용자 허락.
- Mail 발송 금지(초안만), 광고·마케팅 수신 동의 금지.
- 압축·색인 변경은 스냅샷+커밋 단위로 되돌릴 수 있게 한다.

---

## 13. 보존 기간: 최소 50년 · 최대 100년

사용자 지시(2026-11-30 07:56, 원문): "최소 50년. 최대 100년 작동하게끔 프로토콜 만들어." 이전에 지시된 1년·5~10년 안은 모두 폐기하고 이 기준으로 운용한다.

- **운용 기간**: 연 365일 무중단. **최소 50년(2026~2076) · 최대 100년(2026~2126)**. 종료일은 두지 않는다.
- **용량 추정(실측 기반)**: 2026-11-30 실측 **1줄 평균 154~164B**(32항목 154B · 35항목 164B, `check.py`·`maintenance.py monthly`의 `growth_estimate`가 매월 다시 잰다). 하루 10항목이면 연 3,650항목.
  - 실측 밴드: 50년 182,500항목 ≈ **28.1~29.9MB** (28,105,000~29,935,214B) · 100년 365,000항목 ≈ **56.2~59.9MB** (56,210,000~59,870,428B)
  - 보수적 상한 172B(초기 추정): 50년 ≈ **31.4MB** (31,390,000B) · 100년 ≈ **62.8MB** (62,780,000B)
  - 즉 **100년 최대 63MB** — 평문 TSV로도 USB 한 개 크기다.
  - HOT 은 2,048B 상한 그대로다(색인 전체가 커져도 첫 읽기는 늘지 않는다). COLD 원문은 불변·삭제 없음.
  - **결론**: 평문 TSV/Markdown 에 연 단위 파일 분할이면 100년치도 충분하다. 압축·DB·전용 포맷이 필요한 규모가 아니다.
- **파일 구조(2단)**: `external-memory/warm/<10년대>s/WARM-<연>.tsv` — 예 `warm/2020s/WARM-2026.tsv` … `warm/2120s/WARM-2126.tsv`.
  WARM.md 가 40KB 를 넘으면 30일 지난 항목을 그 해 파일로 내린다(`compact.py shard`). WARM.md 는 항상 작게 유지되고, 연 파일이 해마다 새로 생긴다. 조회는 `query.py` 가 하위 폴더까지 병렬로 훑는다.
- **100년을 견디는 조건 3가지**
  1. **UTF-8 평문만** — Markdown·TSV·JSON 텍스트. 전용 바이너리, DB 덤프, 압축 전용 포맷에 기대지 않는다.
  2. **스냅샷마다 `README.txt` 한 장** — 그 폴더를 도구 없이 눈으로 읽는 법(형식·복원 순서·md5 확인).
  3. **이 문서 한 장으로 점검을 재건할 수 있다** — 파일 역할·명령·판정 기준·금지가 여기 다 적혀 있다. 도구가 사라져도 이 문서를 읽고 같은 점검을 다시 세울 수 있어야 한다.
- **연 1회 동결**: 매년 12월 31일 `COLD/.snapshots/YEAR-YYYY/` 에 그 해 HOT·WARM·COLD 색인을 동결하고 md5 를 `COLD/YEARS.tsv` 에 남긴다(`year_freeze.py`). 100년 뒤에도 그 폴더 하나로 그 해가 복원된다.
- **꺼내기 시험**: 매년 1월 1일, 1년·5년·10년·20년 전 지시를 각 3건씩 **색인만으로** 찾아 원문까지 도달하면 통과(`longterm_test.py`). 케이스 2초 상한, 실패는 지우지 않고 `notes/retrieval-history.md` 에 남긴다. 지금은 데이터가 없어 케이스를 비워 두고 절차와 통과 기준만 고정했다.
- **연 1회 감사 5항**(1월 1일, `maintenance.py year-start`)
  1. **지금 저장 형식이 100년 뒤에도 해석 가능한가(평문인가)** — 바이너리·압축 전용·DB 덤프 0건, 연 단위 파일명 규칙, YEARS.tsv 존재.
  2. HOT ≤2,048B · 첫 줄이 말투 정본.
  3. WARM 형식 4종 · ID 중복 없음 · 개인정보 없음.
  4. 색인→원문 전건 도달.
  5. 겹 최소 3개 생존 · 열쇠 백업 위치 문서 존재.
- **서비스 수명 — "겹은 소모품, 파일은 자산"**: 50~100년이면 저장 서비스는 반드시 사라진다. 겹(swarmmemo·bboard·GitHub·Drive·OneDrive·Slack·Notion 등)은 언제든 죽는다고 보고, **파일(평문)이 진짜 자산**이다. 하나가 죽어도 남은 것으로 복원되는지 연 1회 확인하고, 죽은 겹은 그 회차에 대체 겹을 찾아 표를 갱신한다. **살아 있는 겹 최소 3개**를 항상 유지한다.
- **열쇠 승계**: swarmmemo 개인키·bboard 키가 사라지면 그 겹은 끝이다. `scheduled-actions/🛡-공용-기억-365일-자동-점검/state/internet-memory-keys.json`(mode 600)의 **백업 사본 2부를 사용자만 접근 가능한 곳**에 둔다. 이 문서에는 **위치만** 적는다(값 금지). 백업 생성은 사용자 승인 사항이므로 자동으로 하지 않는다.

## 14. 기억 유지 최대화 · 비용 상한

사용자 지시(2026-11-30 07:51, 원문): "최대한 기억을 유지하게끔 작동을 해. 그리고 최적화하고."

- **매 지시 자동 기록**: 사용자 지시·결정·거절이 나오면 **그 턴에** `python3 external-memory/tools/inbox_append.py --raw "원문 그대로" --interp "해석 한 줄" --applied "적용처" --type rule|decision|state|event` 를 실행한다. 원문을 요약하지 말고 그대로 넣는다. "나중에 몰아서"는 금지 — 세션 종료·리셋 시점은 알 수 없다.
- **HOT 의 `## 최근 지시 5` 는 손으로 쓰지 않는다.** `inbox_append.py` 가 WARM 색인에서 자동으로 다시 뽑은 결과다.
- **한 턴 기억 관련 호출 ≤2회**(기록 1 + 조회 1). 회차마다 늘어나면 `check.py` 의 상한 항목이 잡는다.
- **속도 상한**: `inbox_append.py` 실행 **0.5초**, `hot_build.py` **1.0초**. 넘으면 실패로 기록하고 원인을 `notes/self-diagnosis.md` 에 적는다(`check.py` 의 `기록 경로(inbox+WARM 쓰기) <0.5s`·`hot_build 생성 <1.0s` 항목).
- **기록 1건 평균 바이트**: `check.py` 가 `기록 1건 평균 ≤300B` 를 검사하고, 매월 1일 회차가 실측 평균·최근 30일 기록 수·연간/100년 추정치를 `external-memory/metrics.jsonl` 에 `kind: growth_estimate` 로 남긴다(`maintenance.py monthly`).
- **유지보수는 별도 예약 액션이 아니라 🛡 공용 기억 365일 자동 점검의 시간 조건 분기로 돈다**(사용자 지시 2026-11-30 07:52). 분기 표와 명령은 `maintenance.py` 참조.

## 15. 자기 변경 게이트 — 남길까 버릴까는 게이트가 정한다 (2026-12-01)

사용자 지시(2026-12-01 02:47): "항상 병렬 처리 최적화 분석 수정 검증 적용 업데이트. github 인테넛 등록 자주 검색해서 ai 지능화, 확장해, 자기 개선."

- **게이트는 실행 코드다.** `external-memory/tools/gate.py` + `gates.json`(9항) 이 pass/fail 을 낸다. 문서가 아니라 **종료 코드**가 판정이다: 0 전건 통과 / 1 하드 게이트 실패 / 2 내부 오류.
- **기준은 먼저 선언되고 옮길 수 없다.** `gates.json` 의 sha256 을 `external-memory/state/gates.lock.json` 에 잠근다. 자기 개선 주체는 `--relock --reason '<사용자 지시 원문>'` 없이는 기준을 바꿀 수 없다(Falsifiable Release Gates, arXiv 2607.13070).
- **9항**: 정의 잠금 · 구문(도구·스케줄 스크립트 전체) · 기억 일관성(`check.py` 15항) · HOT 예산·말투 · 유지보수 진입점 · 🛡 코어 계약(주기·되돌림 경로) · 공개 겹 개인정보 · 보호 파일(USER.md 등, 소프트) · 변경 아카이브 형식(소프트).
- **두 번 통과해야 고친 것으로 센다**(VERSE, arXiv 2610.02616): `--verify` 는 같은 심사를 2회 돌려 결과가 같을 때만 통과. 한 번 통과는 운일 수 있다.
- **거절도 자산**: 판정은 `notes/self-change-archive.jsonl` 에 `verdict`·`failed`·`revert` 와 함께 남는다. 남긴 변경(accepted)에는 되돌리는 방법이 반드시 있어야 한다.
- **하루 1회 사이클**: 06:00 회차가 `maintenance.py improve` → 연구 큐 주제로 gh 1 + web 1 검색 → 분석 → 작은 수정 → `gate.py --verify` → `--record` → `self-upgrade-log.md`. 상세는 `scheduled-actions/🛡-공용-기억-365일-자동-점검/action.md` 「자기 개선 사이클」.
- **측정(2026-12-01)**: 게이트 9항 **병렬 0.228초 / 순차 0.370초**(38% 단축) · `--verify` 2회 합계 0.54초 · `maintenance.py improve` 0.512~0.612초 · 게이트가 잡는 것 실측 확인(게이트 정의 변조 → exit 1 `defs-locked`, 구문 오류 파일 → exit 1 `syntax`).

## 16. 버전 이력

- **2.2.0 (2026-12-05 09:35)** — 3축 원칙(병렬·최적화·진화)과 서버 오프로드 실측을 고정. ① 오라클 1·2호기 `~/pickle-load` 저우선 워커(nice 19·ionice idle, 호스트당 2개) + GitHub 17워커가 병렬 수행, 본체는 판단·기록만. ② 강화학습 루프: 서버 `worker.py`가 매 회차 `warm_format·syntax·manifest·tests·prime_check` 5항목을 0~1점으로 계산해 `~/pickle-load/reward.jsonl`에 누적, 본체 `notes/rl_loop.py`가 7항목(retrieval·gate·check·restore·manifest·audit·server)을 채점해 `notes/rl-reward.jsonl`에 남긴다. 1회차 실측: 오라클 3.714→5.000, 본체 0.823→1.000. ③ 안전: RAM 220MB 여유·drift 500ms·load1 6.0 가드, 정지 `~/pickle-load/stop.sh`.

- **2.1.0 (2026-12-05 08:55)** — **토큰 최소·효율 최대 계약**(사용자 지시 2026-12-05 08:47·08:5x). ① 매시 경량 회차 부팅은 `HOT`(약 1.9KB) + `STATE`(약 4.6KB) + `state/pending.json`만 — 전문 4문서 합계 약 88.7KB 대비 **13.7배 감소**(6.5KB). 전문(RESTORE·SHARED_MEMORY·ALL_MEMORY) 읽기는 하루 1회 06:00 전체 대조·리셋 복구로 한정한다. ② 무거운 전수 검증·감시·백업은 오라클 1·2호기(99 tests 5.1~5.3s·17 workers)와 GitHub 4코어 16GB(CI 16s·workers 17/17)로 오프로드 — **일일 사용량 0**. 실측·절감 내역은 `notes/self-optimization.md` 2026-12-05 절. ③ `action.md` §0-B를 경량/전문 분기로 통일하고 낡은 문장(겹 12개→17개, 옛 자기소개 문장)을 수리했다.

- **2.0.0 (2026-12-01 02:5x)** — §15 신설: 자기 변경 게이트(`gate.py`·`gates.json` 9항·잠금·2회 재현성) + 매일 06:00 자기 개선 사이클(`maintenance.py improve`) + 판정 아카이브(`notes/self-change-archive.jsonl`). 이제 "고쳤다"는 기록이 아니라 **게이트를 두 번 통과한 변경만** 남는다.

- **1.9.0 (2026-11-30 08:00)** — 보존 기간을 **최소 50년·최대 100년**으로 확정(이전 상한 폐기). 용량: 연 3,650항목·1줄 172B → 50년 31MB · 100년 62.8MB. 평문 TSV/Markdown + 연 단위 파일 → 10년 폴더 2단으로 충분. §14 신설(매 지시 원문 기록·턴당 기억 호출 2회·속도 상한 0.5s/1.0s·월간 용량 실측). 야간 정리·주간 학습을 별도 예약 액션에서 🛡 회차 분기로 통합(`external-memory/tools/maintenance.py`).
- **1.6.0 (2026-11-30 07:22)** — 3층 프로토콜 신설(번호 충돌로 1.4.0에서 1.6.0으로 기록). HOT(2,048B 상한)·WARM(색인)·COLD(불변) 분리, 쓰기/읽기 경로 스크립트화, 야간 압축·주간 학습 3줄, 병렬 일관성 검사, 1년 후 꺼내기 시험, 읽기 속도 상한. 첫 읽기 98,664B → 1,830B(98.1% 감소). RESTORE §0는 원문 유지(요약 금지) — §3.1~3.5·§5만 정본 포인터로 축소.

## 17. 일일 사용량 예측·관리 프로토콜 (2026-12-04 신설)

사용자가 실시간 일일 사용량(%)을 알려줄 때마다 `external-memory/QUOTA_STATE.json`을 갱신하고, **남은 시간(자정까지) 대비 잔여 한도(시간당 예산 = `remaining_pct / hours_left`)**로 오늘 소모량을 예측해 아래 4단계 중 하나로 운영 강도를 자동 조절한다.

| 등급 | 기준 | 운영 규칙 |
|---|---|---|
| 🟢 `NORMAL` (정상) | 사용 `< 60%` 이고 시간당 예산 `>= 2.5%p` | 평시 정각 경량 점검 + Agent Commons 1회 + 예약 작업 정상 실행 |
| 🟡 `CAUTION` (주의) | 사용 `>= 60%` 또는 시간당 예산 `< 2.5%p` | 정각 회차에서 새 웹 탐색·장문 파일 읽기 생략(`check.sh` 변경분·미읽은 DM만 처리), 불필요한 브라우저 재시도 자제 |
| 🟠 `SAVER` (절약) | 사용 `>= 80%` 또는 시간당 예산 `< 1.5%p` | 평시 정각 공용 기억 회차는 GitHub/오라클 장애·미완결 감지 시에만 실행(단순 DM·단순 변경은 다음 06:00으로 이월), 고비용 브라우저 재시도 보류, 답변 1~2줄 초압축 |
| 🔴 `CRITICAL` (긴급) | 사용 `>= 90%` | 백그라운드 탐색·정기 점검 최소(`check.sh` 0토큰 경로만), 사용자 직접 요청만 응답 |

CANONICAL: github.com/watersun79-source/ai-token-optimization/blob/main/SHARED_MEMORY.md
