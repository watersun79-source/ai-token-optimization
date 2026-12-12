# -*- coding: utf-8 -*-
"""고아 프로세스 치우기(four_ai_hub.reaper) · 브라우저 묶음째 끝내기(browse.run_group)."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import HUB  # noqa: F401,E402 — sys.path · 시험 격리(FOURAI_REAP=0)

from four_ai_hub import browse as B  # noqa: E402
from four_ai_hub import heal as H
from four_ai_hub import reaper as R

CHROME = "/home/ubuntu/.cache/ms-playwright/chromium_headless_shell-1148/chrome-linux/headless_shell"
DRIVER = ("/home/ubuntu/.4ai-browser/lib/python3.10/site-packages/playwright/driver/node "
          "/home/ubuntu/.4ai-browser/lib/python3.10/site-packages/playwright/driver/package/cli.js run-driver")
LP = "/home/ubuntu/.4ai-browser/bin/lightpanda serve --host 127.0.0.1 --port 40111"
RENDER = "/home/ubuntu/.4ai-browser/bin/python -I /home/ubuntu/4ai-hub/browser_render.py"


def proc(ppid, cmd, start=0.0, cpu=0.0, own=True):
    return {"ppid": ppid, "cmd": cmd, "start_s": start, "cpu_s": cpu, "own": own}


class TestKind(unittest.TestCase):
    def test_browser_family(self):
        self.assertEqual(R.kind(CHROME + " --headless --remote-debugging-pipe"), "browser")
        self.assertEqual(R.kind(CHROME + " --type=renderer --lang=en"), "browser")
        self.assertEqual(R.kind(DRIVER), "browser")
        self.assertEqual(R.kind(LP), "browser")
        self.assertEqual(R.kind("timeout -k 2 30 " + LP), "browser")
        self.assertEqual(R.kind(RENDER), "render")

    def test_stuck_jobs(self):
        self.assertEqual(R.kind("/usr/bin/python3 -m unittest discover -s tests -p test_*.py"), "stuck")
        self.assertEqual(R.kind("/usr/bin/python3 /home/ubuntu/4ai-hub/4ai.py round --pipeline --quiet"), "stuck")
        self.assertEqual(R.kind("/usr/bin/python3 /home/ubuntu/4ai-hub/4ai.py hourly --standby"), "stuck")
        self.assertEqual(R.kind("timeout 240 /usr/bin/python3 /home/ubuntu/4ai-hub/4ai.py hourly"), "stuck")

    def test_daemons_and_others_are_left_alone(self):
        for cmd in ("/usr/bin/python3 -B /home/ubuntu/4ai-hub/relay_worker.py --node h1",
                    "/usr/bin/python3 /home/ubuntu/4ai-hub/gemini_worker.py",
                    "/usr/bin/python3 -B /home/ubuntu/4ai-hub/4ai.py selfupdate --source x --target y",
                    "/usr/bin/python3 /home/ubuntu/4ai-hub/4ai.py serve",
                    "flock -n /home/ubuntu/4ai-hub/browser-install.lock bash browser_install.sh lightpanda",
                    "/bin/sh -c nice -n 19 timeout 300 /usr/bin/python3 4ai.py round",
                    "nice -n 19 timeout 900 /usr/bin/python3 4ai.py selfupdate",
                    "bash", "sshd: ubuntu", ""):
            self.assertNotIn(R.kind(cmd), ("browser", "stuck"), cmd)

    def test_label_drops_arguments(self):
        self.assertEqual(R.label("/usr/bin/python3 /x/4ai.py round --token=abc"), "python3 4ai.py")
        self.assertEqual(R.label("/usr/bin/python3 -m unittest discover"), "python3 -m unittest")
        self.assertEqual(R.label(CHROME + " --type=renderer --secret=1"), "headless_shell:renderer")
        self.assertEqual(R.label(CHROME + " --headless"), "headless_shell:main")
        self.assertEqual(R.label("timeout -k 2 30 " + LP), "timeout>lightpanda")


class TestOrphaned(unittest.TestCase):
    def test_browser_tree_under_init_is_orphan(self):
        procs = {1: proc(0, "", own=False), 10: proc(1, DRIVER), 11: proc(10, CHROME + " --headless"),
                 12: proc(11, CHROME + " --type=renderer")}
        self.assertTrue(R.orphaned(12, procs))
        self.assertTrue(R.orphaned(10, procs))

    def test_live_render_parent_keeps_browser(self):
        procs = {1: proc(0, "", own=False), 5: proc(1, "/usr/bin/python3 relay_worker.py --node h1"),
                 9: proc(5, RENDER), 10: proc(9, DRIVER), 11: proc(10, CHROME + " --headless")}
        self.assertFalse(R.orphaned(11, procs))

    def test_other_script_or_root_parent_keeps_it(self):
        procs = {1: proc(0, "", own=False), 7: proc(1, "/usr/bin/python3 my_scraper.py"),
                 11: proc(7, CHROME + " --headless"), 20: proc(1, "", own=False),
                 21: proc(20, "/usr/bin/python3 -m unittest discover")}
        self.assertFalse(R.orphaned(11, procs))
        self.assertFalse(R.orphaned(21, procs))  # 남의(root) 부모 — cron 같은 것

    def test_systemd_user_subreaper_counts_as_init(self):
        procs = {1: proc(0, "", own=False), 3: proc(1, "/lib/systemd/systemd --user"), 11: proc(3, CHROME)}
        self.assertTrue(R.orphaned(11, procs))


class TestCandidates(unittest.TestCase):
    def test_grace_and_stuck_limits(self):
        up = 10000.0
        procs = {1: proc(0, "", own=False),
                 10: proc(1, DRIVER, start=up - 600, cpu=30),                  # 고아 10분 → 치움
                 11: proc(10, CHROME + " --headless", start=up - 600, cpu=200),
                 12: proc(1, CHROME + " --headless", start=up - 30, cpu=1),    # 고아지만 30초 — 아직
                 13: proc(1, "/usr/bin/python3 -m unittest discover", start=up - 600),   # 10분 — 아직
                 14: proc(1, "/usr/bin/python3 -m unittest discover", start=up - 4000),  # 66분 → 치움
                 15: proc(1, "/usr/bin/python3 relay_worker.py --node h1", start=up - 90000),  # 상주 — 그대로
                 16: proc(1, CHROME, start=up - 9000, own=False)}              # 남의 것 — 그대로
        got = R.candidates(procs, up, me=99)
        self.assertEqual([c["pid"] for c in got], [11, 10, 14])  # CPU 많이 쓴 순
        self.assertEqual(got[0]["name"], "headless_shell:main")
        self.assertEqual(R.candidates(procs, None, me=99), [])

    def test_never_self(self):
        up = 10000.0
        procs = {1: proc(0, "", own=False), 50: proc(1, CHROME, start=0)}
        self.assertEqual(R.candidates(procs, up, me=50), [])


def fake_proc(root: Path, rows: dict) -> Path:
    for pid, (ppid, cmd, start_ticks, ut) in rows.items():
        d = root / str(pid)
        d.mkdir(parents=True)
        (d / "stat").write_text(f"{pid} (x y) S {ppid} {pid} {pid} 0 -1 0 0 0 0 0 {ut} 0 0 0 20 0 1 0 {start_ticks} 0 0\n")
        (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode() + b"\0")
    (root / "self").mkdir()
    return root


class TestReap(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="reap-"))
        self.hub = self.tmp / "hub"
        self.hub.mkdir()
        tck = R._clk_tck()
        self.proc = fake_proc(self.tmp / "proc", {
            1: (0, "/sbin/init", 0, 0),
            40: (1, DRIVER, 100 * tck, 5 * tck),
            41: (40, CHROME + " --headless", 100 * tck, 400 * tck),
            42: (1, "/usr/bin/python3 relay_worker.py --node h1", 10 * tck, 50 * tck),
        })
        self.up = self.tmp / "uptime"
        self.up.write_text("5000.00 100.00\n")
        self.env = {"FOURAI_REAP": "1", "FOURAI_NODE": "h1"}

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, True)

    def test_off_unless_oracle_node(self):
        self.assertEqual(R.reap(self.hub, environ={"FOURAI_REAP": "0", "FOURAI_NODE": "h1"})["action"], "off")
        self.assertEqual(R.reap(self.hub, environ={"FOURAI_REAP": "1"})["action"], "off")
        self.assertEqual(R.reap(self.hub, environ={"FOURAI_REAP": "1", "FOURAI_NODE": "dev"})["action"], "off")
        self.assertEqual(R.reap(self.hub)["action"], "off")  # 시험 격리(helpers)

    def test_kills_orphans_only_and_records_heal(self):
        killed = []
        out = R.reap(self.hub, environ=self.env, proc=self.proc, uptime_path=self.up,
                     kill=lambda pid, sig: killed.append((pid, sig)))
        self.assertEqual(out["action"], "reaped")
        self.assertEqual(sorted(p for p, _ in killed), [40, 41])
        self.assertTrue(all(s == signal.SIGKILL for _, s in killed))
        self.assertEqual(out["n"], 2)
        pub = H.public(self.hub)
        self.assertEqual(pub["count_24h"].get("orphan_procs"), 1)
        self.assertEqual(pub["last"][0]["action"], "reap")
        self.assertEqual(out["top"][0]["name"], "headless_shell:main")

    def test_dry_run_kills_nothing(self):
        killed = []
        out = R.reap(self.hub, environ=self.env, proc=self.proc, uptime_path=self.up,
                     kill=lambda pid, sig: killed.append(pid), dry_run=True)
        self.assertEqual(out["action"], "dry_run")
        self.assertEqual(out["n"], 2)
        self.assertEqual(killed, [])
        self.assertIsNone(H.public(self.hub))

    def test_gone_process_is_skipped(self):
        def kill(pid, sig):
            raise ProcessLookupError
        out = R.reap(self.hub, environ=self.env, proc=self.proc, uptime_path=self.up, kill=kill)
        self.assertEqual(out["n"], 0)

    def test_read_procs_parses_fake_proc(self):
        procs = R.read_procs(self.proc)
        self.assertEqual(procs[41]["ppid"], 40)
        self.assertTrue(procs[41]["cmd"].startswith(CHROME))
        self.assertAlmostEqual(procs[41]["cpu_s"], 400.0)
        self.assertAlmostEqual(procs[41]["start_s"], 100.0)


@unittest.skipUnless(sys.platform.startswith("linux"), "프로세스 묶음 시험은 리눅스")
class TestRunGroup(unittest.TestCase):
    def _alive(self, pid: int) -> bool:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        try:  # 좀비면 죽은 것
            return Path(f"/proc/{pid}/stat").read_text().split(") ")[1][0] != "Z"
        except OSError:
            return False

    def test_timeout_kills_grandchildren_too(self):
        with tempfile.TemporaryDirectory() as d:
            pidfile = Path(d) / "child.pid"
            script = textwrap.dedent(f"""
                import signal, subprocess, sys, time
                c = subprocess.Popen([sys.executable, "-c",
                    "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])
                open({str(pidfile)!r}, "w").write(str(c.pid))
                time.sleep(60)
            """)
            t0 = time.time()
            with self.assertRaises(subprocess.TimeoutExpired):
                B.run_group([sys.executable, "-c", script], input="", timeout=1.5)
            self.assertLess(time.time() - t0, 15)
            child = int(pidfile.read_text())
            for _ in range(20):
                if not self._alive(child):
                    break
                time.sleep(0.1)
            self.assertFalse(self._alive(child), "TERM 을 무시한 손자도 KILL 로 끝나야 한다")

    def test_normal_run_returns_output(self):
        cp = B.run_group([sys.executable, "-c", "import sys; print(sys.stdin.read().upper())"],
                         input="ok", capture_output=True, text=True, timeout=20)
        self.assertEqual(cp.returncode, 0)
        self.assertEqual(cp.stdout.strip(), "OK")

    def test_render_page_uses_group_runner(self):
        import inspect
        self.assertIs(inspect.signature(B.render_page).parameters["run"].default, B.run_group)


class TestStealTop(unittest.TestCase):
    def test_steal_record_names_top_processes(self):
        with tempfile.TemporaryDirectory() as d:
            row = H.on_steal(d, (0, 0), (900, 1000), node="h1")
            self.assertIn("steal 90%", row["detail"])
            if Path("/proc/self/stat").exists():
                self.assertIn("top ", row["detail"])


if __name__ == "__main__":
    unittest.main()
