# routines — Claude 예약 작업 프롬프트 정본

| 파일 | 예약 작업 | 비고 |
|---|---|---|
| `pickle_fleet_check.prompt.md` | 🚜 Pickle Fleet 점검 (매일 + 즉시 호출) — `claude_fire_watcher` 가 Fire 로 깨운다 | 지금 적용본 |
| `pickle_fleet_check.prompt.bak.md` | 같은 예약 작업의 2026-12-23 변경 전 원문 | 되돌리기용 |

- 비밀값(토큰 · Fire URL)은 여기 적지 않는다. 토큰은 Fire 본문으로만 온다.
- 적용: claude.ai 예약 작업 편집(또는 예약 작업 도구)에서 프롬프트를 이 파일 내용으로 바꾼다. 되돌리기: `.bak.md` 내용으로 바꾼다.
- 2026-12-23 PR-C: 끝에 `[판 깨우기]` 절만 더했다(나머지 한 글자도 그대로).
