#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Claude Code 상태줄 — Claude 구독의 5시간 · 주 한도를 보여 주고 4-AI 허브에 알린다(2026-12-10).

왜
  사용자 지시 "모든 ai, 서버 등등 사용량 체크해서 공유하게해" · "orca.dev 같은 것". Orca 처럼 Claude Code(2.1.80+)가
  상태줄 명령에 넘기는 JSON 의 rate_limits{five_hour, seven_day}{used_percentage, resets_at} 를 읽는다
  (사용량 끝점을 따로 부르지 않는다 — 토큰 · 요청 0). 허브 Worker 의 POST /usage/report 로 보내면
  get_usage · /usage · 대시보드 · Render 상태판의 claude_app 에 창별로 보인다.

어디서
  사용자 컴퓨터의 Claude Code(설정 ~/.claude/settings.json 의 statusLine). 설치는 USER_STEPS ⑨.

얼마나 자주
  상태줄은 1초에도 여러 번 불린다. 보내기는 15분에 한 번까지, 그것도 어느 창이 5%p 넘게 바뀌었거나
  창이 새로 시작됐을(초기화 시각이 바뀐) 때만 — Worker 도 5%p 안쪽은 KV 에 쓰지 않는다.
  보내기는 따로 띄운 자식 프로세스가 한다(상태줄은 기다리지 않는다).

비밀값
  Claude 슬롯 토큰은 ~/.4ai-claude-token(chmod 600) 또는 환경 변수 FOURAI_CLAUDE_USAGE_TOKEN 에만 둔다.
  화면 · 로그 · 상태 파일에 쓰지 않는다. 토큰이 없으면 보이기만 하고 보내지 않는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HUB = os.environ.get("FOURAI_HUB_URL", "https://pickle-fleet-hub.watersun79.workers.dev").rstrip("/")
UA = "pickle-statusline/1.0"   # Worker 는 Python-urllib 기본 UA 를 막는다
POST_EVERY_S = 900
MIN_STEP = 5
WINDOWS = (("five_hour", "5h"), ("seven_day", "7d"))


def state_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "4ai-claude-usage.json"


def token() -> str:
    t = os.environ.get("FOURAI_CLAUDE_USAGE_TOKEN", "").strip()
    if t:
        return t
    try:
        return (Path.home() / ".4ai-claude-token").read_text(encoding="utf-8").strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return ""


def windows(data: dict) -> dict:
    """{'5h': {'pct': 82.4, 'resets_at': 1796...}, '7d': {...}} — 없거나 모양이 다르면 빈 dict."""
    rl = data.get("rate_limits") if isinstance(data, dict) else None
    out = {}
    if not isinstance(rl, dict):
        return out
    for key, name in WINDOWS:
        w = rl.get(key)
        if not isinstance(w, dict):
            continue
        pct = w.get("used_percentage", w.get("utilization"))
        if isinstance(pct, (int, float)) and 0 <= pct <= 100:
            out[name] = {"pct": round(float(pct), 1), "resets_at": w.get("resets_at")}
    return out


def line(data: dict, wins: dict) -> str:
    model = ((data.get("model") or {}).get("display_name") if isinstance(data, dict) else None) or "Claude"
    parts = [str(model)]
    for _, name in WINDOWS:
        if name in wins:
            parts.append(f"{name} {wins[name]['pct']:g}%")
    return " · ".join(parts)


def should_post(wins: dict, last: dict, now: float) -> bool:
    if not wins:
        return False
    if now - float(last.get("at") or 0) < POST_EVERY_S:
        return False
    prev = last.get("wins") or {}
    for name, w in wins.items():
        p = prev.get(name)
        if not p or str(p.get("resets_at")) != str(w.get("resets_at")):
            return True   # 처음이거나 창이 새로 시작됐다
        if abs(float(p.get("pct", 0)) - float(w["pct"])) >= MIN_STEP:
            return True
    return False


def body(wins: dict) -> dict:
    return {"rate_limits": {key: {"used_percentage": wins[name]["pct"], "resets_at": wins[name]["resets_at"]}
                            for key, name in WINDOWS if name in wins},
            "note": "Claude Code 상태줄"}


def post(payload: dict, tok: str, opener=urllib.request.urlopen) -> int:
    req = urllib.request.Request(HUB + "/usage/report", data=json.dumps(payload).encode("utf-8"), method="POST",
                                 headers={"content-type": "application/json", "authorization": "Bearer " + tok,
                                          "user-agent": UA})
    try:
        with opener(req, timeout=8) as r:
            return int(getattr(r, "status", 200))
    except Exception:  # noqa: BLE001 - 보내기 실패가 상태줄을 막지 않는다
        return 0


def spawn(payload: dict) -> None:
    """자식 프로세스가 보낸다 — 상태줄은 바로 끝난다."""
    kw = {"stdin": subprocess.PIPE, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    try:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--post"], **kw)
        p.stdin.write(json.dumps(payload).encode("utf-8"))
        p.stdin.close()
    except OSError:
        pass


def main(argv=None, stdin=None, now=None, spawner=spawn) -> int:
    argv = sys.argv[1:] if argv is None else argv
    stdin = sys.stdin if stdin is None else stdin
    if argv[:1] == ["--post"]:
        tok = token()
        if tok:
            try:
                post(json.loads(stdin.read() or "{}"), tok)
            except ValueError:
                pass
        return 0
    try:
        data = json.loads(stdin.read() or "{}")
    except ValueError:
        data = {}
    wins = windows(data)
    print(line(data, wins))
    t = time.time() if now is None else now
    sp = state_path()
    try:
        last = json.loads(sp.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if token() and should_post(wins, last, t):
        try:
            sp.parent.mkdir(parents=True, exist_ok=True)
            sp.write_text(json.dumps({"at": t, "wins": wins}), encoding="utf-8")   # 먼저 적어 겹쳐 띄우지 않는다
        except OSError:
            return 0
        spawner(body(wins))
    return 0


if __name__ == "__main__":
    sys.exit(main())
