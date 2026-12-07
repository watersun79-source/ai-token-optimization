# -*- coding: utf-8 -*-
"""고장 판정 — 어느 곳이 살아 있는지만 보고, 누가 무엇을 맡을지 정한다. 같은 입력이면 늘 같은 답.

살핌 대상: h1·h2(오라클), worker(Cloudflare), neon(공용 저장소), github(저장소·Actions).

원칙
  · 허브 본체는 언제나 한 곳만: h1 → h2 → GitHub Actions(최소 모드) 순. 둘이 동시에 맡는 답은 없다.
  · 정문(즉시 작업)은 worker, 없으면 허브를 맡은 오라클이 직접 받는다.
  · 기록은 neon, 없으면 허브 호기의 로컬 보낼 기록(outbox)에 쌓았다가 복구 뒤 몰아서 반영.
  · 지휘자 교체는 neon(한 곳에서 원자적으로 바뀌는 저장소)이 살아 있을 때만.
    neon 이 없으면 지금 지휘자를 그대로 둔다 — 두 지휘자가 생기는 것보다 잠시 못 바꾸는 게 낫다.
"""
from __future__ import annotations

NODES = ("h1", "h2", "worker", "neon", "github")
SILENCE_S = 1200  # 20분 — 허브의 기존 침묵 판정과 같은 값


def up_from_ages(ages: dict, silence_s: float = SILENCE_S) -> dict[str, bool]:
    """마지막 소식 뒤 경과 초(없으면 None) → 살아 있음 여부."""
    return {n: (ages.get(n) is not None and float(ages[n]) < silence_s) for n in NODES}


def plan(up: dict) -> dict:
    up = {n: bool(up.get(n, False)) for n in NODES}
    down = [n for n in NODES if not up[n]]

    if up["h1"]:
        hub = "h1"
    elif up["h2"]:
        hub = "h2"
    elif up["github"]:
        hub = "github_actions"
    else:
        hub = None

    if up["worker"]:
        front = "worker"
    elif hub in ("h1", "h2"):
        front = f"{hub}_local"
    else:
        front = None

    if up["neon"]:
        store = "neon"
    elif hub in ("h1", "h2"):
        store = f"{hub}_outbox"
    elif up["github"]:
        store = "github"
    else:
        store = None

    if hub is None:
        mode = "manual"
    elif hub == "github_actions":
        mode = "minimal"
    elif down:
        mode = "degraded"
    else:
        mode = "normal"

    notes = []
    if hub == "h2":
        notes.append("h1 침묵 — h2 가 허브 본체를 맡는다")
    if hub == "github_actions":
        notes.append("오라클 두 대 침묵 — GitHub Actions 가 매시 최소 허브(읽기·검증·기록)만 돈다")
    if store and store.endswith("_outbox"):
        notes.append("neon 침묵 — 기록을 로컬에 쌓고 복구 뒤 번호 순서로 다시 반영한다")
    if not up["neon"]:
        notes.append("지휘자 교체 멈춤 — 지금 지휘자 유지")
    if hub is None:
        notes.append("전부 침묵 — 어느 AI 든 GitHub 의 RESTORE.md·LIFELINE.md 로 다시 시작(사람이 깨움)")
    if not up["github"]:
        notes.append("github 침묵 — 코드 업데이트·정본 게시 멈춤, 로컬 사본으로 계속")

    return {
        "mode": mode,
        "hub": hub,
        "front": front,
        "store": store,
        "conductor_change_allowed": up["neon"],
        # 업데이트는 2호기에서 시험한 뒤 1호기에 적용하므로 두 호기와 저장소가 모두 살아 있어야 한다.
        "updates_allowed": up["github"] and up["h1"] and up["h2"],
        "down": down,
        "notes": notes,
    }
