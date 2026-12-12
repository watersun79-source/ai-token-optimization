# -*- coding: utf-8 -*-
"""고아 프로세스 치우기 — 주인이 죽고 남은 브라우저 · 멈춘 시험이 호기 CPU 를 먹지 않게.

왜
  2026-12-12 01:21 KST 피클이 오라클에서 고아 프로세스 19개를 치우자 steal 이 75% → 0% 로 내려갔다.
  09:02 에는 다시 75% 였다. 무료 호기(E2 Micro)는 기본 몫을 넘겨 CPU 를 쓰면 하이퍼바이저가 나머지를
  steal 로 가져간다 — 고아가 쉬지 않고 돌면 호기가 늘 굶는다.
  고아가 생기는 길: browse.render_page 가 시한에 browser_render.py 만 죽였다(subprocess.run 은 직계 자식만
  KILL). Playwright 드라이버(node)와 Chromium(Playwright 가 제 프로세스 묶음으로 띄운다)은 init 밑으로 남아
  JS 페이지를 계속 돌렸다. render_page 는 이제 묶음째 끝낸다(browse.run_group) — 이 모듈은 그래도 남은 것과
  이미 남아 있던 것을 치운다.

규칙 — 같은 사용자 프로세스만, /proc/<pid>/cmdline 으로 알아본다
  browser   Playwright Chromium(ms-playwright · headless_shell) · Playwright 드라이버(run-driver) · Lightpanda
            → 위로 올라가며 브라우저 · timeout · nice 말고는 살아 있는 부모가 없이 init 에 닿고(고아),
              BROWSER_GRACE_S(2분) 넘게 산 것. 살아 있는 browser_render.py · 다른 스크립트 밑의 브라우저는 그대로 둔다.
  stuck     python -m unittest · 4ai.py round|hourly|mirror → 고아이고 STUCK_S(30분) 넘게 산 것
            (모두 300초 안팎 시한 아래 돈다 — 30분 넘게 init 밑에 있으면 멈춘 것).
  상주 일꾼(relay_worker · gemini_worker · serve · selfupdate · 설치 스크립트)은 건드리지 않는다.

  끝내기는 SIGKILL 하나(브라우저는 이미 주인 없이 돌던 것이라 정리할 상태가 없다).
  오라클 호기(FOURAI_NODE h1 · h2)에서만 한다. 끄기: FOURAI_REAP=0. 시험은 helpers 가 끈다.

보고
  치운 게 있으면 자가 치유 기록(heal: orphan_procs → reap)에 한 줄 — brief.auto_healed 에 보인다.
  top(): 같은 사용자 프로세스 가운데 CPU 를 많이 쓴 것 셋(이름만 — 인자는 비밀이 들 수 있어 싣지 않는다).
"""
from __future__ import annotations

import os
import signal
import time
from pathlib import Path

BROWSER_GRACE_S = 120
STUCK_S = 30 * 60
MAX_KILL = 200
NODES = ("h1", "h2")
_OFF = ("0", "false", "no", "off")
_INIT_PREFIX = ("/sbin/init", "/lib/systemd/systemd", "/usr/lib/systemd/systemd", "systemd", "init")
_PASS = ("browser", "wrap")         # 고아 판정 때 지나쳐 올라가는 종류


def enabled(environ=None, node: str | None = None) -> bool:
    env = os.environ if environ is None else environ
    if str(env.get("FOURAI_REAP", "1")).strip().lower() in _OFF:
        return False
    return (node or env.get("FOURAI_NODE") or "") in NODES


def kind(cmd: str) -> str:
    """browser · render · stuck · wrap(timeout · nice · flock) · 빈 문자열(그 밖)."""
    c = (cmd or "").strip()
    low = c.lower()
    if not c:
        return ""
    if "browser_install" in low:
        return ""
    if "browser_render.py" in low:
        return "render"
    first = os.path.basename(c.split()[0])
    if first in ("timeout", "nice", "flock"):
        # 감싼 것: 그 안이 브라우저면 browser, 아니면 wrap(지나쳐 올라간다)
        inner = kind(_unwrap(c))
        return inner if inner in ("browser", "stuck", "render") else "wrap"
    if "ms-playwright" in low or "headless_shell" in low:
        return "browser"
    if "playwright" in low and "run-driver" in low:
        return "browser"
    if first == "lightpanda" or low.split()[0].endswith("/lightpanda"):
        return "browser"
    if "python" in first:
        if " -m unittest" in f" {low}":
            return "stuck"
        if "4ai.py" in low:
            words = low.split()
            for w in ("round", "hourly", "mirror"):
                if w in words:
                    return "stuck"
    return ""


def _unwrap(cmd: str) -> str:
    """timeout -k 2 30 X … · nice -n 19 X … · flock -n F X … 에서 X … 만."""
    parts = cmd.split()
    i = 1
    while i < len(parts):
        p = parts[i]
        if p.startswith("-"):
            i += 2 if p in ("-k", "-s", "-n", "--kill-after", "--signal") else 1
            continue
        if parts[0].endswith("timeout") and p.replace(".", "", 1).rstrip("smhd").isdigit():
            i += 1
            continue
        if parts[0].endswith("flock") and ("/" in p or p.endswith(".lock")) and i + 1 < len(parts):
            i += 1
            continue
        break
    return " ".join(parts[i:])


def _clk_tck() -> int:
    try:
        return int(os.sysconf("SC_CLK_TCK"))
    except (ValueError, OSError, AttributeError):
        return 100


