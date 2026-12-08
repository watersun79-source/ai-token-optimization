# AI Token Optimization

목표: Activepieces에서 여러 AI를 협업시키되 API 호출과 토큰을 최소화하고, 실제 검증되지 않은 실행을 완료로 보고하지 않는다.

## 현재 운영 원칙
- 기본 경로는 짧은 답변이 가능한 저비용/무료 모델부터 사용한다.
- 간단한 질문은 AI 호출 1회로 끝낸다.
- 복잡하거나 검증이 필요한 요청만 두 번째 모델로 전달한다.
- 세 번째 모델 호출은 독립적인 검증 가치가 있을 때만 허용한다.
- 최신 정보가 필요할 때만 웹 검색을 사용하고 검색 횟수를 제한한다.
- API 키와 비밀값은 GitHub에 저장하지 않는다. Activepieces의 Connections/Secrets에 보관한다.
- 샘플 테스트 성공과 실제 운영 웹훅 성공을 구분한다.

## Activepieces 플로우
이 저장소는 문서와 정적 설정 검증용이다. Activepieces 플로우의 실제 상태는 Activepieces에서 별도로 확인한다.

1. EVOLUTION MAX ULTRA: Claude 단일 호출 경로
2. ChatGPT + Gemini: OpenAI 초안 → Gemini 최종 답변
3. Gemini + Claude: Gemini 초안 → Claude 최종 검토

모델 이름/가용성 및 요금은 계정과 시점에 따라 달라질 수 있으므로 무료라고 단정하지 말고 실제 사용량과 청구 내역을 확인한다.

## 검증
`python -m unittest discover -s tests -v`

GitHub Actions는 설정 파일과 테스트를 검사한다. 이것은 Activepieces 실서비스 실행이나 AI 응답 품질을 보증하지 않는다.


## 자동 실행
GitHub Actions는 `main` 브랜치에 변경 사항이 푸시되거나 Pull Request가 열릴 때 정책 테스트를 자동 실행하도록 설정되어 있다. 실행 결과는 저장소의 Actions 탭에서 확인한다.

## 구글 코랩 · 4-AI 허브 러너
`docs/colab/pickle_hub_runner.ipynb` — 코랩에서 열어 4-AI 허브의 공용 기억(`/memory`)과 허브 요약(`/4ai/brief`)을 읽고, CPU·GPU 무거운 연산을 시험하는 노트북이다. 읽기는 공개 끝점만 쓰고 토큰·개인정보는 파일에 넣지 않는다.

원클릭: <https://colab.research.google.com/github/watersun79-source/ai-token-optimization/blob/main/docs/colab/pickle_hub_runner.ipynb>

## 병렬 워커 군단 (15종 + 마무리 2종)
`tools/workers/orchestrator.py`는 지휘자 `Pickle AI (물과태양)` 아래에서 15종 감사 워커를 병렬 실행하고 결과를 한 장으로 모은다. 마지막에 `squad_telemetry_worker` → `dashboard_worker`가 순서대로 마무리한다.

병렬 방식은 기본이 **프로세스 병렬**(코어 수만큼 동시 — GitHub 4코어/16GB 러너 기준 4슬롯)이다. 워커 대부분이 difflib·정규식·sqlite 같은 CPU 작업이라 스레드로는 GIL에 묶이기 때문이다. `--mode thread`로 되돌릴 수 있고, 프로세스 풀이 깨지면 스레드로 자동 후퇴한다. 보고서에 `runner_cores`·`runner_mem_gb`·`mode`가 함께 실린다.

| 워커 | 하는 일 |
|---|---|
| integrity_worker | MANIFEST.json SHA-256과 HOT.md 2KB 예산 검증 |
| search_worker | WARM.md 전체를 SQLite FTS5 + BM25 메모리 색인으로 만들어 검색 |
| privacy_worker | 공개 기억 파일의 전화번호·주민번호 패턴 유출 검사 |
| protocol_worker | RESTORE.md·SHARED_MEMORY.md·STATE.md·PICKLE_MEMORY.md·PROTOCOL.md 존재와 USER TONE 머리글 확인 |
| memory_reinforce_worker | WARM 항목 수·규칙 수·최근 규칙, FTS5 키워드 회수, HOT 예산, RECOVERY/PROTOCOL 존재를 교차 검증하고 기억 강화 점수(`reinforce_score`, 0~100) 계산 |
| backup_audit_worker | RECOVERY.md·PROTOCOL.md·WARM.md·HOT.md·MANIFEST.json 간 버전·날짜·해시 일관성 감사 |
| rule_conflict_worker | WARM.md 규칙의 중복·모순·끊긴 대체 참조·오래된 규칙 자동 탐지 |
| web_scout_worker | 외부 AI 에이전트 협력 엔드포인트 응답 확인(동시 3초 상한) |
| drift_worker | 해시는 맞는데 목록·포인터가 어긋난 드리프트(매니페스트 누락·HOT 끊긴 참조·오래된 대시보드) 탐지 |
| repo_scan_worker | 공개 트리 전체를 개인정보·허용 밖 이메일·과대 파일 기준으로 스캔 |
| workflow_guard_worker | `.github/workflows/*.yml`의 permissions·timeout·concurrency·pull_request_target·secrets 에코 여부 감사(워크플로 파일은 App 권한상 push 불가 → 읽기 전용 감시) |
| test_registry_worker | 모든 워커가 최소 한 시험에서 참조되는지 확인 — 시험 없는 감사가 '초록불' 뒤에 숨는 것을 막음 |
| secret_scan_worker | 저장소 전체에서 개인키·AWS/GitHub/OpenAI/Slack/Google 토큰·하드코딩 비밀번호 패턴 탐지 |
| encoding_worker | UTF-8 파손·NUL 바이트는 실패, CRLF·마지막 개행 없음·끝 공백은 정보로 보고 |
| warm_consistency_worker | WARM 색인 자체의 ID·태그 중복, 해석 불가 시각, 알 수 없는 종류, 시간 역행, 태그 커버리지 |
| squad_telemetry_worker | 워커 실행 시간·성공률·커버리지 집계, `docs/telemetry.json`에 최근 60회 이력 기록 |
| dashboard_worker | 15종 결과를 iOS 스타일 HTML 대시보드(`docs/index.html`)로 렌더링 |

실행:
`python3 tools/workers/orchestrator.py --json` — 18종 모두 `ok: true`이면 종료 코드 0. 16번째 병렬 워커 `hub_selfupdate_worker` 는 4-AI 허브 설치본이 있는 오라클에서만 허브를 저장소 main 에 맞추고, 다른 곳에서는 `not_installed` 로 넘어간다.
`python3 tools/workers/orchestrator.py --mode thread --timeout 60` — 스레드 병렬·워커 상한 지정.

