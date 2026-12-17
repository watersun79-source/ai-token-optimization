# -*- coding: utf-8 -*-
"""고아 수거(ai_hub.reaper) — 가짜 /proc 과 가짜 kill 로만. 실제 프로세스는 건드리지 않는다."""
import json
import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401 - 시험 환경(FOURAI_REAP=0 등)

from ai_hub import browse as BR
from ai_hub import heal as H
from ai_hub import reaper as RP

CLK = 100
UPTIME = 100000.0


def mkproc(root: Path, pid: int, ppid: int, cmd: str, age_s: float, comm: str = "", cpu_ticks: int = 0,
           uid: int = 1000, state: str = "S"):
    d = root / str(pid)
    d.mkdir(parents=True)
    start = int((UPTIME - age_s) * CLK)
    comm = comm or (cmd.split()[0].rsplit("/", 1)[-1][:15] if cmd else "x")
    fields = [state, str(ppid)] + ["0"] * 9 + [str(cpu_ticks), "0"] + ["0"] * 6 + [str(start)]
    (d / "stat").write_text(f"{pid} ({comm}) " + " ".join(fields) + "\n")
    (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode())
    (d / "status").write_text(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")


class FakeProc:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "uptime").write_text(f"{UPTIME} 1.0\n")

    def add(self, *a, **k):
        mkproc(self.root, *a, **k)
        return self

    def close(self):
        self.tmp.cleanup()


class ReaperTest(unittest.TestCase):
    def setUp(self):
        self.p = FakeProc()
        self.addCleanup(self.p.close)
        sysconf = mock.patch.object(RP, "_clk", return_value=CLK)
        sysconf.start()
        self.addCleanup(sysconf.stop)

    def build_host(self):
        # init · cron · 상주 워커 · 지금 도는 회차(나) · 시한에 잘려 남은 브라우저 사슬 · 젊은 정상 렌더
        (self.p.add(1, 0, "/sbin/init", 900000, comm="systemd")
               .add(300, 1, "/usr/sbin/cron -f", 90000, comm="cron")
               .add(400, 1, "/usr/bin/python3 /home/u/AI-hub/relay_worker.py", 90000)
               .add(401, 1, "/usr/bin/python3 /home/u/AI-hub/gemini_worker.py", 90000)
               .add(402, 1, "/usr/bin/python3 /home/u/AI-hub/ai_hub_cli.py serve --port 8788", 90000)
               .add(500, 300, "/bin/sh -c nice -n 19 timeout 300 python3 $HOME/AI-hub/ai_hub_cli.py round --pipeline", 30)
               .add(501, 500, "timeout 300 /usr/bin/python3 /home/u/AI-hub/ai_hub_cli.py round --pipeline", 30)
               .add(502, 501, "/usr/bin/python3 /home/u/AI-hub/ai_hub_cli.py round --pipeline", 30)
               # 고아: 드라이버(node) — 그 아래 Chromium · 렌더러
               .add(600, 1, "/home/u/.4ai-browser/lib/playwright/driver/node cli.js run-driver", 4000,
                    comm="node", cpu_ticks=50000)
               .add(601, 600, "/home/u/.cache/ms-playwright/chromium_headless_shell-1/chrome-linux/headless_shell --headless",
                    3990, comm="headless_shell", cpu_ticks=200000)
               .add(602, 601, "/home/u/.cache/ms-playwright/chromium_headless_shell-1/chrome-linux/headless_shell --type=renderer",
                    3990, comm="headless_shell", cpu_ticks=300000)
               # 고아지만 젊다(5분 안) — 아직 두지 않는다
               .add(700, 1, "/home/u/.cache/ms-playwright/chrome-linux/headless_shell --headless", 60, comm="headless_shell")
               # 정상: 상주 relay 아래에서 도는 렌더(부모가 살아 있다)
               .add(800, 400, "/home/u/.4ai-browser/bin/python -I /home/u/AI-hub/browser_render.py", 900)
               .add(801, 800, "/home/u/.cache/ms-playwright/chrome-linux/headless_shell", 890, comm="headless_shell")
               # 멈춘 일회성 회차(부모는 살아 있어도 30분 넘음)
               .add(900, 300, "/bin/sh -c nice -n 19 timeout 900 python3 $HOME/AI-hub/ai_hub_cli.py selfupdate", 7200)
               .add(901, 900, "/usr/bin/python3 /home/u/AI-hub/ai_hub_cli.py selfupdate", 7200, cpu_ticks=1000)
               # 다른 사용자 Chromium 은 건드리지 않는다
               .add(950, 1, "/opt/chrome-linux/chromium --headless", 9000, uid=0, comm="chromium")
               # 좀비
               .add(960, 1, "/home/u/.cache/chrome-linux/headless_shell", 9000, state="Z", comm="headless_shell"))

    def test_find_orphans_picks_only_stale_orphan_trees(self):
        self.build_host()
        procs = RP.snapshot(str(self.p.root))
        roots = RP.find_orphans(procs, me=502, uid=1000)
        got = {r["pid"]: (r["name"], sorted(r["tree"])) for r in roots}
        self.assertEqual(got, {600: ("pw_driver", [600, 601, 602]),
                               900: ("hub_oneshot", [900, 901])})
        driver = next(r for r in roots if r["pid"] == 600)
        self.assertEqual(driver["cpu_s"], 5500.0)  # (50000+200000+300000)/100

    def test_never_touches_self_ancestors_or_daemons(self):
        self.build_host()
        procs = RP.snapshot(str(self.p.root))
        # 내가 오래된 selfupdate 안에서 돌고 있다면 그 사슬은 보호된다
        roots = RP.find_orphans(procs, me=901, uid=1000)
        pids = {x for r in roots for x in r["tree"]}
        self.assertNotIn(900, pids)
        self.assertNotIn(901, pids)
        for keep in (1, 300, 400, 401, 402, 500, 501, 502, 700, 800, 801, 950, 960):
            self.assertNotIn(keep, pids)

    def test_reap_sends_term_then_kill_and_records_heal(self):
        self.build_host()
        sent = []
        alive = {600, 601, 602, 900, 901}

        def kill(pid, sig):
            sent.append((pid, sig))
            if sig == signal.SIGTERM and pid != 602:  # 렌더러 하나는 TERM 을 무시한다
                alive.discard(pid)
            if sig == signal.SIGKILL:
                alive.discard(pid)

        with tempfile.TemporaryDirectory() as hub, mock.patch.object(os, "getpid", return_value=502), \
                mock.patch.object(os, "getuid", return_value=1000):
            out = RP.reap(hub, node="h1", proc_root=str(self.p.root), kill=kill, alive=lambda p: p in alive,
                          wait_s=0.01, environ={})
            rows = H._rows(hub)
        self.assertEqual(out["action"], "reaped")
        self.assertEqual(out["killed"], 5)
        self.assertEqual(out["names"], {"pw_driver": 3, "hub_oneshot": 2})
        self.assertIn((602, signal.SIGKILL), sent)
        self.assertNotIn((600, signal.SIGKILL), sent)
        self.assertEqual(rows[-1]["code"], "orphan_reap")
        self.assertIn("pw_driver=3", rows[-1]["detail"])

    def test_off_switch_and_empty(self):
        self.assertEqual(RP.reap(None, proc_root=str(self.p.root), environ={"FOURAI_REAP": "0"})["action"], "off")
        self.p.add(1, 0, "/sbin/init", 900000, comm="systemd")
        with mock.patch.object(os, "getpid", return_value=1):
            self.assertEqual(RP.reap(None, proc_root=str(self.p.root), environ={})["action"], "none")

    def test_kill_tree_reaches_other_process_groups(self):
        self.build_host()
        sent = []
        n = RP.kill_tree(800, proc_root=str(self.p.root), kill=lambda p, s: sent.append((p, s)),
                         alive=lambda p: False, wait_s=0)
        self.assertEqual(n, 2)
        self.assertEqual([p for p, _ in sent], [800, 801])

    def test_top_cpu_by_comm(self):
        self.build_host()
        procs = RP.snapshot(str(self.p.root))
        prev = RP.cpu_sample(procs)
        prev["601"][1] -= 300.0   # 600초 동안 headless_shell 이 300초
        prev["901"][1] -= 6.0
        prev["700"][0] -= 1000    # pid 재사용(시작 시각이 다름)은 세지 않는다
        top = RP.top_cpu(prev, procs, 600.0)
        self.assertEqual(top[0], ["headless_shell", 50.0])
        self.assertEqual(top[1], ["python3", 1.0])
        self.assertEqual(RP.top_cpu(None, procs, 600), [])