def read_procs(proc: Path = Path("/proc"), uid: int | None = None) -> dict:
    """{pid: {ppid, cmd, start_s(부팅 뒤 초), cpu_s}} — 같은 사용자(uid) 것만 cmd 를 채운다(남의 것은 ppid 만)."""
    me = os.getuid() if uid is None else uid
    tck = _clk_tck()
    out: dict = {}
    try:
        entries = list(Path(proc).iterdir())
    except OSError:
        return out
    for d in entries:
        if not d.name.isdigit():
            continue
        try:
            stat = (d / "stat").read_text(encoding="utf-8", errors="replace")
            rest = stat[stat.rfind(")") + 2:].split()
            own = d.stat().st_uid == me
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip() if own else ""
            out[int(d.name)] = {"ppid": int(rest[1]), "own": own, "cmd": cmd,
                                "start_s": int(rest[19]) / tck, "cpu_s": (int(rest[11]) + int(rest[12])) / tck}
        except (OSError, ValueError, IndexError):
            continue
    return out


def uptime_s(path: Path = Path("/proc/uptime")) -> float | None:
    try:
        return float(Path(path).read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _is_init(p: dict | None) -> bool:
    if not p:
        return True
    c = (p.get("cmd") or "").strip()
    return (not p.get("own") and p.get("ppid") == 0) or any(c.startswith(x) for x in _INIT_PREFIX)


def orphaned(pid: int, procs: dict) -> bool:
    """브라우저 · 감싸개(timeout · nice)만 거쳐 init(1 · 0 · systemd)에 닿으면 고아."""
    seen = set()
    cur = procs.get(pid, {}).get("ppid")
    while cur not in (None, 0, 1) and cur not in seen:
        seen.add(cur)
        p = procs.get(cur)
        if p is None:
            return True  # 부모가 방금 사라졌다 — 다음 판정 때 init 밑으로 보인다
        if _is_init(p):
            return True
        if not p.get("own") or kind(p.get("cmd", "")) not in _PASS:
            return False
        cur = p.get("ppid")
    return True


def candidates(procs: dict, up: float | None, me: int | None = None) -> list[dict]:
    me = os.getpid() if me is None else me
    out = []
    if up is None:
        return out
    for pid, p in procs.items():
        if pid in (0, 1, me) or not p.get("own"):
            continue
        k = kind(p.get("cmd", ""))
        if k not in ("browser", "stuck"):
            continue
        age = up - float(p.get("start_s") or up)
        limit = BROWSER_GRACE_S if k == "browser" else STUCK_S
        if age < limit or not orphaned(pid, procs):
            continue
        out.append({"pid": pid, "kind": k, "age_s": int(age), "cpu_s": round(float(p.get("cpu_s") or 0), 1),
                    "name": label(p.get("cmd", ""))})
    out.sort(key=lambda x: -x["cpu_s"])
    return out[:MAX_KILL]


def label(cmd: str) -> str:
    """인자 없이 이름만: 실행 파일 · 파이썬이면 스크립트(.py) · -m 모듈."""
    parts = (cmd or "").split()
    if not parts:
        return "?"
    base = os.path.basename(parts[0])
    if base in ("timeout", "nice", "flock"):
        return base + ">" + label(_unwrap(cmd))
    if "python" in base:
        for i, w in enumerate(parts[1:], 1):
            if w.endswith(".py"):
                return f"{base} {os.path.basename(w)}"
            if w == "-m" and i + 1 < len(parts):
                return f"{base} -m {parts[i + 1]}"
    if "headless_shell" in base or "chrome" in base:
        t = next((w.split("=", 1)[1] for w in parts if w.startswith("--type=")), "main")
        return f"{base}:{t}"
    return base[:40]


def top(procs: dict, up: float | None, n: int = 3) -> list[dict]:
    """같은 사용자 프로세스 가운데 산 동안 CPU 를 가장 많이 쓴 n 개(평균 %)."""
    rows = []
    if up is None:
        return rows
    for pid, p in procs.items():
        if not p.get("own"):
            continue
        age = max(1.0, up - float(p.get("start_s") or up))
        rows.append({"name": label(p.get("cmd", "")), "pct": round(100.0 * float(p.get("cpu_s") or 0) / age, 1),
                     "age_s": int(age)})
    rows.sort(key=lambda r: -r["pct"])
    return rows[:n]


def reap(root=None, node: str | None = None, environ=None, proc: Path = Path("/proc"),
         uptime_path: Path = Path("/proc/uptime"), kill=os.kill, dry_run: bool = False, now: float | None = None) -> dict:
    """→ {action: off|none|reaped|dry_run, n, kinds{}, cpu_s, top[]}. 실패해도 회차를 막지 않는다."""
    env = os.environ if environ is None else environ
    node = node or env.get("FOURAI_NODE") or ""
    if not enabled(env, node):
        return {"action": "off"}
    procs = read_procs(proc)
    up = uptime_s(uptime_path)
    found = candidates(procs, up)
    out: dict = {"action": "none", "n": 0, "top": top(procs, up)}
    if not found:
        return out
    kinds: dict = {}
    killed = 0
    cpu = 0.0
    for c in found:
        if not dry_run:
            try:
                kill(c["pid"], signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                continue
        killed += 1
        cpu += c["cpu_s"]
        kinds[c["name"]] = kinds.get(c["name"], 0) + 1
    out.update({"action": "dry_run" if dry_run else "reaped", "n": killed, "kinds": kinds, "cpu_s": round(cpu, 1)})
    if killed and root is not None and not dry_run:
        try:
            from . import heal as H
            names = ", ".join(f"{k}×{v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])[:4])
            H.record(root, "orphan_procs", "reap", ok=True, detail=f"{killed} procs cpu {cpu:.0f}s · {names}",
                     node=node, now=now if now is not None else time.time())
        except Exception:  # noqa: BLE001 — 기록 실패가 회차를 막지 않는다
            pass
    return out
