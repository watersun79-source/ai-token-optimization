# -*- coding: utf-8 -*-
"""호기 상태 푸셔 자동 갱신(four_ai_hub/pusher.py)과 fleet_push.py 의 CPU 셈 — 실제 ~/pickle-memory 를 쓰지 않는다."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401 — FOURAI_FLEET_PUSH=0 · 실제 파일을 쓰지 않게 격리

from four_ai_hub import pusher as P  # noqa: E402

HUB = Path(__file__).resolve().parent.parent


def load_fleet_push():
    spec = importlib.util.spec_from_file_location("fleet_push_under_test", HUB / "fleet_push.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CpuSplit(unittest.TestCase):
    def test_own_use_leaves_steal_out(self):
        fp = load_fleet_push()
        self.assertEqual(fp.cpu_split((0, 0, 0), (0, 75, 100)), (25.0, 75.0))  # 쉼 0 · steal 75 → 우리 몫 25
        self.assertEqual(fp.cpu_split((10, 0, 0), (30, 50, 100)), (30.0, 50.0))
        self.assertEqual(fp.cpu_split(None, (1, 1, 1)), (None, None))
        self.assertEqual(fp.cpu_split((5, 5, 5), (5, 5, 5)), (None, None))  # 표본 사이가 0

    def test_ticks_drop_guest_from_total(self):
        fp = load_fleet_push()
        with tempfile.TemporaryDirectory() as d:
            stat = Path(d) / "stat"
            stat.write_text("cpu 100 0 50 200 10 0 0 640 30 0\ncpu0 1 2 3\n", encoding="utf-8")
            self.assertEqual(fp.cpu_ticks(str(stat)), (210, 640, 1000))  # guest 30 은 user 안에 있다
            stat.write_text("cpu 1 2 3 4\n", encoding="utf-8")  # 옛 커널 — steal 칸 없음
            self.assertEqual(fp.cpu_ticks(str(stat)), (4, 0, 10))
            self.assertIsNone(fp.cpu_ticks(str(Path(d) / "none")))

    def test_payload_whitelist_carries_steal(self):
        fp = load_fleet_push()
        self.assertIn("steal_pct", fp.ALLOWED)
        self.assertIn("cpu_pct", fp.ALLOWED)


class Ensure(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root, self.here = base / "hub", base / "install"
        self.root.mkdir()
        self.here.mkdir()
        self.src = self.here / "fleet_push.py"
        self.src.write_text("print('new')\n", encoding="utf-8")
        self.dst = base / "tools" / "fleet_push.py"
        self.dst.parent.mkdir()
        self.calls = []

    def tearDown(self):
        self._tmp.cleanup()

    def check(self, ok):
        def run(src):
            self.calls.append(src)
            return ok
        return run

    def test_env_zero_turns_it_off(self):
        self.assertEqual(os.environ.get("FOURAI_FLEET_PUSH"), "0")  # helpers 가 끈다
        self.assertEqual(P.ensure(self.root, self.here, check=self.check(True))["action"], "off")

    def test_no_installed_pusher_is_left_alone(self):
        out = P.ensure(self.root, self.here, target=str(self.dst), check=self.check(True))
        self.assertEqual(out["action"], "no_target")
        self.assertFalse(self.dst.exists())
        self.assertEqual(self.calls, [])

    def test_same_file_does_nothing(self):
        self.dst.write_text("print('new')\n", encoding="utf-8")
        self.assertEqual(P.ensure(self.root, self.here, target=str(self.dst), check=self.check(True))["action"], "same")
        self.assertEqual(self.calls, [])
        self.assertFalse(self.dst.with_name("fleet_push.py.bak-hub").exists())

    def test_replaces_after_dry_run_and_keeps_backup(self):
        self.dst.write_text("print('old')\n", encoding="utf-8")
        out = P.ensure(self.root, self.here, target=str(self.dst), check=self.check(True), now=100.0)
        self.assertEqual(out["action"], "replaced")
        self.assertEqual(self.dst.read_text(encoding="utf-8"), "print('new')\n")
        self.assertEqual(self.dst.with_name("fleet_push.py.bak-hub").read_text(encoding="utf-8"), "print('old')\n")
        self.assertEqual(self.dst.stat().st_mode & 0o777, 0o755)
        self.assertEqual(json.loads((self.root / "pusher.json").read_text(encoding="utf-8"))["action"], "replaced")
        self.assertEqual(P.ensure(self.root, self.here, target=str(self.dst), check=self.check(True))["action"], "same")

    def test_failed_dry_run_keeps_old_and_is_not_retried(self):
        self.dst.write_text("print('old')\n", encoding="utf-8")
        out = P.ensure(self.root, self.here, target=str(self.dst), check=self.check(False))
        self.assertEqual(out["action"], "check_failed")
        self.assertEqual(self.dst.read_text(encoding="utf-8"), "print('old')\n")
        again = P.ensure(self.root, self.here, target=str(self.dst), check=self.check(True))
        self.assertEqual(again["action"], "skipped_failed")
        self.assertEqual(len(self.calls), 1)
        self.src.write_text("print('newer')\n", encoding="utf-8")  # 고친 판은 다시 시험한다
        self.assertEqual(P.ensure(self.root, self.here, target=str(self.dst), check=self.check(True))["action"], "replaced")

    def test_shipped_pusher_passes_its_own_dry_run(self):
        self.assertTrue(P._dry_run(HUB / "fleet_push.py"))  # 읽기만 한다(/proc · 디스크) — 보내지 않는다
        bad = self.here / "bad.py"
        bad.write_text("import sys; sys.exit(3)\n", encoding="utf-8")
        self.assertFalse(P._dry_run(bad))


if __name__ == "__main__":
    unittest.main()
