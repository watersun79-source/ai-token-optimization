# -*- coding: utf-8 -*-
"""oracle-webcheck(CLI + API 서버) 설치를 허브가 스스로 — SSH 없이(2026-12-13).

selfupdate 크론(1호기 round · 2호기 mirror, 10분)마다 ensure() 가 본다.
  · 오라클 설치본(~/4ai-hub)에서, FOURAI_NODE 가 h1 · h2 일 때만. 개발 PC · 임시 트리 시험에서는 아무것도 안 한다.
  · webcheck 파일 세 개(install.sh · oracle_webcheck.py · webcheck_api.py)의 지문이 지난 성공(webcheck/state.json)과
    같으면 그대로 둔다. 다르면(처음 · 코드가 바뀜) webcheck/install.sh 를 분리 실행한다(flock · timeout · nice 19).
    install.sh 가 진단 · 설치 · systemd 등록 · 검증을 하고 state.json 을 남긴다.
  · 실패하면 같은 지문은 RETRY_S(6시간)에 한 번만 다시 해 본다(webcheck-setup.json).
  · FOURAI_WEBCHECK=0 이면 끈다(시험 helpers 가 끈다).
공개: public() → hub.webcheck(상태를 게시하는 1호기), note() → 호기 보고 note(두 호기 모두, fleet_push).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

FILES = ("install.sh", "oracle_webcheck.py", "webcheck_api.py")
MARK = "webcheck-setup.json"
LOCK = "webcheck-install.lock"
RETRY_S = 6 * 3600
INSTALL_TIMEOUT_S = 1500
_OFF = ("0", "false", "off", "no")


def _read(path: Path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def fingerprint(here) -> str | None:
    h = hashlib.sha256()
    for name in FILES:
        try:
            h.update(name.encode() + b"\0" + (Path(here) / "webcheck" / name).read_bytes() + b"\0")
        except OSError:
            return None
    return h.hexdigest()[:12]


def _lock_held(path: Path) -> bool:
    try:
        import fcntl
    except ImportError:
        return False
    try:
        with open(path, "a") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(fh, fcntl.LOCK_UN)
    except OSError:
        return False
    return False


def ensure(root, here, node: str | None = None, home: Path | None = None, environ=None,
           now: float | None = None, spawn=None) -> dict:
    """→ {action: off|not_oracle|not_installed|no_files|same|installing|cooldown|started|spawn_failed|error}."""
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_WEBCHECK", "1")).strip().lower() in _OFF:
        return {"action": "off"}
    node = node or env.get("FOURAI_NODE") or ""
    if node not in ("h1", "h2"):
        return {"action": "not_oracle"}
    try:
        installed = (Path(home) if home else Path.home()) / "4ai-hub"
        if Path(here).resolve() != installed.resolve():
            return {"action": "not_installed"}
    except OSError:
        return {"action": "not_installed"}
    root, here = Path(root), Path(here)
    t = time.time() if now is None else float(now)
    try:
        fp = fingerprint(here)
        if not fp:
            return {"action": "no_files"}
        st = _read(here / "webcheck" / "state.json")
        if st.get("fp") == fp and st.get("ok"):
            return {"action": "same", "fp": fp}
        if _lock_held(root / LOCK):
            return {"action": "installing", "fp": fp}
        mark = _read(root / MARK)
        if mark.get("fp") == fp and 0 <= t - float(mark.get("at") or 0) < RETRY_S:
            return {"action": "cooldown", "fp": fp}
        (root / MARK).write_text(json.dumps({"fp": fp, "at": t, "node": node}), encoding="utf-8")
        cmd = ["flock", "-n", str(root / LOCK), "bash", str(here / "webcheck" / "install.sh"), fp]
        if shutil.which("timeout"):
            cmd = ["timeout", str(INSTALL_TIMEOUT_S)] + cmd
        if shutil.which("nice"):
            cmd = ["nice", "-n", "19"] + cmd
        spawn = spawn or subprocess.Popen
        try:
            with open(here / "webcheck" / "install.log", "a", encoding="utf-8") as fh:
                spawn(cmd, cwd=str(here), stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                      start_new_session=True)
        except OSError:
            return {"action": "spawn_failed", "fp": fp}
        return {"action": "started", "fp": fp}
    except Exception as exc:  # noqa: BLE001 - 설치 손질이 회차를 막지 않는다
        return {"action": "error", "error": type(exc).__name__}


def public(here) -> dict | None:
    """hub.webcheck — 마지막 설치 · 검증 요약(비밀값 없음). 없으면 None."""
    st = _read(Path(here) / "webcheck" / "state.json")
    if not st:
        return None
    keep = ("at", "ok", "arch", "mem_total_mb", "swap_total_mb", "sudo", "cli", "service", "listen",
            "api_nokey_http", "key_fp", "error")
    out = {k: st[k] for k in keep if k in st}
    cc, ac = st.get("cli_check") or {}, st.get("api_check") or {}
    if cc:
        out["cli_check"] = {k: cc.get(k) for k in ("rc", "http_code", "elapsed_sec", "title", "engine")}
    if ac:
        out["api_check"] = {k: ac.get(k) for k in ("http", "status", "http_code", "elapsed_sec", "title", "engine",
                                                   "error") if k in ac}
    return out


def note(st: dict) -> str:
    """호기 보고 note 한 줄 — `webcheck ok (cli 200 · api 200 · nokey 401 · systemd)`.

    시간 값은 넣지 않는다(상태가 바뀔 때만 달라지게 — Worker 는 note 가 바뀌면 KV 에 바로 쓴다).
    cli: CLI 가 성공(rc 0)이면 HTTP 코드, 아니면 fail. api: 키를 넣은 API 호출의 HTTP 코드(브라우저 확인까지 된 것만 200).
    """
    if not st:
        return ""
    cc, ac = st.get("cli_check") or {}, st.get("api_check") or {}
    cli = cc.get("http_code") if cc.get("rc") == 0 and cc.get("http_code") else "fail"
    api = ac.get("http") or "down"
    nokey = st.get("api_nokey_http") or "down"
    return (f"webcheck {'ok' if st.get('ok') else 'FAIL'} "
            f"(cli {cli} · api {api} · nokey {nokey} · {st.get('service') or 'none'})")[:160]
