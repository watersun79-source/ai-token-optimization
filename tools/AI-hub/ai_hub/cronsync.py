# -*- coding: utf-8 -*-
"""정각 원탁 크론 줄을 허브가 스스로 끼운다 — SSH 없이(2026-12-12).

크론은 설치 스크립트(deploy/install_oracle.py)가 SSH 로 놓는다. 그래서 새 크론 줄 하나(정각 원탁 `ai_hub_cli.py hourly`)를
넣으려 해도 누군가 오라클에 SSH 를 해야 했다. 이제 selfupdate 크론(1호기 round · 2호기 mirror)마다 ensure() 가 본다.

  · 오라클 설치본(~/AI-hub)에서, FOURAI_NODE 가 h1 · h2 일 때만 한다. 개발 PC · 임시 트리 시험에서는 아무것도 안 한다.
  · 이미 있으면(같은 명령이 든 줄) 그대로 둔다. 없으면 지금 crontab 끝에 주석 한 줄 + 크론 한 줄만 덧붙여 `crontab -` 로
    넣고, 다시 읽어 '옛 줄 전부 + 새 두 줄'과 같은지 확인한다. 다르면 옛 내용으로 되돌린다.
  · 다른 줄은 한 글자도 바꾸지 않는다. 실패하면 하루에 한 번만 다시 해 본다(cronsync.json).
  · FOURAI_CRONSYNC=0 이면 끈다(시험 helpers 가 끈다).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

STATE_FILE = "cronsync.json"
RETRY_S = 24 * 3600
MARK = "ai_hub_cli.py hourly"
COMMENT = "# AI-hub 정각 원탁(매시 00분, LLM 호출 0) — 허브가 스스로 넣은 줄(ai_hub.cronsync)"
LINES = {
    "h1": "0 * * * * nice -n 19 timeout 240 /usr/bin/python3 $HOME/AI-hub/ai_hub_cli.py hourly "
          ">> $HOME/AI-hub/hourly.log 2>&1",
    # 2호기는 1호기가 15분 넘게 조용할 때만 대신 돈다(hourly --standby).
    "h2": "0 * * * * nice -n 19 timeout 240 /usr/bin/python3 $HOME/AI-hub/ai_hub_cli.py hourly --standby "
          ">> $HOME/AI-hub/hourly.log 2>&1",
}
_OFF = ("0", "false", "off", "no")


def _load(root) -> dict:
    try:
        d = json.loads((Path(root) / STATE_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(root, state: dict) -> None:
    try:
        path = Path(root) / STATE_FILE
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _norm(text: str) -> list[str]:
    return [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]


def _crontab_l(run) -> tuple[bool, str]:
    out = run(["crontab", "-l"], capture_output=True, text=True, timeout=20)
    if out.returncode == 0:
        return True, out.stdout or ""
    if "no crontab" in (out.stderr or "").lower():
        return True, ""
    return False, ""


def _install(run, text: str) -> bool:
    out = run(["crontab", "-"], input=text, capture_output=True, text=True, timeout=20)
    return out.returncode == 0


def ensure(root, here, node: str | None = None, home: Path | None = None, run=subprocess.run,
           environ=None, now: float | None = None) -> dict:
    """→ {action: off|not_oracle|not_installed|same|added|skipped_failed|failed|error}."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_CRONSYNC", "1")).strip().lower() in _OFF:
        return {"action": "off"}
    node = node or env.get("FOURAI_NODE") or ""
    line = LINES.get(node)
    if not line:
        return {"action": "not_oracle"}
    try:
        installed = (Path(home) if home else Path.home()) / "AI-hub"
        if Path(here).resolve() != installed.resolve():
            return {"action": "not_installed"}
    except OSError:
        return {"action": "not_installed"}
    t = time.time() if now is None else float(now)
    try:
        ok, cur = _crontab_l(run)
        if not ok:
            return {"action": "error", "error": "crontab_l"}
        if MARK in cur:
            return {"action": "same"}
        prev = _load(root)
        if prev.get("failed_at") and t - float(prev["failed_at"]) < RETRY_S:
            return {"action": "skipped_failed"}
        base = cur.rstrip("\n")
        new = (base + "\n" if base else "") + COMMENT + "\n" + line + "\n"
        if _install(run, new):
            ok2, back = _crontab_l(run)
            if ok2 and _norm(back) == _norm(new):
                _save(root, {"action": "added", "node": node, "at": t})
                return {"action": "added", "node": node}
        _install(run, cur)  # 되돌림 — 옛 내용 그대로
        _save(root, {"action": "failed", "failed_at": t, "node": node})
        return {"action": "failed"}
    except Exception as exc:  # noqa: BLE001 - 크론 손질이 회차를 막지 않는다
        return {"action": "error", "error": type(exc).__name__}
