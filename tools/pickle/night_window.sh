#!/bin/sh
# night_window.sh — 피클 🔥 야간 몰아 돌리기 이어달리기 판정 (토큰 0). 🔥 의 check.sh 맨 앞에서 부른다.
#
# 왜 (2026-12-13 사용자: "0시에 작동해서 3시 30분까지 돌아야 하는데 몇 십 분 돌고 멈춰"):
#  1) 🔥 는 00:00 한 번만 열리고, 한 회차는 할 일을 끝내면 닫힌다(지난 실측 08:10~08:40 · 08:0x~08:1x).
#     03:30 은 글로 적힌 마감일 뿐 다시 여는 장치가 없었다.
#  2) 00:00~03:30 은 피클 하루 몫(04:00 초기화)의 끝자락이다. 낮에 97% 를 쓰면 남은 3% 를 처음 몇십 분에 다 태운다.
#     95% 시작도 같은 구조(남은 몫 5%).
#  → 창 안에서는 SLOT_MIN 마다 한 묶음씩 이어 달리고, 남은 몫을 남은 묶음 수로 나눠 이번 묶음 몫을 정한다.
#    몫이 적어도 03:30 까지 고르게 나눠 쓴다.
#
# 사용:
#   sh night_window.sh check [피클 %]   종료 0 = 무거운 묶음(창 안) · 10 = 95% 짧은 몰아치기 · 1 = 조용히 끝
#   sh night_window.sh day [피클 %]     종료 0 = 지금 해도 됨 · 1 = 급하지 않으면 야간 큐로 미룸(낮 상한 넘음)
#   sh night_window.sh done             이번 묶음 끝 — 잠금을 푼다(묶음 마지막에 꼭)
# 출력: 한 줄  mode=… now=HH:MM left=분 slots=N budget_min=분 budget_pct=%p queue=N why=…
#
# 환경(기본값): NIGHT_START=00:00 NIGHT_END=03:30 SLOT_MIN=30 RUN_MIN=25 MIN_LEFT=10 DAY_CAP=60
#   BURST_AT=95 STOP_AT=99 DEFAULT_PCT=6 QUEUE=state/night-queue.md LOCK=state/night.lock
#   STALE_MIN=RUN_MIN+3(앞 묶음이 죽어도 다음 묶음이 열리게) · 시험용 NOW_KST=HH:MM · NOW_EPOCH=초
# 큐 형식: 한 줄에 하나  "- [ ] 할 일" (끝나면 "- [x]"). 03:30 에 못 끝낸 건 그대로 두면 다음 밤에 이어 한다.
# tzdata 가 없어도 되게 KST 는 UTC+9 로 직접 계산한다.

set -u

cmd=${1:-check}
pct=${2:-}

NIGHT_START=${NIGHT_START:-00:00}
NIGHT_END=${NIGHT_END:-03:30}
SLOT_MIN=${SLOT_MIN:-30}
RUN_MIN=${RUN_MIN:-25}
MIN_LEFT=${MIN_LEFT:-10}
DAY_CAP=${DAY_CAP:-60}
BURST_AT=${BURST_AT:-95}
STOP_AT=${STOP_AT:-99}
DEFAULT_PCT=${DEFAULT_PCT:-6}
QUEUE=${QUEUE:-state/night-queue.md}
LOCK=${LOCK:-state/night.lock}
STALE_MIN=${STALE_MIN:-$((RUN_MIN + 3))}

hm2m() {   # "HH:MM" → 분 (앞자리 0 은 expr 로 십진 처리)
  h=$(expr "${1%%:*}" + 0) || h=0
  m=$(expr "${1##*:}" + 0) || m=0
  echo $((h * 60 + m))
}

m2hm() { printf '%02d:%02d' $(($1 / 60)) $(($1 % 60)); }

if [ -n "${NOW_KST:-}" ]; then
  now=$(hm2m "$NOW_KST")
else
  now=$(( ($(hm2m "$(date -u +%H:%M)") + 540) % 1440 ))
fi
now_epoch=${NOW_EPOCH:-$(date +%s)}

pct=${pct%%.*}
case "$pct" in ''|*[!0-9]*) pct="" ;; esac

s=$(hm2m "$NIGHT_START")
e=$(hm2m "$NIGHT_END")
in_window=0
if [ "$s" -le "$e" ]; then
  [ "$now" -ge "$s" ] && [ "$now" -lt "$e" ] && in_window=1
else   # 자정을 넘는 창(예: 22:00~03:50)
  { [ "$now" -ge "$s" ] || [ "$now" -lt "$e" ]; } && in_window=1
fi
if [ "$now" -lt "$e" ]; then left=$((e - now)); else left=$((e + 1440 - now)); fi
[ "$in_window" -eq 1 ] || left=0

queue=0
if [ -f "$QUEUE" ]; then
  queue=$(grep -c '^- \[ \]' "$QUEUE" 2>/dev/null) || queue=0
fi

say() {   # mode slots budget_min budget_pct why
  echo "mode=$1 now=$(m2hm "$now") left=$left slots=$2 budget_min=$3 budget_pct=$4 queue=$queue why=$5"
}

take_lock() {
  mkdir -p "$(dirname "$LOCK")" 2>/dev/null
  echo "$now_epoch" > "$LOCK"
}

lock_busy() {
  [ -f "$LOCK" ] || return 1
  t=$(head -n 1 "$LOCK" 2>/dev/null)
  case "$t" in ''|*[!0-9]*) return 1 ;; esac
  [ $((now_epoch - t)) -lt $((STALE_MIN * 60)) ]
}

case "$cmd" in
  done)
    rm -f "$LOCK"
    echo "mode=done now=$(m2hm "$now") queue=$queue"
    exit 0
    ;;
  day)
    if [ "$in_window" -eq 1 ]; then say ok 0 0 0 night; exit 0; fi
    if [ -z "$pct" ]; then say ok 0 0 0 pct_unknown; exit 0; fi
    if [ "$pct" -ge "$DAY_CAP" ]; then say queue 0 0 0 "reserve_${DAY_CAP}"; exit 1; fi
    say ok 0 0 0 under_cap
    exit 0
    ;;
  check) ;;
  *)
    echo "mode=error why=unknown_command:$cmd" >&2
    exit 2
    ;;
esac

if [ -n "$pct" ] && [ "$pct" -ge "$STOP_AT" ]; then say none 0 0 0 fuel_empty; exit 1; fi
if [ "$queue" -eq 0 ]; then say none 0 0 0 queue_empty; exit 1; fi
if lock_busy; then say none 0 0 0 running; exit 1; fi

if [ "$in_window" -eq 1 ] && [ "$left" -ge "$MIN_LEFT" ]; then
  slots=$(( (left + SLOT_MIN - 1) / SLOT_MIN ))
  bmin=$RUN_MIN
  [ "$left" -lt "$bmin" ] && bmin=$left
  if [ -n "$pct" ]; then
    bpct=$(( (STOP_AT - pct) / slots ))
    [ "$bpct" -lt 1 ] && bpct=1
  else
    bpct=$DEFAULT_PCT
  fi
  take_lock
  say heavy "$slots" "$bmin" "$bpct" night
  exit 0
fi

if [ -n "$pct" ] && [ "$pct" -ge "$BURST_AT" ]; then
  take_lock
  say burst 1 10 $((STOP_AT - pct)) "pct_${pct}"
  exit 10
fi

if [ "$in_window" -eq 1 ]; then say none 0 0 0 closing; else say none 0 0 0 outside; fi
exit 1
