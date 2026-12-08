# -*- coding: utf-8 -*-
"""상주 중계 워커 — 오라클 호기가 Worker(Durable Object BrowserRelay)에 WebSocket 으로 붙어 원격 브라우저 ·
캐글 · 공용 기억 메모 일을 받는다(four_ai_hub.relay). 회차의 지키미(relay.ensure)가 띄우고 지킨다.

  python3 relay_worker.py --node h1

환경: FOURAI_ROOT(기본 ~/4ai-hub) · FOURAI_KEYS(기본 ~/.4ai-keys.env: FOURAI_BRIDGE_URL · FOURAI_ORACLE_TOKEN)
끄기: FOURAI_RELAY=0. 코드가 바뀌면 스스로 다시 뜬다.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from four_ai_hub import relay as R  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--node", default=os.environ.get("FOURAI_NODE") or "h1")
    args = ap.parse_args(argv)
    if not R.enabled():
        print("relay disabled (FOURAI_RELAY=0)")
        return 0
    root = Path(os.environ.get("FOURAI_ROOT") or "~/4ai-hub").expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    lock = R.acquire_lock(root)
    if lock is None:
        print("already running")
        return 0
    os.environ["FOURAI_NODE"] = args.node
    return R.serve(root, HERE, args.node)


if __name__ == "__main__":
    sys.exit(main())
