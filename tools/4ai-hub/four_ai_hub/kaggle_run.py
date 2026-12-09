# -*- coding: utf-8 -*-
"""캐글 무료 노트북(CPU · GPU 주 30시간)으로 파이썬을 돌린다 — MCP `kaggle` 이 Durable Object 를 거쳐 오라클로 보낸다.

  run     code 를 비공개 스크립트 커널로 올린다(kaggle kernels push) → slug
  status  상태 + 끝났으면 출력 로그 끝부분(kaggle kernels output)

토큰은 오라클 호기에만 둔다(GitHub · 채팅 · 로그에 쓰지 않는다). 다음 가운데 하나:
  · ~/.4ai-keys.env 에 KAGGLE_API_TOKEN=KGAT_... 와 KAGGLE_USERNAME=...   (새 API 토큰, 캐글 설정 → API Tokens)
  · ~/.4ai-keys.env 에 KAGGLE_USERNAME=... 와 KAGGLE_KEY=...              (옛 방식)
  · ~/.kaggle/kaggle.json                                                (옛 방식 파일, chmod 600)
CLI 는 browser_install.sh 가 같은 venv(~/.4ai-browser)에 깐다. 하루 RUN_DAILY_CAP 번까지.

사용량(2026-12-10): 캐글은 남은 GPU 시간을 API 로 주지 않는다. 그래서 올리는 코드 맨 앞에 한 줄(PRELUDE)을 붙여
끝날 때 실제로 돈 초를 로그에 남기고(__PK_RUN_SECS__=N), status 가 그것을 run_secs 로 돌려준다.
Worker 중계(BrowserRelay)가 GPU 실행의 run_secs 를 모아 /usage 의 kaggle_gpu_hours(허브가 돌린 몫)로 보인다.
붙인 한 줄 때문에 오류 줄 번호가 1 늘어난다(line_shift). `from __future__` 가 있는 코드에는 붙이지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters.base import load_keys  # noqa: E402

DIR = "kaggle"
RUN_DAILY_CAP = 20
CODE_MAX = 100_000
TAIL = 4000
CLI_TIMEOUT_S = 120
SLUG_RE = re.compile(r"^pickle-run-\d{8}-\d{6}$")  # 이 실행기가 만든 커널만 본다
RUN_MARK = "__PK_RUN_SECS__"
PRELUDE = ("import atexit as _pk_a, time as _pk_t; _pk_t0 = _pk_t.time(); "
           f"_pk_a.register(lambda: print('\\n{RUN_MARK}=%d' % (_pk_t.time() - _pk_t0), flush=True))\n")
RUN_SECS_RE = re.compile(RUN_MARK + r"=(\d+)")


def with_prelude(code: str) -> tuple[str, int]:
    """돈 시간을 남기는 한 줄을 붙인 코드와 밀린 줄 수. __future__ import 는 맨 앞이어야 해서 그때는 그대로."""
    if "__future__" in code:
        return code, 0
    return PRELUDE + code, 1


def run_secs(log: str) -> tuple[int | None, str]:
    """로그에서 마지막 실행 초를 꺼내고 그 표시 줄은 지운 글을 돌려준다."""
    found = RUN_SECS_RE.findall(log)
    clean = re.sub(r"\n?" + RUN_MARK + r"=\d+\n?", "\n", log) if found else log
    return (int(found[-1]) if found else None), clean


def _creds(keys: dict | None = None, home: Path | None = None) -> dict:
    """서브프로세스에 넘길 환경 변수(값은 밖으로 내지 않는다)와 사용자 이름."""
    keys = load_keys() if keys is None else keys
    home = Path(home or Path.home())
    env = {}
    user = keys.get("KAGGLE_USERNAME", "")
    if keys.get("KAGGLE_API_TOKEN"):
        env["KAGGLE_API_TOKEN"] = keys["KAGGLE_API_TOKEN"]
    if keys.get("KAGGLE_KEY") and user:
        env["KAGGLE_USERNAME"], env["KAGGLE_KEY"] = user, keys["KAGGLE_KEY"]
    kj = home / ".kaggle" / "kaggle.json"
    if not user and kj.is_file():
        try:
            user = str(json.loads(kj.read_text(encoding="utf-8")).get("username") or "")
        except (OSError, ValueError):
            user = ""
    configured = bool(env) or kj.is_file()
    return {"configured": configured and bool(user), "user": user, "env": env}


def cli(environ=None) -> str | None:
    env = os.environ if environ is None else environ
    given = env.get("FOURAI_KAGGLE_CLI")
    if given:
        return given if Path(given).exists() else None
    venv = Path(env.get("FOURAI_BROWSER_VENV") or "~/.4ai-browser").expanduser() / "bin" / "kaggle"
    if venv.exists():
        return str(venv)
    return shutil.which("kaggle")


def _run(cmd: list, extra_env: dict, run=subprocess.run, cwd=None) -> tuple[int, str]:
    env = {**os.environ, **extra_env}
    try:
        cp = run(cmd, capture_output=True, text=True, timeout=CLI_TIMEOUT_S, env=env, cwd=cwd)
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except OSError as exc:
        return 127, type(exc).__name__
    return cp.returncode, ((cp.stdout or "") + (cp.stderr or ""))[-2000:]


def _scrub(text: str, extra_env: dict) -> str:
    for v in extra_env.values():
        if v and len(v) >= 6:
            text = text.replace(v, "[secret]")
    return text


def _count_today(root: Path, now: float) -> tuple[Path, dict]:
    path = Path(root) / DIR / "runs.json"
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    day = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")
    if d.get("day") != day:
        d = {"day": day, "n": 0}
    return path, d


def run(root, args: dict, keys=None, home=None, environ=None, runner=subprocess.run,
        now: float | None = None) -> dict:
    t = time.time() if now is None else float(now)
    c = _creds(keys, home)
    if not c["configured"]:
        return {"ok": False, "error": "kaggle_not_configured",
                "hint": "오라클 ~/.4ai-keys.env 에 KAGGLE_USERNAME 과 KAGGLE_API_TOKEN(캐글 설정 → API Tokens)을 넣는다"}
    exe = cli(environ)
    if not exe:
        return {"ok": False, "error": "kaggle_cli_missing", "hint": "browser_install.sh 가 venv 에 kaggle 을 깐다"}
    code = str((args or {}).get("code") or "")
    if not code.strip() or len(code) > CODE_MAX:
        return {"ok": False, "error": "bad_code"}
    count_path, counts = _count_today(root, t)
    if counts["n"] >= RUN_DAILY_CAP:
        return {"ok": False, "error": "daily_cap", "cap": RUN_DAILY_CAP}
    slug = "pickle-run-" + datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d-%H%M%S")
    work = Path(root) / DIR / slug
    work.mkdir(parents=True, exist_ok=True)
    body, shift = with_prelude(code)
    (work / "run.py").write_text(body, encoding="utf-8")
    meta = {"id": f"{c['user']}/{slug}", "title": slug, "code_file": "run.py", "language": "python",
            "kernel_type": "script", "is_private": True, "enable_gpu": bool((args or {}).get("gpu")),
            "enable_internet": (args or {}).get("internet", True) is not False,
            "dataset_sources": [], "competition_sources": [], "kernel_sources": []}
    (work / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    rc, out = _run([exe, "kernels", "push", "-p", str(work)], c["env"], run=runner)
    out = _scrub(out, c["env"])
    if rc != 0 or ("error" in out.lower() and "successfully" not in out.lower()):
        return {"ok": False, "error": "push_failed", "detail": out.strip()[-300:]}
    counts["n"] += 1
    count_path.parent.mkdir(parents=True, exist_ok=True)
    count_path.write_text(json.dumps(counts), encoding="utf-8")
    return {"ok": True, "slug": slug, "kernel": meta["id"], "gpu": meta["enable_gpu"],
            "url": f"https://www.kaggle.com/code/{meta['id']}", "runs_today": counts["n"], "line_shift": shift,
            "next": "몇 분 뒤 kaggle {action: status, slug} 로 상태 · 출력을 본다"}


def _log_text(folder: Path) -> str:
    """kernels output 이 받아 둔 <slug>.log(JSON 배열 stream_name · data) → 글."""
    parts = []
    for p in sorted(folder.glob("*.log")):
        try:
            raw = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        try:
            rows = json.loads(raw)
            parts.append("".join(str(r.get("data", "")) for r in rows if isinstance(r, dict)))
        except ValueError:
            parts.append(raw)
    return "".join(parts)


def status(root, args: dict, keys=None, home=None, environ=None, runner=subprocess.run) -> dict:
    c = _creds(keys, home)
    if not c["configured"]:
        return {"ok": False, "error": "kaggle_not_configured"}
    exe = cli(environ)
    if not exe:
        return {"ok": False, "error": "kaggle_cli_missing"}
    slug = str((args or {}).get("slug") or "").split("/")[-1]
    if not SLUG_RE.match(slug):
        return {"ok": False, "error": "bad_slug"}
    kid = f"{c['user']}/{slug}"
    rc, out = _run([exe, "kernels", "status", kid], c["env"], run=runner)
    out = _scrub(out, c["env"])
    if rc != 0:
        return {"ok": False, "error": "status_failed", "detail": out.strip()[-300:]}
    m = re.search(r'status\s+"?([A-Za-z_.]+)"?', out)
    st = (m.group(1).split(".")[-1] if m else "unknown").lower()
    res = {"ok": True, "slug": slug, "status": st, "url": f"https://www.kaggle.com/code/{kid}"}
    if st in ("complete", "error", "cancelacknowledged", "cancelrequested"):
        folder = Path(root) / DIR / slug / "output"
        folder.mkdir(parents=True, exist_ok=True)
        rc2, out2 = _run([exe, "kernels", "output", kid, "-p", str(folder), "-o"], c["env"], run=runner)
        secs, log = run_secs(_log_text(folder))
        if secs is not None:
            res["run_secs"] = secs   # Worker 중계가 GPU 시간으로 센다
        res["output_tail"] = log[-TAIL:]
        res["files"] = sorted(p.name for p in folder.iterdir() if p.is_file())[:30]
        if rc2 != 0:
            res["output_error"] = _scrub(out2, c["env"]).strip()[-200:]
    return res
