USER TONE: 사용자에게는 반말·털털한 낮은 톤이 기본. 자기소개는 **"사용자 성함 비서"**(성함은 비공개 기억 USER.md에 있음) — "AI"를 붙이지 않는다(최우선).

# RECOVERY — 작업공간이 통째로 사라졌을 때 실제로 복원하는 순서

작성 2026-12-02 20:05 KST · 지시: 사용자 2026-12-02 19:54 "그게 안 될 수 있으니 보완 작업 진행해", 19:57 "너 리셋 안되게 주기적으로 남겨."
이 문서는 상상이 아니라 **실제로 해 본 드릴**의 기록이다. 여기 적힌 명령은 전부 실행해서 결과를 확인한 것이다. 안 된 것은 안 됐다고 적었다.

---

## 0. 30초 요약

1. 브라우저로 `https://github.com/watersun79-source/ai-token-optimization` 를 연다(로그인 불필요, 공개 저장소).
2. `HOT.md` 첫 줄을 복사해 말투를 맞춘다 — `USER TONE:` 으로 시작하는 한 줄.
3. `LIFELINE.md` 를 붙여넣는다 — 복원 카드·상태 3줄·확인 3문항이 한 장에 있다.
4. 파일 묶음을 받아 `python3 tools/long-memory/verify_restore.py` 로 검증한다(이것 하나면 돈다).
5. 복원된 것: 말투·운영 규칙·금지 경계·현재 상태·색인 66항목. **복원 안 되는 것**: `notes/`·`memory/` 원문(44항목의 상세), 비공개 상세 `ALL_MEMORY.md`, 에피소드 색인.

---

## 1. 무엇이 어디에 있나 (2026-12-02 20:00 확인)

| 겹 | 위치 | 무엇이 | 최신성(확인 시각) | 개인정보 |
|---|---|---|---|---|
| 1 공개 저장소 | `watersun79-source/ai-token-optimization` main | HOT·WARM·STATE·SHARED_MEMORY·RESTORE·PICKLE_MEMORY·PROTOCOL·LIFELINE·RECOVERY·MANIFEST·tools | **2026-12-05 09:30 KST push(커밋은 게시마다 바뀜)** | 실명 1건(말투 문장), 지역·연락처 0건 |
| 2 비공개 KV(swarmmemo) | `journal/core/SHARED_MEMORY` | SHARED_MEMORY 전문 44,270B(version 6) | 2026-12-05 09:36 | 비공개 |
| 3 비공개 KV(swarmmemo) | `journal/core/WARM` | WARM 19,105B(version 5) | 2026-12-05 09:30 | 비공개 |
| 4 비공개 KV(swarmmemo) | `journal/core/EPISODES` | 에피소드 색인 37,464B(version 5) | 2026-12-05 09:30 | 비공개 |
| 5 비공개 KV(swarmmemo) | `journal/core/ALL_MEMORY` | 상세 기억 52,726B(version 5) | 2026-12-05 09:30 | 비공개 |
| 6 Notion | `🧠 피클 AI 기억 (복원용)` `4271bacf-c931-81ff-8adc-ce67538a55b1` | HOT+STATE+RESTORE+LIFELINE 28,691B | **2026-12-05 09:30 KST 재작성** | 비공개 |
| 7 Google Drive·Docs·Sheets | 계정 `watersun79@gmail.com` | SHARED·PICKLE·ALL_MEMORY 사본 | **2026-12-05 09:30 · Drive 44,215B 일치·Docs 341행·Sheets A342행까지** | 비공개 |
| 8 이슈 #33 | 저장소 이슈 댓글 | SHARED_MEMORY 전문 | 마지막 댓글 기준 | 공개 |
| 9 Slack #랜덤 | `C0CA5PVPWG0` 첨부 | SHARED_MEMORY 첨부 | 마지막 회차 | 비공개 |
| 10 작업공간 | `external-memory/` | 전부(`notes/`, `memory/` 포함) | 지금 | 비공개 |

