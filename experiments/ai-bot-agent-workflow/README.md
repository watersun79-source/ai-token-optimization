# AI BOT v3.4 · 모델 호출 없는 3역할 에이전트 격리 검토

> **Draft-only / NOT INSTALLED / NOT DEPLOYED / NO_WRITE**
>
> 이 PR은 검증된 로컬 소스를 변경하지 않고 신규 격리 브랜치의 `experiments/`에 스테이징하는 **검토용 초안**이다. 실행 환경 연결·Copilot 자동 스킬 활성화·기존 예약 변경·CI 수동 실행·PR #31 수정·main 병합은 수행하지 않는다.

## 보관된 소스

`source_20261129.tar.xz`에는 기존 `ai_bot_agents_local_upgrade_20261129.zip`의 5개 **원본 바이트 그대로** 들어 있다.

- `agent_upgrade/__init__.py`
- `agent_upgrade/agent_team.py`
- `agent_upgrade/official_agent_catalog.json`
- `.github/skills/ai-bot-incremental-audit/receipt_gate.py`
- `.github/skills/ai-bot-incremental-audit/scripts/read_only_bridge.py`

`source_20261129.tar.xz` SHA-256: `ae1ca5e77b542a6f4a7497fce6c43d0f41b302d071e5a2e6466193bf51e12bb3`.
Git blob SHA-1: `980fd6ccb698819208db00130d7bceb4ac37fa1e`.

원본 전체 ZIP SHA-256: `a8cca00b13fd18f22146c3a8ae22b4070045b88ba6c69ddde82e743a67834bee`.
원본 영수증: 18/18 로컬 신규 테스트 PASS, 기존 테스트 재실행 0건. **이 아카이브에는 테스트/fixture 파일이 포함되지 않아 PR에서 18개 테스트를 재실행했다고 해석하면 안 된다.** 원본 로컬 ZIP에 테스트·fixture·영수증이 별도로 보존돼 있다. GitHub 원격 CI PASS는 이 영수증으로 증명되지 않는다.

## 검토 방식과 보호

- 격리 검토 시에만 신뢰 가능한 오프라인 공간에 압축 해제하고, 원본 ZIP의 fixtures/new_tests를 별도 복원하여 검증한다.
- 압축 안의 `.github/skills`는 실험용 보관 경로다. 저장소 루트의 `.github/skills`로 설치하거나 Copilot을 실행하지 않는다.
- ResearchBot → BuilderBot → VerifierBot은 Python 함수 3개 역할이며 외부 모델 3개가 아니다.
- LangGraph MIT 원본의 실행 흐름만 참고했고 외부 프레임워크 소스·패키지는 포함하지 않았다. 저장소 전체 라이선스 및 Copilot 호스트 권한 강제는 미검증.
- 로컬 게이트는 원시 입력의 완전성·회차 중복만 평가한다. 실제 호스트 실행·발화·트리거·Site 증거와 운영 쓰기 권한은 입증하지 않는다.
- 기존 `main`, PR #31, 예약, Site, D1, Page, 운영 플로우, API 키, 배포는 변경하지 않는다.

**Merge gate:** 원본 테스트/fixture 텍스트 리뷰, 라이선스·권한·정규 실행 원본·배포 경로 확인 전 병합 금지.
