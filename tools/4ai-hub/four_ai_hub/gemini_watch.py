# -*- coding: utf-8 -*-
"""상주 gemini_worker 지키기 — 1호기 10분 회차가 부른다. 죽었거나 · 멈췄거나 · 옛 코드로 돌면 다시 띄운다.

왜
  2026-12-08: 장부(#46, 03:34 KST 병합)가 gemini 호출을 세도록 바뀐 뒤에도 gemini 쓴 양이 밤새 0 이었고,
  하루 요약(#53)의 pipelines.jsonl 도 생기지 않았다. 둘 다 4/4 를 마감하는 상주 워커가 쓰는 코드라,
  워커가 바뀐 코드를 다시 읽지 않고(자기 재시작 Reloader 가 없던 시절에 띄운 프로세스) 옛 코드로 돈다는
  뜻이다. 사람이 SSH 로 다시 띄우기 전까지 그대로였다. 이제 회차가 스스로 본다.

판정(verdict)
  no_key   키 파일이 없다 — 이 호기는 워커를 돌리지 않는다(2호기). 아무것도 안 한다
  dead     워커 잠금(gemini-worker.lock)을 아무도 쥐고 있지 않다 → 띄운다
  hung     잠금은 쥐었는데 심장 박동(상태 파일 last_heartbeat)이 SILENT_S 넘게 없다 → 끝내고 띄운다
  stale    상태 파일의 코드 지문(code)이 지금 설치본과 다르고, 설치본 코드가 STALE_GRACE_S 넘게 그대로다
           (Reloader 는 90초 안에 스스로 다시 뜬다 — 그 뒤에도 다르면 Reloader 가 없는 옛 프로세스)
  ok       그 밖

안전
  · 끝내는 것은 잠금 파일에 적힌 pid 이고, /proc/<pid>/cmdline 에 gemini_worker.py 가 있을 때만이다.
  · 다시 띄우기는 COOLDOWN_S 에 한 번 — 키가 틀려 바로 죽는 워커를 10분마다 띄우지 않는다.
  · selfupdate 가 파일을 바꾸는 중(잠금)이면 기다린다.
  · 새 워커는 분리된 세션(start_new_session)으로 띄워 크론의 timeout 이 함께 죽이지 않는다.
  · 끄기: FOURAI_GEMINI_WATCH=0.
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# 상주 워커가 import 하는 코드 — 그 내용 지문(16자). gemini_worker.Reloader 와 이 지키미가 같은 것을 본다.
CODE_FILES = ("gemini_worker.py", "pickle_turn.py", "four_ai_hub/*.py", "adapters/*.py")
STATE = "gemini-worker-state.json"
LOCK = "gemini-worker.lock"
LOG = "gemini-worker.log"
MARK = "gemini-watch.json"
SILENT_S = 300        # 워커는 10초마다 박동을 적는다
STALE_GRACE_S = 600   # Reloader(30초마다 보고 60초 자리 잡기)가 넉넉히 끝났을 시간
COOLDOWN_S = 1800
_OFF = ("0", "false", "no", "off")


def code_fingerprint(here) -> str:
    h = hashlib.sha256()
    here = Path(here)
    for pattern in CODE_FILES:
        for path in sorted(here.glob(pattern)):
            try:
                h.update(str(path.relative_to(here)).encode() + b"\0" + path.read_bytes() + b"\0")
            except OSError:
                continue
    return h.hexdigest()[:16]


def code_settled_for(here, now: float) -> float:
    """설치본 코드 파일 가운데 가장 최근에 바뀐 것으로부터 지난 초."""
    newest = 0.0
    here = Path(here)
    for pattern in CODE_FILES:
        for path in here.glob(pattern):
            try:
                newest = max(newest, path.stat().st_mtime)
            except OSError:
                continue
    return now - newest if newest else 0.0


def key_file(environ=None) -> Path:
    env = os.environ if environ is None else environ
    return Path(env.get("GEMINI_KEY_FILE") or "~/.gemini_api_key").expanduser()


def _lock_held(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        import fcntl
        with open(path, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except (OSError, ImportError):
        return False


def _selfupdate_busy(code_dir: Path) -> bool:
    return _lock_held(Path(code_dir) / ".selfupdate" / "lock")


def _read(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ts(iso) -> float | None:
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.timestamp()


def check(root, code_dir, now: float | None = None, environ=None) -> dict:
    """판정만 — 아무것도 바꾸지 않는다."""
    t = time.time() if now is None else float(now)
    root, code_dir = Path(root), Path(code_dir)
    if not key_file(environ).is_file():
        return {"verdict": "no_key"}
    if not _lock_held(root / LOCK):
        return {"verdict": "dead"}
    s = _read(root / STATE)
    beat = _ts(s.get("last_heartbeat"))
    if beat is None or t - beat > SILENT_S:
        return {"verdict": "hung"}
    cur = code_fingerprint(code_dir)
    if s.get("code") != cur and code_settled_for(code_dir, t) > STALE_GRACE_S and not _selfupdate_busy(code_dir):
        return {"verdict": "stale", "running": str(s.get("code") or "?")[:16], "installed": cur}
    return {"verdict": "ok"}


def _pid_is_worker(pid: int) -> bool:
    try:
        cmd = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False
    return b"gemini_worker.py" in cmd


def _worker_pids(proc: Path = Path("/proc")) -> list[int]:
    """같은 사용자의 gemini_worker.py 프로세스(잠금 파일에 pid 가 없던 옛 워커용)."""
    out = []
    me, uid = os.getpid(), os.getuid()
    for d in proc.glob("[0-9]*"):
        try:
            pid = int(d.name)
            if pid in (me, 1) or d.stat().st_uid != uid:
                continue
            if b"gemini_worker.py" in (d / "cmdline").read_bytes():
                out.append(pid)
        except (OSError, ValueError):
            continue
    return sorted(out)


def _stop(root: Path, kill=os.kill, sleep=time.sleep, pids=None) -> str:
    """워커 프로세스에만 TERM → 5초 안에 잠금이 안 풀리면 KILL. 대상은 잠금 파일의 pid, 없으면 cmdline 으로 찾은 것."""
    try:
        pid = int((root / LOCK).read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        pid = 0
    targets = [pid] if pid > 1 and pid != os.getpid() and _pid_is_worker(pid) else (
        _worker_pids() if pids is None else list(pids))
    if not targets:
        return "not_worker"
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for t in targets:
            try:
                kill(t, sig)
            except OSError:
                pass
        for _ in range(10):
            sleep(0.5)
            if not _lock_held(root / LOCK):
                return "stopped" if sig == signal.SIGTERM else "killed"
    return "still_held"


def _start(root: Path, code_dir: Path, spawn=None) -> bool:
    spawn = spawn or subprocess.Popen
    try:
        with open(root / LOG, "a", encoding="utf-8") as log:
            spawn([sys.executable, "-B", str(code_dir / "gemini_worker.py")], cwd=str(code_dir),
                  stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        return True
    except OSError:
        return False


def ensure(root, code_dir, now: float | None = None, environ=None, spawn=None,
           kill=os.kill, sleep=time.sleep) -> dict:
    """판정하고, 필요하면 다시 띄운다. 실패해도 회차를 막지 않는다."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_GEMINI_WATCH", "1")).strip().lower() in _OFF:
        return {"action": "disabled"}
    t = time.time() if now is None else float(now)
    root, code_dir = Path(root), Path(code_dir)
    try:
        if not (code_dir / "gemini_worker.py").is_file():
            return {"action": "not_installed"}
        v = check(root, code_dir, now=t, environ=env)
        if v["verdict"] in ("ok", "no_key"):
            return {"action": "none", **v}
        mark = _read(root / MARK)
        last = mark.get("at")
        if isinstance(last, (int, float)) and 0 <= t - last < COOLDOWN_S:
            return {"action": "cooldown", **v}
        stopped = _stop(root, kill=kill, sleep=sleep) if v["verdict"] in ("hung", "stale") else "dead"
        started = _start(root, code_dir, spawn=spawn)
        rec = {"at": t, "verdict": v["verdict"], "stopped": stopped, "started": started,
               "at_iso": datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")}
        tmp = (root / MARK).with_suffix(".tmp")
        tmp.write_text(json.dumps(rec, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, root / MARK)
        return {"action": "restarted" if started else "start_failed", **v, "stopped": stopped}
    except Exception as exc:  # noqa: BLE001 - 지키미가 회차를 막지 않는다
        return {"action": "error", "error": type(exc).__name__}


def last_restart(root) -> dict | None:
    """공개용 — 마지막으로 다시 띄운 때(UTC)와 까닭. 다시 띄울 때만 바뀐다."""
    m = _read(Path(root) / MARK)
    if not m.get("verdict"):
        return None
    return {"at": str(m.get("at_iso") or "")[:25], "why": str(m.get("verdict"))[:8]}
