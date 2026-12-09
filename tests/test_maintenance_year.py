# -*- coding: utf-8 -*-
"""maintenance.py 연말 · 연초 회차 — 12/31 · 1/1 을 놓쳐도 1월 첫 주에 밀린 것을 돌린다(첫 연말 동결 2026-12-31).

2026-12-09 모의 실행: 12/31 회차가 열리지 않으면 1/2 의 '밀린 작업'에 year-end 가 없었다(그 해 동결이 영영 빠짐).
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools" / "long-memory"
KST = timezone(timedelta(hours=9))


def _load():
    sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location("maintenance_year_mod", TOOLS / "maintenance.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


M = _load()


def at(y, mo, d, h=3, mi=30):
    return datetime(y, mo, d, h, mi, tzinfo=KST)


class TestYearDue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.orig = M.STATE
        M.STATE = Path(self.tmp.name) / "maintenance-state.json"
        self.addCleanup(setattr, M, "STATE", self.orig)

    def state(self, **last_ok):
        M.STATE.write_text(json.dumps({"tasks": {k.replace("_", "-"): {"last_ok": v}
                                                 for k, v in last_ok.items()}}), encoding="utf-8")

    def year(self, now):
        return [x for x in M.due(now) if x.startswith("year")]

    def test_on_time(self):
        self.assertEqual(self.year(at(2026, 12, 30)), [])
        self.assertEqual(self.year(at(2026, 12, 31)), ["year-end"])
        self.state(year_end="2026-12-31T03:30:00+09:00")
        self.assertEqual(self.year(at(2026, 12, 31, 9)), [])
        self.assertEqual(self.year(at(2027, 1, 1)), ["year-start"])  # 동결은 끝났다
        self.state(year_end="2026-12-31T03:30:00+09:00", year_start="2027-01-01T03:30:00+09:00")
        self.assertEqual(self.year(at(2027, 1, 2)), [])

    def test_missed_new_years_eve_is_caught_up_in_january(self):
        self.state(year_end="2025-12-31T03:30:00+09:00")
        self.assertEqual(self.year(at(2027, 1, 2)), ["year-end", "year-start"])  # 동결이 먼저
        self.assertEqual(M.year_end_target(at(2027, 1, 2)), 2026)  # 2027 이 아니라 지난해
        self.assertEqual(M.year_end_target(at(2026, 12, 31)), 2026)
        self.state(year_end="2027-01-02T03:30:00+09:00")
        self.assertEqual(self.year(at(2027, 1, 3)), ["year-start"])
        self.assertEqual(self.year(at(2027, 1, 8)), [])  # 첫 주가 지나면 더 열지 않는다

    def test_an_early_december_trial_run_does_not_count(self):
        self.state(year_end="2026-12-15T10:00:00+09:00")
        self.assertEqual(self.year(at(2026, 12, 31)), ["year-end"])
        self.assertEqual(self.year(at(2027, 1, 1)), ["year-end", "year-start"])

    def test_failed_year_start_is_retried_in_the_first_week(self):
        self.state(year_end="2026-12-31T03:30:00+09:00", year_start="2026-01-01T03:30:00+09:00")
        self.assertEqual(self.year(at(2027, 1, 5)), ["year-start"])

    def test_year_end_task_freezes_the_target_year(self):
        calls = []
        orig_py, orig_now = M.py, M.C.now_kst
        self.addCleanup(setattr, M, "py", orig_py)
        self.addCleanup(setattr, M.C, "now_kst", orig_now)
        M.py = lambda tool, *args, **k: calls.append((tool, args)) or {"code": 0, "secs": 0.0, "out": ""}
        M.C.now_kst = lambda: at(2027, 1, 2)
        steps = M.task_year_end(dry=True)
        self.assertEqual(calls, [("year_freeze.py", ("--year", "2026", "--dry-run"))])
        self.assertEqual(steps[0]["step"], "year-freeze:2026")


if __name__ == "__main__":
    unittest.main()
