# long-memory tools (mirror)

장기 기억 3층 실행기의 공개 사본입니다. 정본은 피클 작업공간 `external-memory/tools/` 이고, 이 폴더는 리셋 뒤에도 스크립트가 살아남도록 저장소에 둔 같은 내용입니다.

복구: 이 폴더를 작업공간 `external-memory/tools/` 로 복사한 뒤

```bash
python3 external-memory/tools/hot_build.py        # HOT 재생성
python3 external-memory/tools/check.py            # 일관성·속도 검사(15항)
python3 external-memory/tools/query.py "말투" --cold
python3 external-memory/tools/retrieval_test.py   # 1년 후 꺼내기 시험
python3 external-memory/tools/compact.py --learn  # 야간 압축 + 주간 학습 3줄
python3 external-memory/tools/maintenance.py daily      # 매일 03:30 회차
python3 external-memory/tools/maintenance.py weekly     # 매주 일 04:00 회차
python3 external-memory/tools/maintenance.py monthly    # 매월 1일 회차
python3 external-memory/tools/maintenance.py year-end   # 12/31 연말 동결
python3 external-memory/tools/maintenance.py year-start # 1/1 프로토콜 감사 + 꺼내기 시험
python3 external-memory/tools/year_freeze.py            # 연말 동결(직접 실행)
python3 external-memory/tools/longterm_test.py          # 1·5·10·20년 전 꺼내기 시험
python3 -I external-memory/tools/chatgpt_pick.py export.zip  # ChatGPT 내보내기 → 4-AI 지시 후보(개인정보 가림)
```

규칙은 `PROTOCOL.md`(§13 보존 최소 50년·최대 100년, §14 매 지시 기록·비용 상한), 층은 `HOT.md`(세션 첫 읽기) · `WARM.md`(색인) · COLD(작업공간 memory/).

보존 구조(평문 전용): `external-memory/warm/<10년대>s/WARM-<연>.tsv` (예 `warm/2020s/WARM-2026.tsv`), 연말 동결 `external-memory/COLD/.snapshots/YEAR-YYYY/` + md5 표 `COLD/YEARS.tsv`.
