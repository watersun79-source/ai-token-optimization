# -*- coding: utf-8 -*-
"""고아 프로세스 수거 — 시한에 잘린 브라우저 · 멈춘 회차가 CPU 를 쥐고 남아 steal 을 키우는 것을 막는다.

왜 (2026-12-12 피클 #33): 01:21 KST 고아 19개를 손으로 정리하자 h1 steal 이 0% 로 떨어졌다가 09:02 에 75.9% 로 돌아왔다.
  원인 — browse.render_page 가 browser_render.py 를 subprocess.run(timeout=45) 으로 띄워, 시한이 지나면 그 파이썬 하나만
  죽였다. Playwright 드라이버(node) · Chromium(headless_shell, 자기 프로세스 묶음으로 뜬다)은 부모를 잃고 init 아래에 남는다.
  steal 이 높으면 시한 초과가 잦아지고 → 고아가 늘고 → CPU 요구가 늘어 steal 이 더 오르는 되먹임이었다.

두 겹
  kill_tree(pid)  render_page 가 시한에 걸렸을 때 — 그 프로세스의 자손 전부(다른 프로세스 묶음이어도)를 끝낸다.
  reap()          회차마다(1·2호기 10분) /proc 을 한 번 훑어, 아래 무늬 가운데 부모를 잃었고(ppid 1 · systemd)
                  시한보다 오래된 것만 자손째 끝낸다(SIGTERM → 2초 → SIGKILL). 멈춘 허브 일회성 명령은 부모와 무관하게 30분.

절대 건드리지 않는 것: 나 자신과 내 조상, 상주 워커(relay_worker · gemini_worker · ai_hub_cli.py serve), 다른 사용자 프로세스.
기록: 끈 것이 있을 때만 heal.record("orphan_reap", "reap") — 이름별 수 · 끈 프로세스가 쓴 CPU 초.
끄기: FOURAI_REAP=0. 시험: FOURAI_PROC_ROOT 로 가짜 /proc.
"""
from __future__ import annotations

import os
import signal
import time
from pathlib import Path

# (이름, cmdline 에 든 낱말(하나라도), 최소 나이 초, 부모를 잃어야만)
PATTERNS = (
    ("chromium", ("headless_shell", "chrome-linux", "chromium", "chrome_crashpad"), 300, True),
    ("pw_driver", ("playwright/driver", "run-driver"), 300, True),
    ("browser_render", ("browser_render.py",), 300, True),
    ("lightpanda", ("lightpanda",), 300, True),
    ("unittest", ("-m unittest discover",), 1500, True),
    ("hub_oneshot", ("ai_hub_cli.py round", "ai_hub_cli.py hourly", "ai_hub_cli.py selfupdate", "ai_hub_cli.py mirror",
                     "ai_hub_cli.py usage", "ai_hub_cli.py browse", "ai_hub_cli.py doctor"), 1800, False),
)
KEEP = ("relay_worker.py", "gemini_worker.py", "ai_hub_cli.py serve", "fleet_push.py")
TERM_WAIT_S = 2.0
_OFF = ("0", "false", "no", "off")


def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_REAP", "1")).strip().lower() not in _OFF


def _clk() -> int:
    try:
        return int(os.sysconf("SC_CLK_TCK")) or 100
    except (ValueError, OSError, AttributeError):
        return 100


