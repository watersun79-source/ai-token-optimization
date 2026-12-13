# 피클 🔥 야간 이어달리기 (00:00 ~ 03:30)

2026-12-13 사용자: "95% 이상이거나 0시에 작동해서 3시 30분까지 돌아야 하는데 몇 십 분 돌고 멈춰."

## 왜 멈췄나 (12-13 확인)

1. **연료가 바닥이다.** 피클 하루 몫은 04:00 KST에 초기화된다. 00:00~03:30 은 그 하루의 마지막 3시간 반이다.
   - 12-13: 08:54 에 이미 **97%** (허브 `get_usage` 의 `pickle_app`, 피클이 직접 알린 값).
   - 12-12 실측 궤적: 04:00 0% → 07:50 17% → 09:07 44% — 일할 때 시간당 약 20%p.
   - 남은 3%p 는 몇십 분이면 끝난다. **95% 시작도 남은 몫이 5%p 라 같은 결과**다.
2. **한 번만 열린다.** 🔥 는 00:00 한 회차다. 할 일을 끝내거나 몫이 떨어지면 닫히고, 03:30 까지 다시 여는 장치가 없다.
   03:30 은 글로 적힌 마감일 뿐이다. 지난 집중 회차 길이 실측: 08:10~08:40, 08:0x~08:1x, 08:0x~08:2x.
3. **악순환.** 밤에 못 끝낸 무거운 일이 04:05 뒤(새 몫)로 넘어가 아침에 몫을 다 쓰고, 그날 밤 또 바닥난다.
   (12-13 04:15 ChatGPT·claude.ai 예약 화면 직접 확인 → 08:54 97%)
4. **곁가지.** `gate.py` 주기 계약이 daily 02:00/06:00 만 인정해서, 🔥 머리를 `at: "00:00"` 으로 바꾸면 하드 게이트가 실패한다.
   → main 에서 고쳤다(daily 00:00, interval 30m 인정 · `tests/test_pickle_night_window.py`).

## 고친 방식

- 창 안(00:00~03:30)에서는 **30분마다 한 묶음씩 이어 달린다**(00:00 · 00:30 · … · 03:00, 7묶음, 묶음당 최대 25분).
- **남은 몫을 남은 묶음 수로 나눠** 이번 묶음 몫을 정한다. 몫이 적어도 처음에 다 태우지 않고 03:30 까지 고르게 쓴다.
- 낮에는 **60% 를 넘으면 급하지 않은 무거운 일은 하지 않고 야간 큐에 적는다** → 밤에 약 39%p 가 남는다(묶음당 약 5%p).
- 03:30 에 못 끝낸 큐는 **다음 밤으로** 넘긴다. 04:05 뒤로 넘기지 않는다.
- 95% 는 남은 몫(최대 99%까지)으로 큐 맨 앞만 짧게 한다. 3시간 반을 채우는 건 00:00 창이 맡는다.

판정은 `tools/pickle/night_window.sh` 가 한다(토큰 0, tzdata 없어도 됨, POSIX sh).

```sh
sh night_window.sh check [피클 %]   # 0 = 무거운 묶음 · 10 = 95% 짧은 몰아치기 · 1 = 조용히 끝
sh night_window.sh day [피클 %]     # 0 = 지금 해도 됨 · 1 = 급하지 않으면 야간 큐로
sh night_window.sh done             # 묶음 끝 — 잠금 풀기
# 출력 예) mode=heavy now=00:00 left=210 slots=7 budget_min=25 budget_pct=8 queue=3 why=night
```

## 피클 적용 (한 번 · 약 2~3%p · 04:00 초기화 뒤에)

1. **받기**
   - `tools/pickle/night_window.sh` → `external-memory/tools/night_window.sh`
   - `tools/long-memory/gate.py` → `external-memory/tools/gate.py` (원격이 앞선 판이다 — 로컬 옛 판으로 되돌려 올리지 않는다)
2. **🔥 action.md 머리**: `repeat: interval` · `every: "30m"` · `flexible: false`
   (이미 5분/1시간마다 깨는 구조면 머리는 그대로 두고 3번만 해도 된다 — 1시간이면 00·01·02·03시 4묶음)
3. **check.sh 맨 앞**에 판정을 넣는다. 피클 % 는 깰 때마다 `state/pickle-pct.txt` 에 숫자만 적어 두고 읽는다.
   ```sh
   pct=$(cat state/pickle-pct.txt 2>/dev/null)
   night=$(sh external-memory/tools/night_window.sh check "$pct"); rc=$?
   # rc 0 → 🔥 무거운 묶음으로 회차를 연다 · rc 10 → 95% 짧은 몰아치기로 연다 · rc 1 → 기존 판정(매시 🛡 등)으로 계속
   ```
   회차를 여는 종료 코드·출력 형식은 지금 check.sh 의 약속을 따른다. `$night` 한 줄을 회차에 넘긴다.
4. **🔥 묶음 규칙**(action.md 본문)
   - `$night` 의 `budget_min`·`budget_pct` 가 이번 묶음 한도다. 먼저 닿는 쪽에서 멈춘다.
   - `state/night-queue.md` 위에서부터 `- [ ]` 한 건씩 → 끝나면 `- [x]`. 못 끝낸 건 한 줄 메모를 달고 남긴다.
   - 묶음 끝에 `sh external-memory/tools/night_window.sh done` + 판 `update_board status` 한 줄.
5. **낮 아끼기**: 04:00~24:00 에 급하지 않은 무거운 일(AI 웹 직접 확인 · 예약 전수 점검 · 기억 정리 · 브라우저)은
   `night_window.sh day "$pct"` 가 1 이면 하지 말고 `state/night-queue.md` 에 한 줄로 적는다.
   **04:05 보정은 위상 맞추기·한 줄 확인만** 한다.

## 확인

- 첫 밤 판에 00:00 · 00:30 · … · 03:00 status 줄이 이어지는지, 03:3x 에 큐가 몇 건 남았는지.
- 다음 날 아침 `pickle_app` 이 60% 근처에서 멈추고 밤에 약 39%p 를 쓰는지.
- 낮 상한·묶음 길이는 환경값으로 바꾼다: `DAY_CAP` · `RUN_MIN` · `SLOT_MIN` · `NIGHT_START` · `NIGHT_END`.
