# -*- coding: utf-8 -*-
"""시험 공통 — 임시 저장소(기준본 4종)와 제출 생성기."""
from __future__ import annotations

import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
if str(HUB) not in sys.path:
    sys.path.insert(0, str(HUB))

# 시험 격리 — 시험은 실제 키 파일(~/.4ai-keys.env)을 읽지 않는다. 오라클처럼 키가 채워진 곳에서
# 시험을 돌려도 Gemini·중계를 실제로 부르지 않고, 중계 호출 간격 기록(relay-state.json)도 건드리지 않는다.
SANDBOX = Path(tempfile.mkdtemp(prefix="4ai-test-"))
atexit.register(shutil.rmtree, SANDBOX, True)
(SANDBOX / "keys.env").write_text("", encoding="utf-8")
os.environ["FOURAI_KEYS"] = str(SANDBOX / "keys.env")
os.environ["FOURAI_RELAY_STATE"] = str(SANDBOX / "relay-state.json")
os.environ["FOURAI_SELFUPDATE"] = "0"  # 시험 중 `round` · `mirror` 가 실제 selfupdate 를 띄우지 않게
for _name in ("FOURAI_LIVE", "FOURAI_TURN_TIMEOUT_MIN", "FOURAI_RELAY_OFF", "GEMINI_API_KEY",
              "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.pop(_name, None)

from four_ai_hub import memory  # noqa: E402
from four_ai_hub.store import HubStore  # noqa: E402

HOT = """USER TONE: 반말·털털한 낮은 톤.
# HOT
- 공용 기억 HOT 은 2048바이트 이하.
- 전화·문자·메일 발송과 결제는 사람 허락이 먼저다.
- 4-AI 허브는 오라클 1·2호기에서 돈다.
"""

WARM = """# WARM
W-0001|2026-12-06T14:00:00+09:00|rule|서버 작업은 서버끼리 한다|notes/x#L1
W-0002|2026-12-06T14:01:00+09:00|fact|오라클 1호기 역할은 기억 무결성이다|notes/x#L2
"""

RESTORE = """# RESTORE
1. RESTORE.md
2. SHARED_MEMORY.md
3. ALL_MEMORY.md
말투는 USER TONE 첫 줄을 따른다.
"""


def make_repo(tmp: Path) -> Path:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "HOT.md").write_text(HOT, encoding="utf-8")
    (tmp / "WARM.md").write_text(WARM, encoding="utf-8")
    (tmp / "RESTORE.md").write_text(RESTORE, encoding="utf-8")
    (tmp / "SHARED_MEMORY.md").write_text("# SHARED\n", encoding="utf-8")
    return tmp


def make_store(tmp: Path) -> HubStore:
    repo = make_repo(tmp / "repo")
    root = tmp / "hub"
    store = HubStore(root)
    store.config_path.write_text(json.dumps({"repo": str(repo)}), encoding="utf-8")
    return store


def submission(agent: str, key: str = "k.one", text: str = "HOT 은 2048바이트 이하를 유지한다",
               status: str = "확정", confidence: float = 0.9, stance: str = "support",
               mode: str = "live", canonical: str = "", evidence: bool = True,
               refutes: str = "", actions=None) -> dict:
    ev = [{"kind": "doc", "ref": "HOT.md:4", "sha256": "a" * 16}] if evidence else []
    return {
        "agent": agent,
        "mode": mode,
        "created_at": "2026-12-06T14:00:00+09:00",
        "canonical_sha": canonical or ("c" * 64),
        "claims": [{"claim_id": f"{agent}-1", "key": key, "text": text, "status": status,
                    "confidence": confidence, "stance": stance, "refutes": refutes,
                    "evidence": ev}],
        "next_actions": actions or ["다음 회차 확인"],
    }
