# -*- coding: utf-8 -*-
"""claude 예약 작업 경로가 꺼짐 · 잠듦이면 claude 차례를 바로 넘긴다(four_ai_hub.routine).

2027-01-05 Pro 만료 뒤, 그리고 2026-12-08 처럼 감시가 몇 시간 침묵할 때 파이프라인마다 9~30분 서지 않게.
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401 — 실제 키 파일 · 상태 파일을 쓰지 않게 격리
from helpers import NOW, make_store  # noqa: E402

from four_ai_hub import digest as DG  # noqa: E402
from four_ai_hub import doctor as D  # noqa: E402
from four_ai_hub import memory, pipeline, service  # noqa: E402
from four_ai_hub import routine as RT  # noqa: E402

KST = timezone(timedelta(hours=9))
T0 = NOW.timestamp()
H = 3600


def write_rows(root: Path, rows):
    """rows: (몇 시간 전에 끝났나, claude 차례 이유 — "done" 이면 제출)."""
    out = []
    for i, (hours_ago, why) in enumerate(sorted(rows, key=lambda r: -r[0])):
        end = datetime.fromtimestamp(T0 - hours_ago * H, timezone.utc).isoformat()
        turn = ({"agent": "claude", "status": "handed_off", "reason": ""} if why == "done"
                else {"agent": "claude", "status": "skipped", "reason": why})
        out.append(json.dumps({"id": f"p{i}", "completed_at": end,
                               "turns": [{"agent": "chatgpt", "status": "handed_off", "reason": ""}, turn]}))
    (root / DG.PIPELINES).write_text("\n".join(out) + "\n", encoding="utf-8")


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for name in ("FOURAI_CLAUDE_ROUTINE", "FOURAI_CLAUDE_ROUTINE_END"):
            old = os.environ.pop(name, None)
            if old is not None:
                self.addCleanup(os.environ.__setitem__, name, old)


class TestRetired(Env):
    def test_switch_and_end_date(self):
        self.assertFalse(RT.retired({}, T0))
        self.assertTrue(RT.retired({"FOURAI_CLAUDE_ROUTINE": "0"}, T0))
        self.assertFalse(RT.retired({"FOURAI_CLAUDE_ROUTINE": "1"}, T0))
        jan5 = datetime(2027, 1, 5, tzinfo=KST).timestamp()
        keys = {"FOURAI_CLAUDE_ROUTINE_END": "2027-01-05"}
        self.assertFalse(RT.retired(keys, jan5 - 60))  # 1/4 23:59 KST 까지는 켜짐
        self.assertTrue(RT.retired(keys, jan5))
        self.assertTrue(RT.retired(keys, jan5 + 40 * 86400))
        self.assertFalse(RT.retired({"FOURAI_CLAUDE_ROUTINE_END": "언젠가"}, jan5))  # 잘못 적으면 막지 않는다

    def test_environment_wins_over_key_file(self):
        os.environ["FOURAI_CLAUDE_ROUTINE"] = "1"
        self.addCleanup(os.environ.pop, "FOURAI_CLAUDE_ROUTINE", None)
        self.assertFalse(RT.retired({"FOURAI_CLAUDE_ROUTINE": "0"}, T0))


class TestDormant(Env):
    def test_needs_three_fails_over_six_hours(self):
        write_rows(self.root, [(5, "no_fire;skip_now"), (3, "no_fire;skip_now"), (1, "overdue>30m;waiting")])
        self.assertIsNone(RT.dormant(self.root, T0))  # 가장 오래된 실패가 6시간 안
        write_rows(self.root, [(7, "no_fire;skip_now"), (3, "no_fire;skip_now")])
        self.assertIsNone(RT.dormant(self.root, T0))  # 두 번뿐
        write_rows(self.root, [(7, "no_fire;skip_now"), (5, "no_fire;skip_now"), (1, "overdue>30m;waiting")])
        d = RT.dormant(self.root, T0)
        self.assertEqual((d["fails"], d["probe_due"]), (3, False))
        self.assertEqual(RT.decide(self.root, T0, {}), "routine_dormant")

    def test_a_submission_wakes_it(self):
        write_rows(self.root, [(9, "no_fire;skip_now"), (8, "no_fire;skip_now"), (7, "no_fire;skip_now"),
                               (2, "done"), (1, "no_fire;skip_now")])
        self.assertIsNone(RT.dormant(self.root, T0))
        self.assertIsNone(RT.decide(self.root, T0, {}))

    def test_skips_it_made_and_pacing_do_not_count(self):
        write_rows(self.root, [(10, "no_fire;skip_now"), (8, "no_fire;skip_now"), (7, "quota_paced;skip_now"),
                               (6.5, "no_fire;skip_now"), (2, "routine_dormant;skip_now"),
                               (1, "routine_dormant;skip_now"), (0.5, "quota_exhausted;skip_now")])
        self.assertEqual(RT.dormant(self.root, T0)["fails"], 3)

    def test_probe_every_six_hours(self):
        write_rows(self.root, [(20, "no_fire;skip_now"), (18, "no_fire;skip_now"), (12, "no_fire;skip_now"),
                               (3, "routine_dormant;skip_now")])
        self.assertTrue(RT.dormant(self.root, T0)["probe_due"])  # 마지막 시험이 12시간 전
        self.assertIsNone(RT.decide(self.root, T0, {}))  # 이번엔 예전처럼 연다
        write_rows(self.root, [(20, "no_fire;skip_now"), (18, "no_fire;skip_now"), (12, "no_fire;skip_now"),
                               (2, "no_fire;skip_now"), (1, "routine_dormant;skip_now")])
        self.assertEqual(RT.decide(self.root, T0, {}), "routine_dormant")

    def test_only_the_last_two_days_and_fail_open(self):
        write_rows(self.root, [(60, "no_fire;skip_now"), (55, "no_fire;skip_now"), (50, "no_fire;skip_now")])
        self.assertIsNone(RT.dormant(self.root, T0))
        self.assertIsNone(RT.dormant(self.root / "missing", T0))
        (self.root / DG.PIPELINES).write_text("not json\n{\"id\": 1}\n", encoding="utf-8")
        self.assertIsNone(RT.decide(self.root, T0, {}))

    def test_off_beats_dormant_and_public_is_quiet_when_on(self):
        self.assertIsNone(RT.public(self.root, T0, {}))
        write_rows(self.root, [(7, "no_fire;skip_now"), (5, "no_fire;skip_now"), (1, "no_fire;skip_now")])
        self.assertEqual(RT.public(self.root, T0, {}), {"state": "dormant"})
        self.assertEqual(RT.public(self.root, T0 + 600, {}), {"state": "dormant"})  # 시간만 흘러서는 그대로
        self.assertEqual(RT.decide(self.root, T0, {"FOURAI_CLAUDE_ROUTINE": "0"}), "routine_off")
        self.assertEqual(RT.public(self.root, T0, {"FOURAI_CLAUDE_ROUTINE": "0"}), {"state": "off"})


class TestDoctor(Env):
    def test_dormant_warns_unless_turned_off_on_purpose(self):
        write_rows(self.root, [(7, "no_fire;skip_now"), (5, "no_fire;skip_now"), (1, "no_fire;skip_now"),
                               (0.5, "routine_dormant;skip_now")])
        dormant = D._safe_dormant(self.root, T0)
        self.assertEqual(dormant["fails"], 3)
        found = D.diagnose(state=None, status=None, now=T0, routine=dormant)
        mine = [f for f in found if f["code"] == "claude_routine_dormant"]
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["level"], "warn")
        self.assertIn("FOURAI_CLAUDE_ROUTINE_END", mine[0]["fix"])
        os.environ["FOURAI_CLAUDE_ROUTINE"] = "0"
        self.addCleanup(os.environ.pop, "FOURAI_CLAUDE_ROUTINE", None)
        self.assertIsNone(D._safe_dormant(self.root, T0))

    def test_dormant_skips_do_not_break_the_no_fire_streak(self):
        write_rows(self.root, [(2.5, "no_fire;skip_now"), (2, "routine_dormant;skip_now"),
                               (1.5, "no_fire;skip_now"), (1, "routine_off;skip_now"), (0.5, "no_fire;skip_now")])
        self.assertEqual(D.no_fire_streak(self.root, T0), 3)

    def test_digest_names_the_new_reasons(self):
        self.assertEqual(DG.kind({"status": "skipped", "reason": "routine_off;skip_now"}), "routine_off")
        self.assertEqual(DG.kind({"status": "skipped", "reason": "routine_dormant;skip_now"}), "routine_dormant")


class TestPipeline(Env):
    def setUp(self):
        super().setUp()
        self.store = make_store(self.root / "hub")
        self.keys = self.root / "keys.env"
        self.keys.write_text("", encoding="utf-8")
        old = os.environ.pop("FOURAI_TURN_TIMEOUT_MIN", None)
        if old is not None:
            self.addCleanup(os.environ.__setitem__, "FOURAI_TURN_TIMEOUT_MIN", old)
        p = pipeline.new_pipeline("예약 작업 시험", memory.canonical_sha(self.store.repo()), NOW.isoformat())
        pipeline.skip_turn(p, "chatgpt", NOW.isoformat(), reason="test")
        pipeline.PipelineStore(self.store.root).save(p)

    def run_once(self):
        return service.run_pipeline(self.store, allow_mock=False, keys_path=self.keys,
                                    now=NOW + timedelta(minutes=1))

    def test_routine_on_still_waits_like_before(self):
        self.assertEqual(self.run_once()["log"][0], {"agent": "claude", "status": "waiting", "mode": "absent"})

    def test_turned_off_skips_at_once(self):
        self.keys.write_text("FOURAI_CLAUDE_ROUTINE_END=2000-01-01\n", encoding="utf-8")
        log = self.run_once()["log"]
        self.assertEqual(log[0], {"agent": "claude", "status": "skipped", "mode": "timeout",
                                  "reason": "routine_off;skip_now"})
        self.assertEqual(log[1]["agent"], "gemini")  # 다음 차례로 바로 넘어간다

    def test_dormant_skips_at_once(self):
        write_rows(self.store.root, [(7, "no_fire;skip_now"), (5, "no_fire;skip_now"), (1, "no_fire;skip_now")])
        self.assertEqual(self.run_once()["log"][0]["reason"], "routine_dormant;skip_now")

    def test_an_in_hub_claude_path_is_used_instead(self):
        self.keys.write_text("FOURAI_CLAUDE_ROUTINE=0\nFOURAI_LIVE=1\nANTHROPIC_API_KEY=x\n", encoding="utf-8")
        from adapters import base
        orig = base.post_json
        self.addCleanup(setattr, base, "post_json", orig)
        base.post_json = lambda *a, **k: (500, None, "http_500")
        log = self.run_once()["log"]
        self.assertEqual(log[0]["agent"], "claude")
        self.assertNotIn("routine_off", json.dumps(log[0]))  # 키 경로가 켜져 있으면 예약 작업 판단은 보지 않는다


if __name__ == "__main__":
    unittest.main()