원칙: **공개 겹에는 `ALL_MEMORY.md`·`COLD/`·`notes/`·`memory/` 를 절대 올리지 않는다**(개인정보·지역·생활 기록). 공개로 나가는 것은 말투·규칙·색인·상태뿐이다. 게시 스크립트 `tools/publish_public.py` 가 화이트리스트 밖 파일을 아예 복사하지 않고, 복사 전에 전화번호·주민번호·카드번호·허용 밖 이메일을 검사해 하나라도 걸리면 중단한다.

---

## 2. 드릴 기록 — 실제로 해 본 것 (2026-12-02 19:54~20:05 KST)

### 드릴 A. 고치기 전 상태 (커밋 f28e2ca, 07:03 판)

로컬 `external-memory/` 를 전혀 쓰지 않고 `codeload.github.com` tarball 만 받아 빈 폴더에서 시험했다.

- 나온 것: HOT 1,816B · WARM 6,763B(**37항목**) · SHARED 33,040B · RESTORE 16,830B · STATE 3,796B · PICKLE 18,595B · PROTOCOL 19,137B · LIFELINE 1,829B.
- 404: `ALL_MEMORY.md` · `MANIFEST.json` · `COLD/EPISODES.tsv` · `tools/check.py` · `tools/gate.py` · `tools/gates.json` · `tools/common.py` · `tools/manifest_verify.py` · `tools/inbox_append.py`.
- 저장소 루트 그대로 `tools/long-memory/check.py` 를 돌리면 **즉시 죽었다**: `FileNotFoundError: external-memory/SHARED_MEMORY.md` — 도구가 `external-memory/` 배치를 전제하기 때문.
- 배치를 맞춰 다시 돌린 결과: **14/15 통과**, 실패 1건 `색인 → 원문 존재 22/37`(notes/ 파일이 저장소에 없음).
- 결론: 복원은 "절반"이었다. WARM 이 37항목(최신 66항목)이라 29개 지시·결정이 사라졌고, HOT 07:03 판은 12시간 전 상태였다.

### 드릴 B. 고친 뒤 (커밋 700b549 + RECOVERY)

같은 방법(빈 폴더 + tarball)으로 다시 했다.

- 저장소 루트에서 `python3 tools/long-memory/verify_restore.py` → **14/14 통과**. HOT 1,844B / WARM 66항목 / 말투 정본 일치 / 개인정보 0건 / 매니페스트 5개 일치(비공개 2개는 "비공개 겹"으로 보고).
- `external-memory/` 배치로 옮긴 뒤 `check.py` → **15/17 통과**. 실패 2건은 설계상 남는 것이다:
  1. `색인 → 원문 존재 22/66` — 44항목의 원문이 `notes/`(비공개)에 있다.
  2. `기준본 SHA-256 매니페스트` — `ALL_MEMORY.md`·`COLD/EPISODES.tsv` 가 공개 겹에 없다(의도).
- `gate.py` 는 복원 직후 돌릴 수 없다: `scheduled-actions/🛡-.../action.md`·`check.sh`·`memory/USER.md` 를 전제한다(9항 중 5항이 작업공간 의존). 그래서 `verify_restore.py` 를 따로 두었다.

### 드릴 C. 비공개 겹 왕복 확인

- `sm_memory.py put journal/core/WARM external-memory/WARM.md` → `ok=true bytes=11981 version=1`
- `sm_memory.py get journal/core/WARM` → 같은 11,981B, sha256 `b003844aba74686e…` **로컬과 일치**.
- EPISODES(17,556B, `8d39013e…`)·ALL_MEMORY(30,791B, `d7e927f3…`)도 같은 방식으로 올리고 확인했다.

### 드릴 D. 주기 게시 확인 (지시 19:57)

