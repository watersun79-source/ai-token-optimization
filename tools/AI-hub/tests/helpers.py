# -*- coding: utf-8 -*-
"""시험 공통 — 임시 저장소(기준본 4종)와 제출 생성기."""
from __future__ import annotations

import atexit
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
if str(HUB) not in sys.path:
    sys.path.insert(0, str(HUB))

# 시험 격리 — 시험은 실제 키 파일(~/.4ai-keys.env)을 읽지 않는다. 오라클처럼 키가 채워진 곳에서
# 시험을 돌려도 Gemini·중계를 실제로 부르지 않고, 중계 호출 간격 기록(relay-state.json)도 건드리지 않는다.
SANDBOX = Path(tempfile.mkdtemp(prefix="4ai-test-"))
atexit.register(shutil.rmtree, SANDBOX, True)

# 시험 시각 기준 — 실행 시각(분 단위로 내림). 제출 시각을 날짜로 박아 두면 허브 큐(24시간)와 제출
# 유효기간(7일)이 지나며 시험이 저절로 깨진다. 2026-12-07 14:00 KST 실측: created_at
# 2026-12-06T14:00 고정 제출이 큐에서 빠져 7개가 실패했고, 오라클 1·2호기 tests_ok 가 false 가 되며
# selfupdate 시험 관문도 막혔다. 날짜가 필요한 시험은 recent(분) 으로 이 기준에서 잰다.
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).replace(second=0, microsecond=0)


def recent(minutes: float = -1) -> str:
    """NOW 에서 minutes 분 떨어진 KST ISO 시각(음수는 과거)."""
    return (NOW + timedelta(minutes=minutes)).isoformat(timespec="seconds")
(SANDBOX / "keys.env").write_text("", encoding="utf-8")
os.environ["FOURAI_KEYS"] = str(SANDBOX / "keys.env")
os.environ["FOURAI_RELAY_STATE"] = str(SANDBOX / "relay-state.json")
os.environ["FOURAI_COPILOT_STATE"] = str(SANDBOX / "copilot-state.json")  # Copilot 하루 · 달 수도 임시 파일에
os.environ["FOURAI_WEBCHECK"] = "0"  # 시험 중 selfupdate 길이 실제 webcheck 설치(systemd · sudo)를 띄우지 않게
os.environ["FOURAI_SELFUPDATE"] = "0"  # 시험 중 `round` · `mirror` 가 실제 selfupdate 를 띄우지 않게
os.environ["FOURAI_GEMINI_WATCH"] = "0"  # 시험 중 `round` 가 실제 gemini_worker 를 끄거나 띄우지 않게
os.environ["GEMINI_KEY_FILE"] = str(SANDBOX / "no-gemini-key")  # 지키미 판정도 키가 없는 호기로
os.environ["FOURAI_RELAY_SELFTEST"] = "0"  # 회차가 실제 Chromium · 캐글 시험을 돌리지 않게
os.environ["FOURAI_RELAY"] = "0"  # 시험 중 `round` · `mirror` 가 실제 relay_worker 를 띄우지 않게
os.environ["FOURAI_BROWSER_INSTALL"] = "0"  # Chromium 설치 스크립트도 띄우지 않게
os.environ["FOURAI_BROWSER"] = "0"  # 실제 Chromium 을 부르지 않게(시험은 가짜 실행기를 꽂는다)
os.environ["FOURAI_MARKITDOWN"] = "0"  # 오라클 venv 의 실제 MarkItDown 을 부르지 않게(시험은 environ 을 직접 넘긴다)
os.environ["FOURAI_BOARD"] = "0"  # 회차가 실제 협업 판(Worker /4ai/board)의 질문을 가져가거나 닫지 않게
os.environ["FOURAI_LIGHTPANDA"] = "0"  # 호기에 깔린 실제 Lightpanda 도(시험은 FOURAI_LIGHTPANDA_BIN 에 가짜를 꽂는다)
os.environ["FOURAI_PICKLE_INBOX"] = ":root:"  # 인수인계 큐는 시험의 임시 허브 루트에 — 실제 ~/pickle-memory 를 건드리지 않게
os.environ["FOURAI_SOLO_WEB"] = "0"  # 단독 일이 맡긴 일의 웹 주소를 실제로 열지 않게(시험은 가짜 fetch 를 꽂는다)
os.environ["FOURAI_CRONSYNC"] = "0"  # 회차 · mirror 가 실제 crontab 을 건드리지 않게(ai_hub.cronsync)
os.environ["FOURAI_FLEET_PUSH"] = "0"  # 회차 · mirror 가 실제 ~/pickle-memory/tools/fleet_push.py 를 갈아 끼우지 않게
os.environ["FOURAI_REAP"] = "0"  # 회차가 실제 호스트의 프로세스를 끄지 않게(시험은 가짜 /proc · 가짜 kill 을 꽂는다)
os.environ["FOURAI_PROC_STAT"] = str(SANDBOX / "no-proc-stat")  # 회차의 steal 측정이 실제 /proc/stat 로 느림 모드를 켜지 않게
os.environ.pop("FOURAI_NODE", None)
for _name in ("FOURAI_LIVE", "FOURAI_TURN_TIMEOUT_MIN", "FOURAI_RELAY_OFF", "GEMINI_API_KEY",
              "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.pop(_name, None)

from ai_hub import memory  # noqa: E402
from ai_hub.store import HubStore  # noqa: E402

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
               refutes: str = "", actions=None, created_at: str = "") -> dict:
    ev = [{"kind": "doc", "ref": "HOT.md:4", "sha256": "a" * 16}] if evidence else []
    return {
        "agent": agent,
        "mode": mode,
        "created_at": created_at or recent(-1),
        "canonical_sha": canonical or ("c" * 64),
        "claims": [{"claim_id": f"{agent}-1", "key": key, "text": text, "status": status,
                    "confidence": confidence, "stance": stance, "refutes": refutes,
                    "evidence": ev}],
        "next_actions": actions or ["다음 회차 확인"],
    }
