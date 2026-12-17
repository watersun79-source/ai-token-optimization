# -*- coding: utf-8 -*-
"""협업 판(Worker `/4ai/board`) — 4-AI 파이프라인이 판에 올라온 질문을 같이 푼다.

2026-12-10 사용자: «서버 상태 · 모든 AI 상태 · 진행 상태를 모든 AI 가 공유하고 협업할 수 있게».
Worker 판(get_board · update_board)은 서버 · AI 넷 · 할 일을 한 장으로 보여 준다. 허브는 그 판과 이렇게 일한다.

  · 새 파이프라인을 열 때: 판에 열린 질문(kind=ask · state=todo · owner 4ai/any)이 있으면 가장 오래 기다린 것을
    이번 회차 질문으로 쓰고, 판에는 doing + "p-… 회차 질문으로 받음" 을 적는다. 없으면 예전처럼 기본 질문 차례.
  · 회차가 끝나면: 그 할 일에 결과(확정 두 줄 · 미검증 수 · 다음 할 일 하나)를 note 로 달고 done 으로 닫는다.
  · 판은 덤이다 — 실패해도 회차는 그대로 간다. 판에 닿지 못하면 10분 동안 다시 부르지 않는다.
  · 읽기는 공개 GET, 쓰기는 FOURAI_ORACLE_TOKEN(POST /4ai/board). 둘 다 FOURAI_BRIDGE_URL 이 있어야 한다.
  · FOURAI_BOARD=0 이면 끈다(시험은 helpers 가 끈다 — 실제 판을 건드리지 않게).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .bridge import _config, _request
from .store import _atomic_write

TIMEOUT = 8
COOLDOWN_S = 600
NOTE_MAX = 400
STATE_FILE = "board-state.json"


def enabled() -> bool:
    return os.environ.get("FOURAI_BOARD", "1").strip() not in ("0", "false", "off", "no")


def _mark_path(root) -> Path:
    return Path(root) / STATE_FILE


def _read_mark(root) -> dict:
    try:
        row = json.loads(_mark_path(root).read_text(encoding="utf-8"))
        return row if isinstance(row, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_mark(root, **kw) -> None:
    row = _read_mark(root)
    row.update(kw)
    try:
        _atomic_write(_mark_path(root), json.dumps(row, ensure_ascii=False, indent=2) + "\n")
    except OSError:
        pass


def _cooling(root, now: float) -> bool:
    return now - float(_read_mark(root).get("fail_at") or 0) < COOLDOWN_S


def _ok(root, status: int, data, err: str, now: float) -> bool:
    good = 200 <= status < 300 and isinstance(data, dict) and data.get("ok") is not False
    if good:
        _write_mark(root, fail_at=0, last_error=None)
    else:
        _write_mark(root, fail_at=now, last_error=(err or (data.get("error") if isinstance(data, dict) else None)
                                                  or f"http_{status}")[:60])
    return good


def pick_ask(tasks: list) -> dict | None:
    """열린 질문 가운데 가장 오래 기다린 것(같으면 번호가 작은 것)."""
    asks = [t for t in tasks or [] if isinstance(t, dict) and t.get("kind") == "ask"
            and t.get("state") == "todo" and t.get("owner") in ("4ai", "any") and t.get("title")]
    if not asks:
        return None

    def num(t):
        try:
            return int(str(t.get("id", "T0"))[1:])
        except ValueError:
            return 10 ** 9
    asks.sort(key=lambda t: (-int(t.get("ago_s") or 0), num(t)))
    return asks[0]


def question_of(task: dict) -> str:
    q = str(task.get("title") or "").strip()
    detail = str(task.get("detail") or "").strip()
    return f"{q} — {detail[:200]}" if detail else q


def take_ask(root, pipeline_id: str, keys_path=None, now: float | None = None) -> dict | None:
    """판의 질문 하나를 이번 회차 질문으로 받는다 → {"id", "question"} 또는 None."""
    if not enabled():
        return None
    url, token = _config(keys_path)
    t = time.time() if now is None else now
    if not url or not token or _cooling(root, t):
        return None
    status, data, err = _request("GET", f"{url}/4ai/board", token, timeout=TIMEOUT)
    if not _ok(root, status, data, err, t):
        return None
    task = pick_ask(data.get("tasks") or [])
    if not task:
        return None
    status, res, err = _request("POST", f"{url}/4ai/board", token, {
        "action": "update", "id": task["id"], "state": "doing", "note": f"{pipeline_id} 회차 질문으로 받음"}, timeout=TIMEOUT)
    if not _ok(root, status, res, err, t):
        return None
    _write_mark(root, took=task["id"], took_for=pipeline_id, took_at=t)
    return {"id": task["id"], "question": question_of(task)}


def _texts(items, n: int, width: int) -> list[str]:
    out = []
    for x in (items or [])[:n]:
        s = x.get("text") if isinstance(x, dict) else x
        s = " ".join(str(s or "").split())
        if s:
            out.append(s[:width] + ("…" if len(s) > width else ""))
    return out


def result_note(state: dict, pipeline_id: str = "") -> str:
    """회차 결과 한 덩이(≤400자): 확정 두 줄 · 미검증 수 · 다음 할 일 하나."""
    conf = _texts(state.get("confirmed"), 2, 120)
    unv = len(state.get("unverified") or [])
    nxt = _texts(state.get("next_actions"), 1, 90)
    parts = [f"확정: {' / '.join(conf)}" if conf else "확정 없음", f"미검증 {unv}"]
    if nxt:
        parts.append(f"다음: {nxt[0]}")
    if state.get("quorum"):
        parts.append(f"참여 {state['quorum']}")
    note = " · ".join(parts)
    if pipeline_id:
        note = f"{note} ({pipeline_id})"
    return note[:NOTE_MAX]


def finish(root, task_id: str | None, state: dict | None, pipeline_id: str = "", keys_path=None,
           now: float | None = None) -> bool:
    """회차가 끝나면 그 질문 할 일에 결과를 달고 닫는다. 실패해도 회차는 그대로다."""
    if not task_id or not enabled():
        return False
    url, token = _config(keys_path)
    if not url or not token:
        return False
    t = time.time() if now is None else now
    note = result_note(state or {}, pipeline_id)
    status, res, err = _request("POST", f"{url}/4ai/board", token,
                                {"action": "update", "id": task_id, "state": "done", "note": note}, timeout=TIMEOUT)
    ok = _ok(root, status, res, err, t)
    if ok:
        _write_mark(root, closed=task_id, closed_at=t)
    return ok


# ── 사람 · Claude Code 세션 · 오라클 셸에서 판 읽고 쓰기(ai_hub_cli.py board) ───────────────────────────
DEFAULT_URL = "https://pickle-fleet-hub.watersun79.workers.dev"


def cli_target(keys_path=None, environ=None) -> tuple[str, str, str]:
    """(url, token, who) — 슬롯 토큰(FOURAI_BOARD_TOKEN)이 있으면 그 AI 로, 없으면 오라클 토큰(허브)으로 쓴다."""
    env = os.environ if environ is None else environ
    url, oracle = _config(keys_path)
    url = (env.get("FOURAI_BRIDGE_URL") or url or DEFAULT_URL).rstrip("/")
    slot = (env.get("FOURAI_BOARD_TOKEN") or "").strip()
    if slot:
        return url, slot, "slot"
    return url, oracle, "oracle" if oracle else ""


def cli_read(url: str, fmt: str = "md") -> tuple[int, str]:
    import urllib.request
    q = "?format=md" if fmt == "md" else ""
    req = urllib.request.Request(f"{url}/4ai/board{q}", headers={"User-Agent": "pickle-AI-hub/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, resp.read(200_000).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return 0, f"board_unreachable: {type(exc).__name__}"


def cli_body(action: str, args) -> dict:
    """argparse 값 → POST /4ai/board 본문(None 은 뺀다)."""
    body = {"action": action}
    for k in ("doing", "state", "title", "detail", "kind", "owner", "id", "note", "as"):
        v = getattr(args, "as_" if k == "as" else k, None)
        if v not in (None, ""):
            body[k] = v
    return body


def cli_post(url: str, token: str, body: dict) -> tuple[int, dict | str | None, str]:
    return _request("POST", f"{url}/4ai/board", token, body, timeout=20)