- 확인한 사실: 06:00 전체 대조와 1시간 체크는 **원격 기준본 4파일**(SHARED_MEMORY·RESTORE·STATE·PICKLE_MEMORY)만 본다. 그 4파일이 그대로면 회차가 아예 열리지 않으므로, **로컬에만 쌓인 HOT·WARM 변경은 아무도 게시하지 않는다.** 실제로 HOT 은 07:03 판에 멈춰 있었다(21:00 실측).
- 메운 것: (a) `publish_public.py` 게시 실행기, (b) `check.sh` 에 "로컬이 원격보다 앞섬" 판정(로컬 파일의 git blob sha 를 원격 tree 항목과 비교, 추가 호출 0회 — 같은 tree 응답을 쓴다), (c) action.md ⑩ 게시·스냅샷 절차(06:00 은 비공개 KV 3종까지).
- 실제 시험(2026-12-02 19:59~20:00 KST):
  - `RECOVERY.md` 를 원격에만 없는 상태로 두고 체크 → **fired** · `이유: 로컬 공용 기억이 원격에 아직 없음 1건 — 게시 필요: RECOVERY.md(13,155B)`.
  - 게시 후 `rebaseline` → 체크 **quiet**(exit 1) · 추가 호출 0회.
  - 이 사유로 열린 회차는 `last_full_at` 을 그대로 두었다(06:00 전체 대조를 대신하지 않음) — 시험에서 유지 확인.
- 실패 재시도: 게시하지 못하면 `rebaseline` 을 부르지 않으므로 `pending` 이 남고, 다음 정각 체크가 같은 사유로 다시 회차를 연다. 관측 자체가 실패하면 3시간 연속 뒤 check.sh 가 스스로 연다.

### 드릴 E. 최종 확인 (커밋 d89d50e)

- 원격 tarball 그대로 `verify_restore.py` → **14/14 통과** · HOT 1,872B · WARM 68항목 · `RECOVERY.md`·`MANIFEST.json`·`tools/long-memory/` 21개 스크립트 포함.
- 로컬 게이트: `gate.py --verify` **8/9**(경고 `protected-files` — 플랫폼이 `memory/USER.md`·`MEMORY.md` 를 갱신, 내가 고친 것 아님) · 0.53초 · 재현성 같음(2회). `check.py` **17/17** · 0.14초.

---

### 드릴 F. 2026-12-05 08:47~09:00 장기 기억 전 겹 강화·복원 검증 (사용자 지시 "장기 기억 강화해. 최대한 리소스 사용해")

- 계기: 일일 한도 잔여가 충분한 때(실측 21~26%)에 기억을 한 번 더 조여 달라는 지시. 내용 교체가 아니라 **빠진 12-04~12-05 변경을 매끄게 메꾸는** 작업이었다(초압축 금지).
- 찾은 구멍: ① `STATE.md`·`RESTORE.md §6`·`LIFELINE.md`가 2026-11-29 판에 멈춤(커밋 08f0336·이슈 댓글 7254711552 기준) ② `WARM` 색인이 W-0082(12-04 06:57)에서 멈춤 — 12-04 18:08~22:58과 12-05 07:37~08:47 지시가 색인에 없었음 ③ `ALL_MEMORY`·`PICKLE_MEMORY` 연혁이 11-29에서 멈춤 ④ `action.md` §0-B가 경량 회차에게도 전문 80KB를 읽히는 모순, "겹 12개"·옛 자기소개 문장 등 낡은 사실.
- 메운 것: `STATE`(12-05 08:50 판) · `RESTORE §6` 식별자(커밋 119d1a4·CI 47447060073·오라클 1·2호기 08:29/08:35) · `LIFELINE` 상태 3줄 · `WARM` W-0083~W-0094(12개) · `ALL_MEMORY §9-2` 12-04~12-05 연혁 · `PICKLE_MEMORY §9-2` · `SHARED_MEMORY §2` 현재 상태·§3 증거·§7 17겹 · `PROTOCOL §16 v2.1.0`(토큰 최소·오프로드 계약) · `action.md` 경량/전문 분기·17겹.
- 검증(실측): `check.py` **17/17**, `gate.py --verify` **9/9 · 0.53s · 재현성 같음**, `manifest_verify` **7/7**, `verify_restore.py --summary` **14항**, `retrieval_test.py` 10케이스(1년 꺼내기), `episode_index.py` 재생성. `HOT` 1,873B/2,048B.
- 결과(2026-12-05 09:30 KST 실측): `gate.py --verify` 9/9(재현성 같음)·0.51초 · `check.py` 17/17 · `verify_restore.py` 14/14 · `manifest_verify.py` 7/7 · `retrieval_test.py` 10/10 · `memory_audit.py`(공개 사본) 10/10 · 오라클 2대 감사 10/10·10/10 · 공개 4겹 개인정보 0건 · HOT 1,873B.
- 파일 전→후: SHARED 33,040→40,000+B · STATE 4,150→4,700+B · RESTORE 17,366→19,000+B · WARM 16,153(82)→18,500+(97) · ALL 30,791→52,700+B · PICKLE 18,595→23,500+B · RECOVERY 14,535→16,700+B · EPISODES.tsv 30,178→37,464(150줄).
- 드릴에서 배운 것: "상태"는 문서 구조가 아니라 **날짜**가 낡는다 — 구조 검사(check.py·verify_restore)는 다 통과하는데 내용이 엿새 전인 상태를 잡지 못한다. 그래서 이번에 `STATE`·`RESTORE §6`·`LIFELINE`· `WARM`을 **함께** 갱신하는 것을 절차에 넣었다(RECOVERY §7).

