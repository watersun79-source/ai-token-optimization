"""호기 상태 푸셔(fleet_push.py) 자동 갱신 — 2026-12-10.

~/pickle-memory/tools/fleet_push.py 는 설치 스크립트가 SSH 로 한 번 놓은 뒤로 갈아 끼울 길이 없었다.
selfupdate 크론(round · mirror, 1 · 2호기 모두)마다 설치본 허브의 fleet_push.py 와 견줘 다르면:
  1) 새 파일을 --dry-run 으로 돌려 JSON(id 가 맞는지)이 나오는지 보고
  2) 옛 파일을 fleet_push.py.bak-hub 로 남긴 뒤 바꿔 끼운다(같은 폴더 임시 파일 → os.replace).
놓인 푸셔가 없으면 새로 깔지 않는다(크론 · 토큰은 설치 스크립트 몫). 시험에 떨어진 내용은 다시 시도하지 않는다.
FOURAI_FLEET_PUSH: 대상 경로(시험용) · "0" 이면 끔. 기록은 허브 루트의 pusher.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

STATE_FILE = "pusher.json"
DEFAULT_TARGET = "~/pickle-memory/tools/fleet_push.py"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def _dry_run(src: Path) -> bool:
    try:
        out = subprocess.run([sys.executable, "-I", str(src), "--id", "probe", "--dry-run"],
                             capture_output=True, text=True, timeout=30)
        return out.returncode == 0 and json.loads(out.stdout).get("id") == "probe"
    except Exception:  # noqa: BLE001 - 무엇이 실패해도 바꿔 끼우지 않는다
        return False


def _save(root, state: dict) -> None:
    try:
        path = Path(root) / STATE_FILE
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def ensure(root, here, target: str | None = None, check=_dry_run, now: float | None = None) -> dict:
    """설치본 here/fleet_push.py 를 호기 푸셔 자리에 맞춘다 → {action: off|no_source|no_target|same|replaced|check_failed|skipped_failed|error}."""
    target = target or os.environ.get("FOURAI_FLEET_PUSH") or DEFAULT_TARGET
    if target == "0":
        return {"action": "off"}
    src = Path(here) / "fleet_push.py"
    dst = Path(target).expanduser()
    try:
        new = src.read_bytes()
    except OSError:
        return {"action": "no_source"}
    try:
        old = dst.read_bytes()
    except OSError:
        return {"action": "no_target"}
    if old == new:
        return {"action": "same"}
    sha = _sha(new)
    try:
        prev = json.loads((Path(root) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    if prev.get("failed") == sha:
        return {"action": "skipped_failed", "sha": sha}
    t = time.time() if now is None else now
    if not check(src):
        _save(root, {"failed": sha, "action": "check_failed", "at": t})
        return {"action": "check_failed", "sha": sha}
    try:
        dst.with_name(dst.name + ".bak-hub").write_bytes(old)
        tmp = dst.with_name(dst.name + ".new")
        tmp.write_bytes(new)
        os.chmod(tmp, 0o755)
        os.replace(tmp, dst)
    except OSError as exc:
        return {"action": "error", "error": type(exc).__name__}
    _save(root, {"sha": sha, "from": _sha(old), "action": "replaced", "at": t})
    return {"action": "replaced", "sha": sha}
