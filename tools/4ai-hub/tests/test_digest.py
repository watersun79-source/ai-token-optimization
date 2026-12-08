# -*- coding: utf-8 -*-
"""하루 요약(four_ai_hub/digest.py) — 오라클이 어제를 집계해 두면 피클은 하루 한 번만 읽는다."""
import json
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from four_ai_hub import digest as DG  # noqa: E402
from four_ai_hub import doctor as D  # noqa: E402
from four_ai_hub import pipeline as P  # noqa: E402
from four_ai_hub import service  # noqa: E402
from four_ai_hub import selfupdate as SU  # noqa: E402
from helpers import make_store  # noqa: E402

DAY = date(2026, 12, 8)
HOOK = "https://hooks.slack.com/services/T000/B000/yyyyyyyy"


def at(hour, minute=0, day=DAY):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=DG.KST).isoformat(timespec="seconds")


def line(pid, hour, claude="done", chatgpt="done"):
    def turn(agent, how, minute):
        status, reason = ("handed_off", "") if how == "done" else ("skipped", how)
        return {"agent": agent, "status": status, "completed_at": at(hour, minute), "reason": reason}
    return {"id": pid, "completed_at": at(hour, 30),
            "turns": [turn("chatgpt", chatgpt, 1), turn("claude", claude, 10),
                      turn("gemini", "done", 20), turn("pickle", "done", 30)]}


class TestBuild(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, name, rows):
        (self.root / name).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def test_counts_turn_outcomes_by_agent_and_hour(self):
        self.write(DG.PIPELINES, [
            line("p1", 1), line("p1", 1),  # 같은 파이프라인이 두 번 적혀도 한 번만
            line("p2", 14, claude="overdue>30m;waiting", chatgpt="quota_paced;skip_now"),
            line("p3", 15, claude="quota_paced;skip_now", chatgpt="daily_cap;skip_now"),
            {**line("p0", 23), "completed_at": at(23, 30, date(2026, 12, 7))},  # 전날
        ])
        self.write("rounds.jsonl", [{"at": at(1, 31), "reward": 8.0}, {"at": at(14, 31), "reward": 6.0},
                                    {"at": at(15, 31), "reward": 1.0, "simulation": True}])
        d = DG.build(self.root, DAY)
        self.assertEqual(d["pipelines"], 3)
        self.assertEqual(d["turns"]["claude"], {"done": 1, "overdue": 1, "quota_paced": 1})
        self.assertEqual(d["turns"]["chatgpt"], {"done": 1, "quota_paced": 1, "daily_cap": 1})
        self.assertEqual(d["hourly"]["claude"]["done"][1], 1)
        self.assertEqual(d["hourly"]["claude"]["overdue"][14], 1)
        self.assertEqual((d["rounds"], d["reward_avg"]), (2, 7.0))
        self.assertNotIn("fire", d)

    def test_fire_stats_from_the_watcher_join_when_the_day_matches(self):
        self.write(DG.PIPELINES, [line("p1", 3)])
        (self.root / DG.FIRE_STATS).write_text(json.dumps(
            {"day": "2026-12-08", "fired": 22, "blocked": 0, "by_hour": [1] * 22 + [0, 0]}), encoding="utf-8")
        self.assertEqual(DG.build(self.root, DAY)["fire"]["fired"], 22)
        self.assertNotIn("fire", DG.build(self.root, date(2026, 12, 9)))

    def test_fire_stats_from_yesterday_survive_midnight_rollover_in_prev(self):
        self.write(DG.PIPELINES, [line("p1", 3)])
        (self.root / DG.FIRE_STATS).write_text(json.dumps(
            {"day": "2026-12-09", "fired": 1, "blocked": 0, "by_hour": [1] + [0] * 23,
             "prev": {"day": "2026-12-08", "fired": 21, "blocked": 2, "by_hour": [0] * 24}}), encoding="utf-8")
        self.assertEqual(DG.build(self.root, DAY)["fire"], {"fired": 21, "blocked": 2, "by_hour": [0] * 24})

    def test_no_fire_skips_are_their_own_kind(self):
        self.assertEqual(DG.kind({"status": "skipped", "reason": "no_fire;skip_now"}), "no_fire")

    def test_due_after_0130_kst_once_per_day(self):
        t = datetime(2026, 12, 9, 1, 29, tzinfo=DG.KST).timestamp()
        self.assertIsNone(DG.due(t, None))
        self.assertEqual(DG.due(t + 120, None), DAY)
        self.assertIsNone(DG.due(t + 120, "2026-12-08"))

    def test_text_is_short_lines(self):
        self.write(DG.PIPELINES, [line("p1", 3)])
        msg = DG.text({**DG.build(self.root, DAY), "doctor": ["node_silent:h1"]}, "h1")
        self.assertIn("2026-12-08 하루 요약", msg)
        self.assertIn("node_silent:h1", msg)


