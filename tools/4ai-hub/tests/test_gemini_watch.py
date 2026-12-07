# -*- coding: utf-8 -*-
"""상주 gemini_worker 지키미(four_ai_hub/gemini_watch.py) — 죽었거나 · 멈췄거나 · 옛 코드면 1호기 회차가 다시 띄운다.

2026-12-08: 장부 · 하루 요약 코드가 배포된 뒤에도 워커가 옛 코드로 돌아 gemini 쓴 양 0 · pipelines.jsonl 없음.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
import gemini_worker as GW  # noqa: E402
from four_ai_hub import doctor as D  # noqa: E402
from four_ai_hub import gemini_watch as W  # noqa: E402
from four_ai_hub import selfupdate as SU  # noqa: E402
from four_ai_hub import service  # noqa: E402

OLD = time.time() - 3600  # 설치본 코드가 자리 잡은 지 한 시간


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "hub"
        self.code = Path(tmp.name) / "code"
        self.root.mkdir()
        (self.code / "four_ai_hub").mkdir(parents=True)
        (self.code / "gemini_worker.py").write_text("# worker\n", encoding="utf-8")
        (self.code / "four_ai_hub" / "x.py").write_text("X = 1\n", encoding="utf-8")
        self.settle(OLD)
        self.key = Path(tmp.name) / "key"
        self.key.write_text("k", encoding="utf-8")
        self.env = {"GEMINI_KEY_FILE": str(self.key)}
        self.spawned = []
        self.procs = []

    def settle(self, t):
        for p in self.code.rglob("*.py"):
            os.utime(p, (t, t))

    def spawn(self, cmd, **kw):
        self.spawned.append((cmd, kw))

    def state(self, code=None, beat=None):
        s = {"pid": 1, "last_heartbeat": iso(beat if beat is not None else time.time()),
             "code": code if code is not None else W.code_fingerprint(self.code)}
        (self.root / W.STATE).write_text(json.dumps(s), encoding="utf-8")

    def hold_lock(self):
        """진짜 워커처럼 잠금을 쥐고 pid 를 적은 프로세스(cmdline 에 gemini_worker.py)."""
        code = ("import fcntl,os,sys,time; fh=open(sys.argv[1],'w'); fcntl.flock(fh,fcntl.LOCK_EX); "
                "fh.write(str(os.getpid())); fh.flush(); time.sleep(60)")
        p = subprocess.Popen([sys.executable, "-c", code, str(self.root / W.LOCK), "gemini_worker.py"])
        self.procs.append(p)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        for _ in range(100):
            if W._lock_held(self.root / W.LOCK):
                return p
            time.sleep(0.05)
        self.fail("lock not taken")

    def ensure(self, **kw):
        return W.ensure(self.root, self.code, environ=self.env, spawn=self.spawn, **kw)


class TestVerdicts(Base):
    def test_no_key_does_nothing(self):
        self.key.unlink()
        self.assertEqual(self.ensure(), {"action": "none", "verdict": "no_key"})
        self.assertEqual(self.spawned, [])

    def test_disabled(self):
        self.assertEqual(W.ensure(self.root, self.code, environ={**self.env, "FOURAI_GEMINI_WATCH": "0"},
                                  spawn=self.spawn)["action"], "disabled")

    def test_dead_worker_is_started_detached_once_per_cooldown(self):
        out = self.ensure()
        self.assertEqual((out["action"], out["verdict"]), ("restarted", "dead"))
        cmd, kw = self.spawned[0]
        self.assertTrue(cmd[-1].endswith("gemini_worker.py"))
        self.assertTrue(kw["start_new_session"])  # 크론의 timeout 이 함께 죽이지 않게
        self.assertEqual(self.ensure()["action"], "cooldown")
        self.assertEqual(len(self.spawned), 1)
        later = W.ensure(self.root, self.code, now=time.time() + W.COOLDOWN_S + 1, environ=self.env,
                         spawn=self.spawn)
        self.assertEqual(later["action"], "restarted")

    def test_healthy_current_worker_is_left_alone(self):
        self.hold_lock()
        self.state()
        self.assertEqual(self.ensure(), {"action": "none", "verdict": "ok"})

    def test_stale_code_worker_is_stopped_and_restarted(self):
        p = self.hold_lock()
        self.state(code="0123456789abcdef")
        out = self.ensure()
        self.assertEqual((out["action"], out["verdict"], out["stopped"]), ("restarted", "stale", "stopped"))
        self.assertIsNotNone(p.wait(timeout=5))  # 옛 워커는 끝났다
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(W.last_restart(self.root)["why"], "stale")

    def test_old_worker_without_code_field_counts_as_stale(self):
        self.hold_lock()
        (self.root / W.STATE).write_text(json.dumps({"last_heartbeat": iso(time.time())}), encoding="utf-8")
        self.assertEqual(W.check(self.root, self.code, environ=self.env)["verdict"], "stale")

    def test_fresh_install_gets_reloader_grace(self):
        self.hold_lock()
        self.state(code="0123456789abcdef")
        self.settle(time.time() - 60)  # 1분 전 설치 — Reloader 가 스스로 다시 뜰 시간
        self.assertEqual(W.check(self.root, self.code, environ=self.env)["verdict"], "ok")

    def test_selfupdate_in_progress_waits(self):
        self.hold_lock()
        self.state(code="0123456789abcdef")
        lock = self.code / ".selfupdate" / "lock"
        lock.parent.mkdir()
        import fcntl
        fh = open(lock, "w")
        self.addCleanup(fh.close)
        fcntl.flock(fh, fcntl.LOCK_EX)
        self.assertEqual(W.check(self.root, self.code, environ=self.env)["verdict"], "ok")

    def test_hung_worker_is_stopped(self):
        p = self.hold_lock()
        self.state(beat=time.time() - W.SILENT_S - 60)
        out = self.ensure()
        self.assertEqual((out["verdict"], out["stopped"]), ("hung", "stopped"))
        self.assertIsNotNone(p.wait(timeout=5))

    def test_never_kills_a_pid_that_is_not_the_worker(self):
        (self.root / W.LOCK).write_text(str(os.getpid()), encoding="utf-8")
        killed = []
        self.assertEqual(W._stop(self.root, kill=lambda *a: killed.append(a), sleep=lambda s: None, pids=[]),
                         "not_worker")
        self.assertEqual(killed, [])


class TestPublicAndDoctor(Base):
    def test_public_marks_stale_code_and_last_restart(self):
        self.state(code="0123456789abcdef")
        gw = service.gemini_worker_public(self.root, code_dir=self.code)
        self.assertTrue(gw["stale_code"])
        self.ensure()
        gw = service.gemini_worker_public(self.root, code_dir=self.code)
        self.assertEqual(gw["restart"]["why"], "dead")
        self.state()
        self.assertNotIn("stale_code", service.gemini_worker_public(self.root, code_dir=self.code))

    def test_doctor_warns_while_stale(self):
        st = {"hub": {"gemini_worker": {"state": "ok", "stale_code": True}}}
        codes = [f["code"] for f in D.diagnose(state=st, status=None, now=time.time())]
        self.assertIn("gemini_worker_stale", codes)
        self.assertIn("gemini_worker_stale", D.FIX)


class TestShared(unittest.TestCase):
    def test_worker_and_watch_use_one_fingerprint(self):
        self.assertIs(GW.CODE_FILES, W.CODE_FILES)
        self.assertEqual(GW.code_fingerprint(HUB), W.code_fingerprint(HUB))

    def test_in_deploy_list(self):
        self.assertIn("four_ai_hub/gemini_watch.py", SU.DEPLOY_FILES)
        self.assertIn("tests/test_gemini_watch.py", SU.DEPLOY_FILES)

    def test_tests_never_touch_the_real_worker(self):
        self.assertEqual(os.environ.get("FOURAI_GEMINI_WATCH"), "0")


if __name__ == "__main__":
    unittest.main()