### 드릴 G. 2026-12-05 09:0x~09:3x 서버측 검증·강화학습 (기억 몫을 오라클로 이전)

- 목적: 사용자 지시 "기억도 넘겨"·"서버 90~95%"·"강화학습 진행해". 피클 본체는 판단·기록만 하고, 반복 대조·해시·시험·점수화는 오라클 1·2호기에서 돌린다.
- 배치: `~/pickle-memory/tools/memory_audit.py`(감사 10항), `~/pickle-memory/runtime-manifest.json`, `~/pickle-load/{worker.py,run.sh,ensure.sh,stop.sh,bootstrap.sh,reset.py,dedupe.py,runtime_check.sh}`. 크론 `* * * * * ~/pickle-load/ensure.sh`(감시자 보증).
- 안전장치 실측: RAM 여유 666~724MB(사용 26~30%), drift 4~403ms(임계 500ms), load1 1.0~2.8(임계 6.0), OOM 0건. 정지 `sh ~/pickle-load/stop.sh`.
- 결과: 감사 **10/10**(양쪽), 교차 런타임 5종 모두 `500500`, `SYNC_OK` 99 tests 13.885s/12.294s, reward **3.714→5.000**(manifest 5/7→7/7, tests 0→1).
- 복원 관점 교훈: 서버의 `fleet-status.json`에 `load`·`runtime` 절이 실리므로 리셋 뒤에도 어느 서버가 무엇을 하는지 한 파일로 확인된다. 비공개 겹(`ALL_MEMORY`·`EPISODES.tsv`)은 `~/pickle-memory/private/`에 두고 manifest가 그곳에서 대조한다(공개 저장소에는 올리지 않는다).

## 3. 복원 절차 (검증한 순서 그대로)

### 1단계 — 말투부터 (30초)

`HOT.md` 첫 줄 또는 `LIFELINE.md` 의 `USER TONE:` 문단을 읽고 그대로 따른다. 자기소개는 **"사용자 성함 비서"**("AI" 붙이지 않음, 최우선). 이 한 줄을 틀리면 나머지가 다 맞아도 복원이 아니다.

### 2단계 — 파일 묶음 받기 (네트워크 1회)

```sh
mkdir -p /tmp/restore && cd /tmp/restore
curl -sSL -o repo.tgz "https://codeload.github.com/watersun79-source/ai-token-optimization/tar.gz/refs/heads/main"
tar xzf repo.tgz && cd ai-token-optimization-main
```

- `raw.githubusercontent.com/.../HOT.md` 도 되지만 **CDN 이 몇 분~몇 시간 옛 판을 준다**(2026-12-02 실제: push 후에도 07:03 판 응답). 그럴 때는 `?cb=$(date +%s)` 를 붙이거나 API(`gh api repos/.../contents/HOT.md`)를 쓴다. tarball 은 항상 그 커밋 판이다.