class RenderTimeoutKillsTree(unittest.TestCase):
    def test_timeout_kills_tree_and_group(self):
        calls = {}

        class P:
            pid = 4242
            returncode = None

            def communicate(self, inp=None, timeout=None):
                if "first" not in calls:
                    calls["first"] = True
                    raise subprocess.TimeoutExpired("x", timeout)
                return "", ""

        with mock.patch.object(subprocess, "Popen", return_value=P()) as popen, \
                mock.patch.object(RP, "kill_tree", side_effect=lambda pid, **k: calls.setdefault("tree", pid)), \
                mock.patch.object(BR, "_killpg", side_effect=lambda g: calls.setdefault("pg", g)):
            with self.assertRaises(subprocess.TimeoutExpired):
                BR._run_render(["py", "browser_render.py"], json.dumps({"url": "https://example.com"}), 1, ".")
        self.assertTrue(popen.call_args.kwargs.get("start_new_session"))
        self.assertEqual(calls["tree"], 4242)
        self.assertEqual(calls["pg"], 4242)

    def test_normal_end_clears_group(self):
        class P:
            pid = 77
            returncode = 0

            def communicate(self, inp=None, timeout=None):
                return '{"ok": true}', ""

        seen = []
        with mock.patch.object(subprocess, "Popen", return_value=P()), \
                mock.patch.object(BR, "_killpg", side_effect=seen.append):
            cp = BR._run_render(["py"], "{}", 5, ".")
        self.assertEqual(cp.returncode, 0)
        self.assertEqual(seen, [77])


if __name__ == "__main__":
    unittest.main()
