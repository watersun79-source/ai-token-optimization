# -*- coding: utf-8 -*-
"""피클 인수인계 큐 — 피클 AI 의 하루 한도가 바닥나도 오라클이 본 일을 잃지 않고 쌓아 둔다.

왜
  피클이 쉬는 동안(토큰 0%)에도 1 · 2호기는 회차 · 의사 · 자가 치유 · 하루 요약을 계속 돌린다. 그 결과를
  피클이 다음 세션에서 한 번(get_4ai_brief)에 받아 가도록, 각 호기가 자기 큐에 적어 둔다.

무손실
  · 항목은 순번(seq)이 붙고 피클이 받았다고(ack) 할 때까지 지우지 않는다.
  · 같은 일(key)이 되풀이되면 새 줄 대신 그 항목의 횟수(n) · 마지막 시각(last)을 올린다 — 정보는 남고 줄은 늘지 않는다.
  · 상한(CAP)을 넘으면 info 항목부터 오래된 것을 덜고 dropped 에 센다(공개 상태에 보인다). warn · critical 은 덜지 않는다.

어디에
  FOURAI_PICKLE_INBOX → ~/pickle-memory/inbox-for-pickle.json(그 폴더가 있으면) → <허브 루트>/inbox-for-pickle.json.
  ~/pickle-memory/repo(저장소 사본) 밖이라 커밋되지 않는다. 개인정보 · 비밀값은 넣지 않는다(코드 · 짧은 글만, 개인정보 치환).

공개(hub.pickle_inbox → /4ai/brief 의 pickle_inbox)
  · items: 아직 안 받은 것 중 가장 오래된 PUBLIC_ITEMS 개(순번이 이어진 묶음) — ack_upto 는 그 묶음의 마지막 순번.
    피클이 ack_upto 까지 받으면 보지 못한 항목은 하나도 지워지지 않는다(무손실). 다음 세션에 다음 묶음이 보인다.
  · urgent: 그 묶음 밖의 warn · critical(최대 URGENT_ITEMS) — 오래된 info 뒤에 위급이 묻히지 않게. 받기는 다음 묶음에서.
  · by_level: 안 받은 전체의 수준별 수.

받기(ack)
  · 피클: MCP ack_pickle_inbox {node, seq=ack_upto} → Worker KV 4ai:pickle_ack → 회차 · 베끼기가 /4ai/health 에서 읽어 지운다.
  · 사람 · 피클 SSH: python3 ~/AI-hub/ai_hub_cli.py inbox [--ack <seq>]
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

FILE = "inbox-for-pickle.json"
CAP = 1000
PUBLIC_ITEMS = 6
URGENT_ITEMS = 3
TEXT_MAX = 140
ROOT = ":root:"  # FOURAI_PICKLE_INBOX 가 이 값이면 허브 루트의 파일(시험 격리 — 실제 ~/pickle-memory 를 건드리지 않게)
LEVELS = ("info", "warn", "critical")


def path_for(root, environ=None) -> Path:
    env = os.environ if environ is None else environ
    v = str(env.get("FOURAI_PICKLE_INBOX") or "").strip()
    if v == ROOT:
        return Path(root) / FILE
    if v:
        return Path(v).expanduser()
    home = Path("~/pickle-memory").expanduser()
    return home / FILE if home.is_dir() else Path(root) / FILE


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def _clean(text) -> str:
    out = " ".join(str(text or "").split())[:TEXT_MAX * 2]
    try:
        from .schema import scrub
        out, _n = scrub(out)
    except Exception:  # noqa: BLE001
        pass
    return str(out)[:TEXT_MAX]


def _empty(node: str) -> dict:
    return {"version": 1, "node": node, "next_seq": 1, "acked": 0, "dropped": 0, "items": []}


class _Locked:
    """같은 호기의 여러 프로세스(회차 · 상주 워커 · 의사)가 함께 쓰지 않게 — 파일 잠금."""

    def __init__(self, path: Path):
        self.path = path
        self.fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path.with_suffix(".lock"), "a")
        try:
            import fcntl
            fcntl.flock(self.fh, fcntl.LOCK_EX)
        except (ImportError, OSError):
            pass
        return self

    def __exit__(self, *a):
        try:
            self.fh.close()
        except OSError:
            pass
        return False


def load(path: Path, node: str = "") -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("items"), list):
            return d
    except (OSError, ValueError):
        pass
    return _empty(node)


def _save(path: Path, d: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _trim(d: dict) -> None:
    over = len(d["items"]) - CAP
    if over <= 0:
        return
    drop = [i for i, it in enumerate(d["items"]) if it.get("level") == "info"][:over]
    keep = set(range(len(d["items"]))) - set(drop)
    d["items"] = [it for i, it in enumerate(d["items"]) if i in keep]
    d["dropped"] = int(d.get("dropped") or 0) + len(drop)


def push(root, kind: str, key: str, text: str, level: str = "info", node: str = "",
         now: float | None = None, environ=None) -> dict | None:
    """한 항목을 쌓는다(같은 key 가 아직 안 받은 채 있으면 횟수만 올린다). 실패해도 부른 쪽을 막지 않는다."""
    t = time.time() if now is None else float(now)
    node = node or os.environ.get("FOURAI_NODE", "")
    try:
        path = path_for(root, environ)
        with _Locked(path):
            d = load(path, node)
            if node:
                d["node"] = node
            level = level if level in LEVELS else "info"
            for it in d["items"]:
                if it.get("key") == key:
                    it["n"] = int(it.get("n") or 1) + 1
                    it["last"] = _iso(t)
                    it["text"] = _clean(text)
                    if LEVELS.index(level) > LEVELS.index(it.get("level", "info")):
                        it["level"] = level
                    _save(path, d)
                    return it
            item = {"seq": int(d.get("next_seq") or 1), "at": _iso(t), "kind": str(kind)[:16],
                    "key": str(key)[:80], "level": level, "text": _clean(text), "n": 1}
            d["next_seq"] = item["seq"] + 1
            d["items"].append(item)
            _trim(d)
            _save(path, d)
            return item
    except Exception:  # noqa: BLE001 - 인수인계 기록이 회차 · 의사를 막지 않는다
        return None


def ack(root, upto_seq, environ=None) -> int:
    """seq 이하를 받은 것으로 지운다 — 지운 수."""
    try:
        upto = int(upto_seq)
    except (TypeError, ValueError):
        return 0
    try:
        path = path_for(root, environ)
        if not path.exists():
            return 0
        with _Locked(path):
            d = load(path)
            before = len(d["items"])
            d["items"] = [it for it in d["items"] if int(it.get("seq") or 0) > upto]
            d["acked"] = max(int(d.get("acked") or 0), min(upto, int(d.get("next_seq") or 1) - 1))
            if len(d["items"]) != before:
                _save(path, d)
            return before - len(d["items"])
    except Exception:  # noqa: BLE001
        return 0


def _row(it: dict) -> dict:
    return {"seq": it["seq"], "at": it.get("at"), "kind": it.get("kind"), "level": it.get("level"),
            "text": it.get("text"), "n": it.get("n", 1)}


def public(root, environ=None) -> dict | None:
    """공개 상태 hub.pickle_inbox — 항목이 생기거나 · 되풀이 횟수가 오르거나 · 받을 때만 바뀐다."""
    path = path_for(root, environ)
    if not path.exists():
        return None
    d = load(path)
    items = sorted(d.get("items") or [], key=lambda it: int(it.get("seq") or 0))
    head = items[:PUBLIC_ITEMS]
    shown = {it["seq"] for it in head}
    urgent = [it for it in items if it["seq"] not in shown and it.get("level") in ("warn", "critical")]
    urgent.sort(key=lambda it: (-LEVELS.index(it.get("level", "info")), -int(it.get("seq") or 0)))
    by_level: dict = {}
    for it in items:
        by_level[it.get("level", "info")] = by_level.get(it.get("level", "info"), 0) + 1
    # 호기를 모르는 프로세스(분리돼 뜬 selfupdate)만 쌓았으면 node 가 비어 있다 — 게시하는 회차의 호기로 채워
    # 피클이 ack_pickle_inbox {node} 를 바로 보낼 수 있게(2026-12-08 첫 배포 항목이 node=null 로 게시됐다).
    return {"node": d.get("node") or os.environ.get("FOURAI_NODE") or None, "pending": len(items), "by_level": by_level,
            "ack_upto": head[-1]["seq"] if head else None,
            "acked": int(d.get("acked") or 0), "dropped": int(d.get("dropped") or 0),
            "items": [_row(it) for it in head], "urgent": [_row(it) for it in urgent[:URGENT_ITEMS]]}


def listing(root, environ=None) -> dict:
    """CLI(ai_hub_cli.py inbox) — 안 받은 것 전부(오래된 순)."""
    d = load(path_for(root, environ))
    return {"path": str(path_for(root, environ)), "node": d.get("node") or None,
            "acked": int(d.get("acked") or 0), "dropped": int(d.get("dropped") or 0),
            "items": sorted(d.get("items") or [], key=lambda it: int(it.get("seq") or 0))}