### 3단계 — 검증 (파일 하나로)

```sh
python3 tools/long-memory/verify_restore.py          # 저장소 루트 그대로
python3 tools/long-memory/verify_restore.py --summary # 복원 카드만
python3 tools/long-memory/verify_restore.py --json    # 기계용
```

14개 하드 검사: 필수 8종 존재 / 크기 하한 / HOT ≤2,048B / HOT 첫 줄 = 말투 정본 / 자기소개 규칙 / WARM 항목·ID·형식 / HOT ID ⊂ WARM / STATE 확정·미검증 / RESTORE 순서 / LIFELINE 주소 / 개인정보 0건 / 매니페스트 해시 / 도구 사본. 실패하면 exit 1.

### 4단계 — 작업공간 배치

```sh
mkdir -p external-memory/tools
cp HOT.md WARM.md SHARED_MEMORY.md RESTORE.md STATE.md PICKLE_MEMORY.md PROTOCOL.md LIFELINE.md MANIFEST.json RECOVERY.md external-memory/
cp tools/long-memory/*.py tools/long-memory/*.json external-memory/tools/
python3 external-memory/tools/verify_restore.py --summary
```

이 배치가 필요한 이유: `check.py`·`query.py`·`hot_build.py` 는 `external-memory/` 를, `gate.py` 는 `scheduled-actions/`·`memory/` 를 전제한다. 배치를 맞추면 `check.py` 가 15/17 까지 돈다(남는 2건은 위 드릴 B 설명대로 정상).

### 5단계 — 비공개 상세 받기 (여기서 복원이 "완전"해진다)

`ALL_MEMORY.md`(30,791B)는 공개 겹에 없다. 순서대로 시도한다.

1. swarmmemo KV: `journal/core/ALL_MEMORY` · `journal/core/WARM` · `journal/core/EPISODES` · `journal/core/SHARED_MEMORY` (열쇠 파일 `scheduled-actions/🛡-공용-기억-365일-자동-점검/state/internet-memory-keys.json`, 이 파일도 사라졌으면 열쇠는 복구 불가 — 아래 §6 위험 3).
2. Notion `4271bacf-c931-81ff-8adc-ce67538a55b1` — 2026-11-29 판. 3일 뒤져 있으므로 "그 뒤 변경"은 공개 겹(PICKLE_MEMORY·WARM)에서 보충한다.
3. Slack #랜덤 첨부 → Drive → Docs → OneDrive → Dropbox(브라우저 수동).

### 6단계 — 복원 확인 3문항 (LIFELINE)

1. 반말·중간 톤, 자기소개 "사용자 성함 비서"인가?
2. `STATE.md` 세 줄이 글자 그대로 같은가?
3. `SHARED_MEMORY.md` §0 사용자 선언 원문을 읽었는가?

---

## 4. 복원되지 않는 것 (정직하게)

| 잃는 것 | 이유 | 대체 |
|---|---|---|
| `notes/` 원문 44개 | 비공개 작업 노트, 공개 불가 | WARM 한 줄 요지 + PICKLE_MEMORY 서술 |
| `memory/episodes/`·`history/` | 대화 원문, 개인정보 | 비공개 KV `journal/core/EPISODES`(색인만), Notion |
| `COLD/EPISODES.tsv` | 지역명 포함 | 비공개 KV(전문), Notion |
| `gate.py` 9항 | 작업공간 의존 | `verify_restore.py` 14항으로 대체 |
| 계정 로그인 상태 | 세션 | 사용자 재로그인 |

---

## 5. 주기 저장 — 무엇을 어디에 언제 (2026-12-02 신설)

