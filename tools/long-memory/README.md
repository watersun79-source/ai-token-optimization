# long-memory tools (mirror)

장기 기억 3층 실행기의 공개 사본입니다. 정본은 피클 작업공간 `external-memory/tools/` 이고, 이 폴더는 리셋 뒤에도 스크립트가 살아남도록 저장소에 둔 같은 내용입니다.

복구: 이 폴더를 작업공간 `external-memory/tools/` 로 복사한 뒤

```bash
python3 external-memory/tools/hot_build.py        # HOT 재생성
python3 external-memory/tools/check.py            # 일관성·속도 검사
python3 external-memory/tools/query.py "말투" --cold
python3 external-memory/tools/retrieval_test.py   # 1년 후 꺼내기 시험
python3 external-memory/tools/compact.py --learn  # 야간 압축 + 주간 학습 3줄
```

규칙은 `PROTOCOL.md`, 층은 `HOT.md`(세션 첫 읽기) · `WARM.md`(색인) · COLD(작업공간 memory/).
