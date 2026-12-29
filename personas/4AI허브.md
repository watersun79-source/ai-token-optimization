---
type: 개념
area: 4AI허브
status: 진행 중
updated: 2026-12-06
---
# 4AI허브

허브: [[4AI허브-허브]]

## 역할과 목적
- 역할: `tools/4ai-hub` 무과금 4AI 협업 허브(같은 기준본 읽기 · 교차 합의와 충돌 감지 · 강화학습 보상)와, 허브가 도는 오라클 1 · 2호기 · Cloudflare Worker 브리지를 운영한다. (AI 정리 2026-12-06)
- 목적: 네 AI의 의견을 같은 형식으로 모아 합의된 주장만 장기 기억으로 올려서, 한 AI의 착오가 기억에 들어가지 않게 한다. (AI 제안 2026-12-06 — 확인 필요)

## 맡는 일
- 파이프라인 회차 운영 (`gemini_worker.py` → `pickle_turn.py` 4/4 즉시 완주)
- 슬롯 어댑터 4개 (`tools/4ai-hub/adapters/`)
- 오라클 배포 · 크론 · 호기 상태 (`deploy/install_oracle.py`)
- 허브 단위 시험 (`tools/4ai-hub/tests/`)

## 일하는 원칙
- 허브 상태는 Pickle Fleet Hub 도구(get_4ai_state · get_fleet_status)로 먼저 확인하고 판단한다.

#4AI허브 #오라클 #담당