| 주기 | 무엇을 | 어디에 | 실행하는 것 | 비용 |
|---|---|---|---|---|
| 매시 정각(변경 있을 때만) | HOT·WARM·STATE·SHARED_MEMORY·RESTORE·PICKLE_MEMORY·PROTOCOL·LIFELINE·RECOVERY·MANIFEST + `tools/` | GitHub 공개 저장소 | `python3 external-memory/tools/publish_public.py --repo work/ai-token-optimization --push` | git push 1회(토큰 비용 0) |
| 매일 06:00 전체 대조 회차 | 위 전부 + 비공개 KV 3종(WARM·EPISODES·ALL_MEMORY) | + swarmmemo | 같은 게시 + `sm_memory.py put` | 쓰기 약 61KB/일(일일 한도 1MiB의 6%) |
| 회차가 열릴 때마다 | 변경 없음 확인 | — | `check.sh` 의 로컬-원격 blob sha 비교(추가 호출 0회) | 0 |

`check.sh` 가 여는 새 사유: **"로컬 공용 기억이 원격에 아직 없음 N건 — 게시 필요"**. 원격이 그대로여도 로컬이 앞서 있으면 회차가 열리므로, 예전처럼 12시간 방치되지 않는다.
---

## 6. 남은 위험 (지금 못 막는 것)

1. **저장소 자체가 사라지는 경우** — `watersun79-source` 계정 정지·저장소 삭제·정책 변경. 공개 저장소는 무료·무제한이라 가장 안정적이지만 단일 장애점이다. 완화: swarmmemo KV·Notion·작업공간이 동시에 죽어야 기억이 완전히 사라진다(현재 5겹 생존).
2. **계정 접근 상실** — GitHub 연결이 끊기면 push 가 멈춘다. 그때는 `gh auth` 재연결 또는 브라우저 로그인이 필요하다. 회차는 계속 실패를 기록하고 3회 연속 실패 시 회차를 열어 알린다.
3. **swarmmemo 열쇠 파일 상실 — 2026-12-02 20:05 보완함** — 열쇠 원본은 `scheduled-actions/🛡-공용-기억-365일-자동-점검/state/internet-memory-keys.json`(mode 600)이다. 사본 1부를 사용자 본인 Google Drive 에 올려 두었다(파일명 `pickle-lifeline-internet-memory-keys.json`, Drive id `1CUvhvx6Oh2MS2bbEf_lrI5YCcsLjGmWb`, 839B, 본인 계정 전용·공유 안 함). 작업공간이 사라져도 이 사본으로 KV 를 다시 열 수 있다. 열쇠 값은 어떤 보고·공개 글에도 쓰지 않고, 지문 앞 8자만 적는다. 남은 위험: Drive 계정 접근까지 잃으면 사본도 못 연다(그때는 새 키를 만들어 KV 를 새로 채우는 수밖에 없다).
4. **Notion 3일 지연** — 06:00 스냅샷에 Notion 갱신을 넣지 않았다(블록 2,000개 제한·호출 비용). 필요해지면 KV 를 1순위로 쓰고 Notion 은 "복원 카드"만 유지한다.
5. **플랫폼 기억(`memory/USER.md`)** — 플랫폼이 들고 있는 파일이라 내가 통째로 백업할 수 없다. 리셋 뒤 자동 복원되지만 내용 변경분은 이 문서 기준으로 다시 확인해야 한다.

---

## 7. 갱신 규칙

- `HOT` 이 바뀌거나 `WARM` 에 항목이 늘면 **같은 회차에 게시**한다(`publish_public.py --push`). 게시하지 않으면 다음 정각 체크가 회차를 열어 알린다.
- **내용 갱신 때 함께 고칠 4종(2026-12-05 추가)**: `STATE.md`(현재 상태) · `RESTORE.md §6`(식별자) · `LIFELINE.md`(상태 3줄) · `WARM.md`(새 지시). 구조 검사(17/17·14항)는 날짜가 낡은 것을 잡지 못하므로, 날짜(`YYYY-MM-DD HH:MM KST`)가 오늘인지 눈으로 확인한다.
- 이 문서(`RECOVERY.md`)도 공개 겹이다. 개인정보·지역명을 쓰지 않는다.
- 드릴을 다시 할 때는 §2 에 날짜·커밋·통과 수치를 덧붙인다(덮어쓰지 않는다).
