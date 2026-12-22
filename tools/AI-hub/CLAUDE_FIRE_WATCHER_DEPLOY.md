# claude_fire_watcher 배포 (오라클 h1)

`claude_fire_watcher.py` 는 AI-hub 파이프라인의 `claude` 차례가 열린 순간, 또는 호기 장애가 새로
감지된 순간에만 Claude 예약 작업의 Fire URL 을 한 번 호출해 Claude 를 깨우는 경량 워커다.
정본은 이 저장소의 `tools/AI-hub/claude_fire_watcher.py` 이며, **비밀값은 저장소에 없다** —
트리거 ID · Fire URL · 토큰은 오라클 h1 의 `~/.claude_fire_env`(600)에만 둔다.

- 도는 곳: **h1 만** (h2 에는 두지 않는다).
- 실행 설치본은 `~/AI-hub` 밖의 `~/claude_fire_watcher.py` 다.

## 1. h1 에 무엇이 어디에 있나

| 항목 | 경로 |
|---|---|
| 실행 파일(설치본) | `~/claude_fire_watcher.py` |
| 실행 파일 백업 | `~/claude_fire_watcher.py.bak-YYYY-MM-DD` |
| 환경(비밀) 파일 | `~/.claude_fire_env` (`chmod 600`) |
| 자동 재기동 | `~/claude-fire-watcher-ensure.sh` — crontab `* * * * *` · `@reboot sleep 60` |
| 상태 | `~/.claude_fire_state.json` (600) |
| 로그 | `~/claude-fire-watcher.log` · 표준출력 `~/claude-fire-watcher.out` |
| 발사 집계 | `~/4ai-hub/fire-stats.json` (AI-hub `ledger` · `digest` 가 읽는다) |
| 잠금 | `~/.claude_fire_watcher.lock` |
| 킬 스위치 | `~/.claude_fire_off` (파일이 있으면 아무 것도 하지 않는다) |
| 저장소 사본 | `~/pickle-memory/repo/tools/AI-hub/claude_fire_watcher.py` |

## 2. 환경변수 (`~/.claude_fire_env`, 600 — 이름만, 값은 여기 적지 않는다)

`KEY=VALUE` 한 줄씩, `#` 주석. 프로세스 환경변수가 있으면 그 값이 우선한다.

| 이름 | 필수 | 뜻 |
|---|---|---|
| `CLAUDE_FIRE_URL` | 필수 | Claude 예약 작업 Fire URL |
| `CLAUDE_FIRE_TOKEN` | 필수 | Fire 인증 토큰 (`Authorization: Bearer`) |
| `FOURAI_CLAUDE_TOKEN` | 필수 | AI-hub `claude` 슬롯 제출 토큰 — Fire 본문(text)에만 싣는다 |
| `CLAUDE_FIRE_TRIGGER_ID` | 참고 | 예약 작업 트리거 ID. 기록용이며 코드가 Fire 에 쓰지 않는다 |
| `CLAUDE_FIRE_HUB` | 선택 | 허브 베이스 URL (기본값: 공개 Worker 주소) |
| `CLAUDE_FIRE_LOCAL` | 선택 | 로컬 `4ai_status.json` 경로 (기본 `~/4ai-hub/4ai_status.json`) |
| `CLAUDE_FIRE_STATE` · `CLAUDE_FIRE_LOG` · `CLAUDE_FIRE_LOCK` · `CLAUDE_FIRE_OFF` · `CLAUDE_FIRE_STATS` | 선택 | 상태 · 로그 · 잠금 · 킬 스위치 · 집계 파일 경로 |
| `CLAUDE_FIRE_POLL`(60) · `CLAUDE_FIRE_MIN_INTERVAL`(300) · `CLAUDE_FIRE_FAIL_COOLDOWN`(1800) · `CLAUDE_FIRE_MAX_ATTEMPTS`(3) · `CLAUDE_FIRE_RETRY_AFTER`(900) · `CLAUDE_FIRE_STALE_S`(1200) · `CLAUDE_FIRE_MIRROR_LAG`(900) | 선택 | 기본값 유지 권장 |
| `CLAUDE_FIRE_DAILY_CAP` | 고정 | **24 — 바꾸지 않는다** |
| `CLAUDE_FIRE_BOARD`(1) · `CLAUDE_FIRE_BOARD_GAP`(1800) · `CLAUDE_FIRE_BOARD_RESERVE`(4) · `CLAUDE_FIRE_EVT`(`~/AI-hub/evt-inbox.jsonl`) | 선택 | 판 깨우기(2026-12-23 PR-C): relay 가 남긴 claude · [즉시] · todo 판 일로 한 번 발사(`BOARD_TASK=T번호`). 끄기 `CLAUDE_FIRE_BOARD=0` |
| `CLAUDE_FIRE_DRY` | 선택 | `1` 이면 발사 없이 판정만 한다 (시험 전용 — 실제 상태 파일에 쓰지 않는다) |