def _uptime(proc_root: str) -> float | None:
    try:
        return float(Path(proc_root, "uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return None


def _proc(proc_root: str, pid: int, clk: int, up: float | None) -> dict | None:
    """{pid, ppid, cmd, comm, state, uid, age_s, cpu_s} — 못 읽으면 None."""
    base = Path(proc_root, str(pid))
    try:
        stat = (base / "stat").read_text()
        comm = stat[stat.index("(") + 1:stat.rindex(")")]
        rest = stat[stat.rindex(")") + 2:].split()
        state, ppid = rest[0], int(rest[1])
        utime, stime, start = int(rest[11]), int(rest[12]), int(rest[19])
        cmd = (base / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
        uid = None
        for line in (base / "status").read_text().splitlines():
            if line.startswith("Uid:"):
                uid = int(line.split()[1])
                break
    except (OSError, ValueError, IndexError):
        return None
    return {"pid": pid, "ppid": ppid, "cmd": cmd, "comm": comm, "state": state, "uid": uid,
            "age_s": (up - start / clk) if up is not None else None, "cpu_s": (utime + stime) / clk}


def snapshot(proc_root: str | None = None) -> dict[int, dict]:
    proc_root = proc_root or os.environ.get("FOURAI_PROC_ROOT") or "/proc"
    clk, up = _clk(), _uptime(proc_root)
    out: dict[int, dict] = {}
    try:
        names = os.listdir(proc_root)
    except OSError:
        return out
    for n in names:
        if n.isdigit():
            p = _proc(proc_root, int(n), clk, up)
            if p:
                out[p["pid"]] = p
    return out


def descendants(procs: dict[int, dict], pid: int) -> list[int]:
    """pid 의 자손 전부(깊이 우선, 자식이 먼저 오지 않게 부모 → 자식 순)."""
    kids: dict[int, list[int]] = {}
    for p in procs.values():
        kids.setdefault(p["ppid"], []).append(p["pid"])
    out, stack, seen = [], [pid], {pid}
    while stack:
        cur = stack.pop()
        for k in kids.get(cur, []):
            if k not in seen:
                seen.add(k)
                out.append(k)
                stack.append(k)
    return out


def _ancestors(procs: dict[int, dict], pid: int) -> set[int]:
    out, cur = set(), pid
    while cur in procs and cur not in out and cur > 1:
        out.add(cur)
        cur = procs[cur]["ppid"]
    return out


def _signal_all(pids, kill, alive, wait_s: float, sleep=time.sleep) -> int:
    """SIGTERM → wait_s 안에 안 끝난 것 SIGKILL. 끝낸(신호가 닿은) 수."""
    sent = 0
    for pid in pids:
        try:
            kill(pid, signal.SIGTERM)
            sent += 1
        except (ProcessLookupError, PermissionError, OSError):
            pass
    deadline = time.monotonic() + max(0.0, wait_s)
    left = [p for p in pids if alive(p)]
    while left and time.monotonic() < deadline:
        sleep(0.2)
        left = [p for p in left if alive(p)]
    for pid in left:
        try:
            kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    return sent


def _alive_default(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # 좀비는 죽은 것으로 본다
        st = Path("/proc", str(pid), "stat").read_text()
        return st[st.rindex(")") + 2:].split()[0] != "Z"
    except (OSError, ValueError, IndexError):
        return True


def kill_tree(pid: int, proc_root: str | None = None, kill=os.kill, alive=None,
              wait_s: float = TERM_WAIT_S, include_self: bool = True) -> int:
    """pid 와 그 자손 전부를 끝낸다(다른 프로세스 묶음 · 세션이어도). 끝낸 수."""
    procs = snapshot(proc_root)
    pids = descendants(procs, pid)
    if include_self:
        pids = [pid] + pids
    return _signal_all(pids, kill, alive or _alive_default, wait_s)


def _match(cmd: str):
    if not cmd or any(k in cmd for k in KEEP):
        return None
    for name, needles, min_age, need_orphan in PATTERNS:
        if any(n in cmd for n in needles):
            return name, min_age, need_orphan
    return None


def find_orphans(procs: dict[int, dict], me: int | None = None, uid: int | None = None) -> list[dict]:
    """수거할 뿌리 프로세스 목록 — [{pid, name, age_s, tree: [pid…], cpu_s}]."""
    me = os.getpid() if me is None else me
    uid = os.getuid() if uid is None and hasattr(os, "getuid") else uid
    protect = _ancestors(procs, me) | {me}
    roots: list[dict] = []
    taken: set[int] = set()
    for p in sorted(procs.values(), key=lambda x: x["pid"]):
        if p["pid"] in protect or p["pid"] in taken or p["state"] == "Z":
            continue
        if uid is not None and p["uid"] is not None and p["uid"] != uid:
            continue
        m = _match(p["cmd"])
        if not m:
            continue
        name, min_age, need_orphan = m
        if p["age_s"] is None or p["age_s"] < min_age:
            continue
        parent = procs.get(p["ppid"])
        orphan = p["ppid"] <= 1 or (parent is not None and parent["comm"] == "systemd")
        # 부모가 같은 무늬(예: chromium 의 렌더러)면 뿌리가 아니다 — 뿌리에서 자손째 끈다
        if parent is not None and _match(parent["cmd"]) and parent["pid"] not in protect:
            continue
        if need_orphan and not orphan:
            continue
        tree = [x for x in [p["pid"]] + descendants(procs, p["pid"]) if x not in protect]
        taken.update(tree)
        roots.append({"pid": p["pid"], "name": name, "age_s": int(p["age_s"]), "tree": tree,
                      "cpu_s": round(sum(procs[x]["cpu_s"] for x in tree if x in procs), 1)})
    return roots


def reap(root=None, node: str = "", proc_root: str | None = None, kill=os.kill, alive=None,
         wait_s: float = TERM_WAIT_S, environ=None, now: float | None = None) -> dict:
    """회차마다 한 번 — 고아를 찾아 끄고 {killed, roots, names, cpu_s} (끈 것이 있으면 heal 에 한 줄)."""
    if not enabled(environ):
        return {"action": "off"}
    procs = snapshot(proc_root)
    if not procs:
        return {"action": "no_proc"}
    roots = find_orphans(procs)
    if not roots:
        return {"action": "none", "killed": 0}
    killed = 0
    names: dict[str, int] = {}
    for r in roots:
        killed += _signal_all(r["tree"], kill, alive or _alive_default, wait_s)
        names[r["name"]] = names.get(r["name"], 0) + len(r["tree"])
    cpu_s = round(sum(r["cpu_s"] for r in roots), 1)
    out = {"action": "reaped", "killed": killed, "roots": len(roots), "names": names, "cpu_s": cpu_s}
    if root is not None and killed:
        try:
            from . import heal as H
            H.record(root, "orphan_reap", "reap", ok=True, now=now, node=node,
                     detail=" ".join(f"{k}={v}" for k, v in sorted(names.items())) + f" cpu={cpu_s:.0f}s")
        except Exception:  # noqa: BLE001 - 기록 실패가 회차를 막지 않는다
            pass
    return out


def top_cpu(prev: dict | None, procs: dict[int, dict], dt_s: float, n: int = 5) -> list[list]:
    """앞 표본({pid: [start_key, cpu_s, comm]})부터 지금까지 CPU 를 가장 많이 쓴 comm 이름 n 개 — [[comm, %], …].

    comm 은 실행 파일 이름(15자)뿐이라 인자 · 개인정보가 실리지 않는다. 둘 다에 있는 pid 만 센다(재사용 pid 는 start 로 거른다).
    """
    if not prev or dt_s <= 0:
        return []
    by: dict[str, float] = {}
    for pid, p in procs.items():
        old = prev.get(str(pid))
        if not isinstance(old, list) or len(old) != 3 or p["age_s"] is None:
            continue
        if abs(float(old[0]) - _start_key(p)) > 2:
            continue
        d = p["cpu_s"] - float(old[1])
        if d > 0:
            by[p["comm"]] = by.get(p["comm"], 0.0) + d
    ranked = sorted(by.items(), key=lambda kv: -kv[1])[:n]
    return [[k, round(100.0 * v / dt_s, 1)] for k, v in ranked if v / dt_s >= 0.005]


def _start_key(p: dict) -> float:
    """프로세스 시작 시각(부팅 기준이 아닌 벽시계 근사) — pid 재사용 구분용."""
    return round(time.time() - float(p["age_s"] or 0))


def cpu_sample(procs: dict[int, dict]) -> dict:
    return {str(pid): [_start_key(p), round(p["cpu_s"], 2), p["comm"]] for pid, p in procs.items()
            if p["age_s"] is not None}
