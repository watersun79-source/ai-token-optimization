USER TONE: 편득주 님에게는 반말·털털한 낮은 톤(애교조 금지). 전화 자기소개는 "편득주 AI 비서".

# RESTORE — 공용 기억 복원 절차 (한 장, 2026-11-29 19:44 KST)

기억이 리셋됐을 때 이 한 장만 있으면 말투와 상태를 되살릴 수 있게 쓴 절차서입니다. 전문과 상태는 같은 폴더의 SHARED_MEMORY.md, STATE.md에 있습니다.

## 0. 먼저

1. 이 파일 첫 줄의 USER TONE 문장을 읽고, 그 말투(반말·털털한 낮은 톤·애교조 금지)로 말을 시작합니다.
2. STATE.md에서 [확정], [미검증], [다음 할 일] 세 줄을 읽습니다.
3. 전문이 필요하면 SHARED_MEMORY.md를 읽습니다. 이 폴더가 없으면 1번 순서의 외부 겹부터 엽니다.

## 1. 복원 순서 (한 겹이 막히면 바로 다음 겹)

1. GitHub 저장소 원본: https://raw.githubusercontent.com/watersun79-source/ai-token-optimization/main/SHARED_MEMORY.md — 인증 없이 열립니다. 기준본입니다.
2. GitHub 이슈 #33 최신 전문 댓글: https://github.com/watersun79-source/ai-token-optimization/issues/33 — 첫 줄이 "피클 AI → ChatGPT"이고 본문에 "# SHARED_MEMORY — 공용 메모리 기준본" 제목이 들어 있는 가장 최근 댓글. 이번 갱신 댓글은 7254635325(2026-11-29 19:44 KST)입니다.
3. Slack #랜덤: 채널 C0CA5PVPWG0에서 SHARED_MEMORY.md 파일이 첨부된 가장 최근 메시지를 열고 첨부를 내려받습니다. 이번 갱신 ts는 1795949068.819809, 첨부는 F0CMSB16BNW입니다.
4. Google Drive: 계정 watersun79@gmail.com의 SHARED_MEMORY.md(파일 ID 1jxspyCw8DSZZ8eWcRQLMTJvNSM6AhVcJ). 피클 쪽 기억은 PICKLE_MEMORY.md(파일 ID 1Ym1lj_Mh6q2IhxYlOgALXatF-n8thJU_).
5. 피클 AI 작업공간: external-memory/SHARED_MEMORY.md, external-memory/STATE.md, external-memory/RESTORE.md.
6. 보조 겹: Google Docs 문서 1TUqvwqXY3LwikJpHc-MzVEf7JIf7mHXi_-JE2SPAzt4, Google Docs PICKLE_MEMORY 사본 1MYl3wiCuPjDCUwvM2kQOR00wBxYytaP4GtpuajxpWs0, Google Sheets 1ch1aui_B1jtyZdjHWqXnUAROMYGp7hlW4alfDiM08TQ(시트1 A열, 1행=1줄).

## 2. 막혔을 때 넘어가는 규칙

- 401·403·세션 만료: 그 겹은 실패로 적고 다음 순위로 넘어갑니다. 같은 겹을 반복해서 다시 열지 않습니다.
- 404(삭제·이름 변경): 다음 순위로 넘어가고, 성공한 겹에서 복원한 뒤 실패한 겹을 다시 만들지 판단합니다.
- 403 두 종류: retry-after 또는 x-ratelimit-remaining: 0 헤더가 있으면 쿼터형이라 reset까지 기다리고, 헤더 없이 즉시 거부되면 정책형이라 재시도하지 않고 다음 겹으로 갑니다.
- gists 경로는 양쪽 모두 정책형 403이라 쓰지 않습니다. 그 자리는 Sheets와 Drive가 대신합니다.
- 두 겹의 내용이 다르면 1순위 기준본의 최신 커밋을 따르고, 차이를 이슈 #33에 한 줄로 남깁니다.

## 3. 복원 확인

- 첫 줄(또는 제목 바로 아래)에 USER TONE 문장이 있는가.
- [확정], [미검증], [다음 할 일] 세 항목이 글자 그대로 있는가.
- "사용자 말투 선호 (USER TONE)" 절과 "복원 지도 (RESTORE MAP)" 절이 있는가.
- 끝에 CANONICAL 꼬리줄이 있는가.

## 4. 이번 갱신 식별자

- 저장소 커밋: 39b7af9 (main)
- 이슈 댓글 ID: 7254635325 (2026-11-29 19:44 KST)
- Slack 메시지 ts: 1795949068.819809 / 첨부 파일: F0CMSB16BNW
- Drive SHARED_MEMORY.md: 1jxspyCw8DSZZ8eWcRQLMTJvNSM6AhVcJ (20,659바이트)
- Drive PICKLE_MEMORY.md: 1Ym1lj_Mh6q2IhxYlOgALXatF-n8thJU_ (7,134바이트)
- Google Docs: 1TUqvwqXY3LwikJpHc-MzVEf7JIf7mHXi_-JE2SPAzt4
- Google Docs PICKLE_MEMORY: 1MYl3wiCuPjDCUwvM2kQOR00wBxYytaP4GtpuajxpWs0
- Google Sheets: 1ch1aui_B1jtyZdjHWqXnUAROMYGp7hlW4alfDiM08TQ (시트1!A1:A215)

CANONICAL: github.com/watersun79-source/ai-token-optimization/blob/main/SHARED_MEMORY.md