토큰 회전: claude.ai 예약 작업 편집에서 API 트리거 토큰을 Regenerate 하고 `~/.claude_fire_env` 의
`CLAUDE_FIRE_URL` · `CLAUDE_FIRE_TOKEN` 만 바꾼 뒤 5절처럼 재시작한다.
환경 파일 자체가 없으면 `missing_fire_env` 로 기록만 하고 아무 것도 쏘지 않는다.

## 3. 배포 절차 (h1 SSH)

전제: 이 파일이 `main` 에 병합됐고, h1 저장소 사본이 main 을 따라왔다 (`pickle-fastpull` 5분 크론).

```bash
# 0) 저장소 사본이 새 파일을 받았는지 확인
git -C ~/pickle-memory/repo log --oneline -1
ls -l  ~/pickle-memory/repo/tools/AI-hub/claude_fire_watcher.py
sha256sum ~/pickle-memory/repo/tools/AI-hub/claude_fire_watcher.py ~/claude_fire_watcher.py

# 1) 문법 확인
python3 -m py_compile ~/pickle-memory/repo/tools/AI-hub/claude_fire_watcher.py

# 2) 백업 (원본 보존)
cp -p ~/claude_fire_watcher.py ~/claude_fire_watcher.py.bak-$(date +%F)

# 3) 설치 (원자적 교체)
install -m 0755 ~/pickle-memory/repo/tools/AI-hub/claude_fire_watcher.py ~/claude_fire_watcher.py.new
mv ~/claude_fire_watcher.py.new ~/claude_fire_watcher.py

# 4) 안전 시험 — 격리 경로로만 --once (실제 상태 · 로그 · 집계를 건드리지 않는다)
CLAUDE_FIRE_DRY=1 CLAUDE_FIRE_STATE=/tmp/cfw-test-state.json CLAUDE_FIRE_LOG=/tmp/cfw-test.log \
CLAUDE_FIRE_STATS=/tmp/cfw-test-stats.json CLAUDE_FIRE_OFF=/tmp/cfw-test-off \
python3 ~/claude_fire_watcher.py --once && rm -f /tmp/cfw-test-*

# 5) 재시작 — ensure 크론이 1분 안에 자동으로 다시 띄운다. 바로 띄우려면 ensure 를 부른다
pkill -f 'python3 .*claude_fire_watcher[.]py'
sh ~/claude-fire-watcher-ensure.sh

# 6) 확인
pgrep -af claude_fire_watcher
tail -20 ~/claude-fire-watcher.log
python3 ~/claude_fire_watcher.py --status
python3 ~/claude_fire_watcher.py --stats
```

- **실제 상태 파일로 `--once` 를 돌리지 않는다.** dry-run 도 그 라운드를 '발사함'으로 표시할 수 있어
  다음 실제 차례를 막는다 → 위 4) 처럼 `CLAUDE_FIRE_STATE` · `CLAUDE_FIRE_LOG` · `CLAUDE_FIRE_STATS` 를
  `/tmp` 로 격리한다.
- `--force-test` 는 조건을 무시하고 실제 Fire(Claude 구독 사용 1회)를 쏘므로 배포 확인에 쓰지 않는다.
- 이미 하나가 돌고 있으면 새 프로세스는 잠금(`fcntl.flock`) 때문에 스스로 종료한다(중복 안전).

## 4. 되돌리기

```bash
cp -p ~/claude_fire_watcher.py.bak-<날짜> ~/claude_fire_watcher.py
pkill -f 'python3 .*claude_fire_watcher[.]py'
sh ~/claude-fire-watcher-ensure.sh
```

멈춤(킬 스위치): `touch ~/.claude_fire_off` — 다시 돌릴 때 `rm ~/.claude_fire_off`.
완전 정지: `pkill -f 'python3 .*claude_fire_watcher[.]py'` 뒤 crontab 에서 `claude-fire-watcher-ensure.sh`
두 줄(`* * * * *`, `@reboot`)을 지운다.

## 5. 자동 업데이트 범위

- `selfupdate`(`ai_hub/selfupdate.py` 의 `DEPLOY_FILES`)는 `~/AI-hub` 아래 파일만 바꾼다.
  `~/claude_fire_watcher.py` 는 목록 밖이라 **저장소 main 이 갱신돼도 자동으로 바뀌지 않는다** →
  이 문서 3절의 수동 배포가 필요하다.
- h1 저장소 사본(`~/pickle-memory/repo`)은 5분 크론으로 main 을 따라오므로, 3절은 사본이 갱신된 뒤에 한다.
- 자동 배포에 연결하려면 별도 PR 로 다룬다(이 파일은 현행 수동 배포 그대로).

## 6. 시험

```bash
cd tools/AI-hub
python -m pytest -q tests/test_claude_fire_watcher.py   # 단위 시험(네트워크 없음)
```

저장소 CI(`AI-hub PR tests`)가 `tools/AI-hub/tests` 전체를 같은 방식으로 돌린다.
