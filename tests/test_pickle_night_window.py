"""피클 🔥 야간 이어달리기 판정(tools/pickle/night_window.sh)과 gate.py 주기 계약 시험.

2026-12-13 사용자: "0시에 작동해서 3시 30분까지 돌아야 하는데 몇 십 분 돌고 멈춰".
원인 — 한 번만 열리는 회차 + 하루 몫 끝자락에서 남은 몫을 처음에 다 태움. 그래서
창 안에서는 30분마다 다시 열고, 남은 몫을 남은 묶음 수로 나눈다.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tools" / "pickle" / "night_window.sh"
GATE = REPO / "tools" / "long-memory" / "gate.py"


@unittest.skipUnless(shutil.which("sh"), "sh 없음")
class NightWindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.queue = self.dir / "night-queue.md"
        self.lock = self.dir / "night.lock"
        self.queue.write_text("- [ ] 예약 전수 점검\n- [x] 끝난 일\n- [ ] 기억 정리\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_sh(self, *args, now="00:00", epoch=1_000_000, **env):
        e = dict(os.environ, NOW_KST=now, NOW_EPOCH=str(epoch), QUEUE=str(self.queue), LOCK=str(self.lock))
        e.update({k: str(v) for k, v in env.items()})
        p = subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True, env=e, timeout=10)
        kv = dict(part.split("=", 1) for part in p.stdout.split() if "=" in part)
        return p.returncode, kv

    def test_midnight_opens_with_fuel_spread_over_slots(self):
        rc, kv = self.run_sh("check", "40", now="00:00")
        self.assertEqual(rc, 0)
        self.assertEqual(kv["mode"], "heavy")
        self.assertEqual(kv["slots"], "7")          # 00:00 · 00:30 · … · 03:00
        self.assertEqual(kv["budget_min"], "25")
        self.assertEqual(kv["budget_pct"], "8")     # (99-40)/7
        self.assertEqual(kv["queue"], "2")
        self.assertTrue(self.lock.exists())

    def test_relay_reopens_after_midnight(self):
        # 예전엔 00:00 한 번뿐이었다 — 01:30·03:00 에도 다시 열려야 03:30 까지 간다
        for now, slots in (("01:30", "4"), ("03:00", "1")):
            self.lock.unlink(missing_ok=True)
            rc, kv = self.run_sh("check", "70", now=now)
            self.assertEqual((rc, kv["mode"], kv["slots"]), (0, "heavy", slots), now)

    def test_last_slot_ends_by_0330(self):
        rc, kv = self.run_sh("check", "50", now="03:15")
        self.assertEqual((rc, kv["budget_min"]), (0, "15"))
        rc, kv = self.run_sh("check", "50", now="03:25", epoch=2_000_000)
        self.assertEqual((rc, kv["why"]), (1, "closing"))

    def test_little_fuel_is_paced_not_burnt(self):
        # 낮에 97% 를 쓴 밤: 남은 2%p 를 첫 묶음에 다 쓰지 않는다
        rc, kv = self.run_sh("check", "97", now="00:00")
        self.assertEqual((rc, kv["budget_pct"]), (0, "1"))

    def test_stops_when_fuel_empty_or_queue_empty(self):
        self.assertEqual(self.run_sh("check", "99")[1]["why"], "fuel_empty")
        self.queue.write_text("- [x] 다 끝남\n", encoding="utf-8")
        self.assertEqual(self.run_sh("check", "10")[1]["why"], "queue_empty")

    def test_lock_blocks_overlap_but_goes_stale(self):
        self.assertEqual(self.run_sh("check", "50", now="00:00", epoch=1_000_000)[0], 0)
        rc, kv = self.run_sh("check", "50", now="00:05", epoch=1_000_300)
        self.assertEqual((rc, kv["why"]), (1, "running"))
        # 앞 묶음이 몫 소진 등으로 죽어도 28분 뒤(다음 30분 묶음 전)엔 다시 열린다
        rc, kv = self.run_sh("check", "50", now="00:30", epoch=1_000_000 + 28 * 60)
        self.assertEqual((rc, kv["mode"]), (0, "heavy"))
        rc, kv = self.run_sh("done")
        self.assertEqual((rc, kv["mode"]), (0, "done"))
        self.assertFalse(self.lock.exists())

    def test_95_percent_is_short_burst_outside_window(self):
        rc, kv = self.run_sh("check", "96", now="15:00")
        self.assertEqual((rc, kv["mode"], kv["budget_pct"]), (10, "burst", "3"))
        self.lock.unlink()
        rc, kv = self.run_sh("check", "50", now="15:00")
        self.assertEqual((rc, kv["why"]), (1, "outside"))

    def test_day_reserve_keeps_fuel_for_night(self):
        self.assertEqual(self.run_sh("day", "45", now="13:00")[0], 0)
        rc, kv = self.run_sh("day", "60", now="13:00")
        self.assertEqual((rc, kv["mode"]), (1, "queue"))
        self.assertEqual(self.run_sh("day", "80", now="01:00")[0], 0)   # 밤 창 안이면 그냥 한다
        self.assertEqual(self.run_sh("day", "", now="13:00")[0], 0)     # % 모르면 막지 않는다

    def test_window_across_midnight(self):
        rc, kv = self.run_sh("check", "20", now="23:00", NIGHT_START="22:00", NIGHT_END="03:50")
        self.assertEqual((rc, kv["left"]), (0, "290"))

    def test_leading_zero_hours_are_decimal(self):
        rc, kv = self.run_sh("check", "50", now="08:09", NIGHT_START="08:00", NIGHT_END="09:00")
        self.assertEqual((rc, kv["left"]), (0, "51"))


class GateContractHeaderTest(unittest.TestCase):
    """00:00 로 옮긴 🔥 머리와 30분 이어달리기 머리를 gate.py 가 계약 위반으로 막지 않는가."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("lm_gate_for_test", GATE)
        import sys
        sys.path.insert(0, str(GATE.parent))
        cls.gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.gate)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.action, self.check = d / "action.md", d / "check.sh"
        self.check.write_text("rebaseline issue33-ack maintenance.py pending FULL_SWEEP_HOUR_KST\n", encoding="utf-8")
        self._old = (self.gate.ACTION, self.gate.CHECK)
        self.gate.ACTION, self.gate.CHECK = self.action, self.check

    def tearDown(self):
        self.gate.ACTION, self.gate.CHECK = self._old
        self.tmp.cleanup()

    def verdict(self, header: str) -> bool:
        self.action.write_text(f"---\nkind: scheduled-action\n{header}\n---\nmaintenance.py improve\n", encoding="utf-8")
        return self.gate.g_contract({})[0]

    def test_accepts_known_cadences(self):
        for h in ('repeat: daily\nat: "00:00"', 'repeat: daily\nat: "02:00"', "repeat: daily\nat: '06:00'",
                  'repeat: interval\nevery: "1h"', 'repeat: interval\nevery: "30m"\nflexible: false'):
            self.assertTrue(self.verdict(h), h)

    def test_still_rejects_unknown_cadence(self):
        for h in ('repeat: daily\nat: "13:00"', 'repeat: interval\nevery: "7m"', "repeat: weekly"):
            self.assertFalse(self.verdict(h), h)


if __name__ == "__main__":
    unittest.main()