class TestPipelineLog(unittest.TestCase):
    def test_completed_pipeline_is_logged_once_without_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            ps = P.PipelineStore(tmp)
            p = P.new_pipeline("질문 본문", "c" * 64, at(9))
            ps.save(p)
            self.assertFalse((Path(tmp) / DG.PIPELINES).exists())
            for agent in ("chatgpt", "claude", "gemini"):
                P.skip_turn(p, agent, at(9, 5), reason="quota_paced;skip_now")
            p["status"], p["completed_at"] = "completed", at(9, 6)
            ps.save(p)
            ps.save(ps.load())
            rows = (Path(tmp) / DG.PIPELINES).read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), 1)
            self.assertNotIn("질문", rows[0])
            self.assertEqual(json.loads(rows[0])["turns"][0]["reason"], "quota_paced;skip_now")


class FakeResp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestDoctorBuildsDaily(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = make_store(Path(self.tmp.name) / "hub")
        self.keys = Path(self.tmp.name) / "keys.env"
        self.keys.write_text(f"SLACK_WEBHOOK_URL={HOOK}\n", encoding="utf-8")
        (self.store.root / DG.PIPELINES).write_text(json.dumps(line("p1", 3)) + "\n", encoding="utf-8")
        self.sent = []

    def opener(self, req, timeout=None):
        self.sent.append(json.loads(req.data.decode("utf-8"))["text"])
        return FakeResp()

    def run_doc(self, when, status):
        state = {"pipeline_at": datetime.fromtimestamp(when, DG.KST).isoformat(), "hub": {}}
        return D.run(self.store, node="h1", state=state, status=status, keys_path=self.keys,
                     now=when, opener=self.opener, git=lambda *a, **k: "")

    def test_built_once_after_0130_with_yesterdays_doctor_codes(self):
        bad = {"nodes": {"h1": {"age_s": 60}, "h2": {"age_s": 5000}}}
        ok = {"nodes": {"h1": {"age_s": 60}, "h2": {"age_s": 60}}}
        self.run_doc(datetime(2026, 12, 8, 22, 0, tzinfo=DG.KST).timestamp(), bad)  # 어제 본 경고
        out = self.run_doc(datetime(2026, 12, 9, 1, 40, tzinfo=DG.KST).timestamp(), ok)
        self.assertEqual(out["daily"], "2026-12-08")
        d = DG.read(self.store.root)
        self.assertEqual((d["pipelines"], d["doctor"]), (1, ["node_silent:h2"]))
        self.assertIn("하루 요약", self.sent[-1])
        later = self.run_doc(datetime(2026, 12, 9, 2, 20, tzinfo=DG.KST).timestamp(), ok)
        self.assertNotIn("daily", later)  # 하루 한 번
        self.assertEqual((service.hub_info(self.store) or {}).get("daily", {}).get("day"), "2026-12-08")
        self.assertNotIn(HOOK, json.dumps(d))


class TestDeploy(unittest.TestCase):
    def test_in_selfupdate_list(self):
        self.assertIn("four_ai_hub/digest.py", SU.DEPLOY_FILES)
        self.assertIn("tests/test_digest.py", SU.DEPLOY_FILES)


if __name__ == "__main__":
    unittest.main()
