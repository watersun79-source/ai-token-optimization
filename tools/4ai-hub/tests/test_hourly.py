# -*- coding: utf-8 -*-
"""정각 원탁(four_ai_hub/hourly.py) · 크론 줄 스스로 넣기(four_ai_hub/cronsync.py) · 질문 차례 카운터.

실제 Worker · 판 · crontab 을 부르지 않는다: 읽기 · 쓰기 · 실행기를 가짜로 꽂는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import KST, make_store  # noqa: E402

from four_ai_hub import cronsync as CS  # noqa: E402
from four_ai_hub import hourly as H  # noqa: E402
from four_ai_hub import service  # noqa: E402

HUB = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 12, 9, 0, tzinfo=KST).timestamp()


def iso(minutes_ago: float) -> str:
    return datetime.fromtimestamp(NOW - minutes_ago * 60, KST).isoformat(timespec="seconds")


def usage_items(gpt_used=30, flash_used=15, lite_used=73, claude_used=11, lite_state="ok",
                gpt_reset="2026-12-13T09:00+09:00"):
    return [
        {"id": "workers_ai_gpt_oss", "who": "chatgpt", "tracked": True, "limit": 30, "used": gpt_used,
         "pct": round(100 * gpt_used / 30), "state": "ok", "resets_at": gpt_reset},
        {"id": "gemini_flash", "who": "gemini", "tracked": True, "limit": 18, "used": flash_used,
         "pct": round(100 * flash_used / 18), "state": "resting", "resets_at": "2026-12-12T17:00+09:00"},
        {"id": "gemini_flash_lite", "who": "gemini", "tracked": True, "limit": 450, "used": lite_used,
         "pct": round(100 * lite_used / 450), "state": lite_state, "resets_at": "2026-12-12T17:00+09:00"},
        {"id": "claude_routine_runs", "who": "claude", "tracked": True, "limit": 22, "used": claude_used,
         "pct": 50, "state": "ok", "resets_at": "2026-12-13T00:00+09:00"},
        {"id": "copilot_claude", "who": "claude", "tracked": False, "limit": 45},
    ]


class Gather(unittest.TestCase):
    def test_runs_reads_at_once_and_keeps_going_on_failure(self):
        def slow(v):
            def fn():
                time.sleep(0.3)
                return v
            return fn

        def boom():
            raise ValueError("x")
        t0 = time.monotonic()
        got, meta = H.gather({"a": slow(1), "b": slow(2), "c": slow(3), "bad": boom})
        took = time.monotonic() - t0
        self.assertLess(took, 0.8)  # 차례로 돌면 0.9초 넘는다
        self.assertEqual((got["a"], got["b"], got["c"], got["bad"]), (1, 2, 3, None))
        self.assertTrue(meta["a"]["ok"])
        self.assertEqual(meta["bad"], {"ok": False, "ms": meta["bad"]["ms"], "error": "ValueError"})

    def test_slow_read_times_out(self):
        got, meta = H.gather({"slow": lambda: time.sleep(1.5) or 1, "fast": lambda: 2}, timeout=0.3)
        self.assertEqual(got, {"slow": None, "fast": 2})
        self.assertEqual(meta["slow"]["error"], "timeout")


class Verify(unittest.TestCase):
    def test_counts_last_hour_and_flags_misses(self):
        pipes = [
            {"id": "p1", "completed_at": iso(20), "turns": [
                {"agent": "chatgpt", "status": "skipped", "reason": "quota_exhausted"},
                {"agent": "claude", "status": "skipped", "reason": "overdue:30m"},
                {"agent": "gemini", "status": "submitted"},
                {"agent": "pickle", "status": "submitted"}]},
            {"id": "p0", "completed_at": iso(90), "turns": [{"agent": "gemini", "status": "submitted"}]},
            {"id": "pf", "completed_at": iso(-5), "turns": []},  # 미래 시각은 세지 않는다
        ]
        rounds = [{"question": "A"}, {"question": "B"}, {"question": "B"}]
        v = H.verify(pipes, rounds, "r-1", "r-1", NOW)
        self.assertEqual(v["pipelines"], 1)
        self.assertEqual(v["turns"]["gemini"], {"done": 1})
        self.assertEqual(v["turns"]["chatgpt"], {"quota_exhausted": 1})
        self.assertEqual(v["missed"], {"claude:overdue": 1})
        self.assertEqual(v["published"], "same")
        self.assertEqual((v["repeat"], v["repeat_ok"]), (2, True))

    def test_publish_and_repeat_problems(self):
        v = H.verify([], [{"question": "Q"}] * 3, "r-2", "r-1", NOW)
        self.assertEqual(v["published"], "differs")
        self.assertEqual((v["repeat"], v["repeat_ok"]), (3, False))
        self.assertEqual(H.verify([], [], None, "r-1", NOW)["published"], "unknown")


class Plan(unittest.TestCase):
    def test_hour_budget_and_saving(self):
        b = H.plan(usage_items(), NOW)
        self.assertTrue(b["chatgpt"]["save"])  # 30/30 소진
        self.assertEqual(b["chatgpt"]["left"], 0)
        self.assertEqual(b["gemini"]["res"], "gemini_flash_lite")  # 쉬는 Flash 대신 몫이 큰 Lite
        self.assertFalse(b["gemini"]["save"])
        self.assertEqual(b["gemini"]["per_h"], round(377 / 8, 1))  # 17:00 초기화까지 8시간
        self.assertEqual(b["claude"]["resets"], "00:00")
        self.assertEqual(H.plan([], NOW), {})

    def test_reset_time_already_passed_counts_as_fresh(self):
        b = H.plan(usage_items(gpt_used=30, gpt_reset="2026-12-12T09:00+09:00"), NOW + 180)  # 09:03 — 09:00 초기화가 지났는데 장부는 아직 30/30
        self.assertEqual((b["chatgpt"]["pct"], b["chatgpt"]["left"], b["chatgpt"]["save"]), (0, 30, False))
        self.assertIsNone(b["chatgpt"]["resets"])
        self.assertEqual(b["chatgpt"]["per_h"], round(30 / 24, 1))
        self.assertTrue(H.plan(usage_items(gpt_used=30, gpt_reset="2026-12-12T09:00+09:00"), NOW - 60)["chatgpt"]["save"])  # 08:59 — 아직 소진

    def test_hot_or_resting_is_saved(self):
        self.assertTrue(H.plan(usage_items(lite_used=400), NOW)["gemini"]["save"])
        self.assertTrue(H.plan(usage_items(lite_state="resting"), NOW)["gemini"]["save"])


class Route(unittest.TestCase):
    def test_oldest_waiting_any_task_goes_to_roomiest_hub_ai(self):
        budget = H.plan(usage_items(gpt_used=3), NOW)
        tasks = [{"id": "T7", "kind": "task", "title": "새 일", "owner": "any", "state": "todo", "ago_s": 600},
                 {"id": "T5", "kind": "task", "title": "오래된 일", "owner": "any", "state": "todo", "ago_s": 7200,
                  "by": "user"},
                 {"id": "T6", "kind": "ask", "title": "질문", "owner": "any", "state": "todo", "ago_s": 9000},
                 {"id": "T4", "kind": "task", "title": "맡은 일", "owner": "claude", "state": "todo", "ago_s": 9000}]
        task, agent = H.route(tasks, budget)
        self.assertEqual(task["id"], "T5")
        self.assertEqual(agent, "gemini")  # Lite 1시간 몫 47 > gpt-oss 27/24시간 1.1

    def test_no_route_when_everyone_saves_or_wrote_it(self):
        budget = H.plan(usage_items(lite_used=400), NOW)  # 둘 다 아낌
        t = [{"id": "T5", "kind": "task", "title": "일", "owner": "any", "state": "todo", "ago_s": 7200}]
        self.assertIsNone(H.route(t, budget))
        budget = H.plan(usage_items(gpt_used=30), NOW)  # gemini 만 여유
        t[0]["by"] = "gemini"
        self.assertIsNone(H.route(t, budget))
        self.assertIsNone(H.route([], budget))


class Memory(unittest.TestCase):
    def test_new_promotions_in_a_day_newest_first(self):
        rows = [{"key": "a", "text": "옛것", "promoted_at": iso(60 * 30)},
                {"key": "b", "text": "둘째", "promoted_at": iso(120), "agents": ["gemini", "pickle"], "round": "r4-x"},
                {"key": "c", "text": "첫째", "promoted_at": iso(10)},
                {"key": "d", "text": "이미 나눔", "promoted_at": iso(5)},
                {"key": "e", "text": "셋째", "promoted_at": iso(200)}]
        out = H.memory_to_share(rows, ["d"], NOW)
        self.assertEqual([r["key"] for r in out], ["c", "b"])
        self.assertEqual(H.memory_text(rows[1]), "[4AI 합의 · Gemini·피클 · r4-x] 둘째")


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "pipelines.jsonl").write_text(json.dumps({"id": "p1", "completed_at": iso(15), "turns": [
            {"agent": "chatgpt", "status": "skipped", "reason": "quota_exhausted"},
            {"agent": "gemini", "status": "submitted"}]}) + "\n", encoding="utf-8")
        (self.root / "rounds.jsonl").write_text(json.dumps({"question": "Q1"}) + "\n", encoding="utf-8")
        (self.root / "memory.jsonl").write_text(
            json.dumps({"key": "k1", "text": "HOT 은 2048바이트 이하", "agents": ["gemini", "pickle"],
                        "round": "r4-1", "promoted_at": iso(30)}) + "\n", encoding="utf-8")
        (self.root / "state.json").write_text(json.dumps({"round_id": "r4-1"}), encoding="utf-8")
        self.board_posts, self.notes, self.applied = [], [], []
        self.env = {"FOURAI_BOARD": "1"}

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, **kw):
        args = dict(node="h1", now=NOW, environ=self.env,
                    read_remote=lambda: {"round_id": "r4-1"},
                    read_board=lambda: {"tasks": [{"id": "T9", "kind": "task", "title": "누가 해 줘", "owner": "any",
                                                   "state": "todo", "ago_s": 4000, "by": "user"}]},
                    read_usage=lambda: {"ai": usage_items()},
                    post_board=lambda body: self.board_posts.append(body) or (200, {"ok": True}, ""),
                    post_note=lambda body: self.notes.append(body) or (200, {"ok": True}, ""),
                    apply=lambda: self.applied.append(1) or {"action": "spawned"},
                    deploy_info=lambda: {"in_sync": True})
        args.update(kw)
        return H.run(self.root, **args)

    def test_one_run_does_all_six(self):
        out = self.go()
        self.assertEqual(out["action"], "ran")
        self.assertEqual(set(out["reads"]), {"local", "remote", "board", "usage"})  # ① 한꺼번에 읽음
        self.assertEqual(out["verify"]["published"], "same")  # ② 재조회
        self.assertTrue(out["budget"]["chatgpt"]["save"])  # ③
        self.assertEqual(out["routed"], "T9→Gemini")  # ④ 넘김
        upd = [b for b in self.board_posts if b["action"] == "update"]
        self.assertEqual((upd[0]["id"], upd[0]["owner"]), ("T9", "gemini"))
        says = {b.get("as", "hub"): b for b in self.board_posts if b["action"] == "status"}
        self.assertEqual(set(says), {"chatgpt", "gemini", "hub"})
        self.assertEqual(says["chatgpt"]["state"], "blocked")
        self.assertIn("정각 원탁 09시 — 지난 1시간 냄 0", says["chatgpt"]["doing"])
        self.assertIn("한도 100% 아낌(→09:00 초기화)", says["chatgpt"]["doing"])
        self.assertEqual(says["gemini"]["state"], "working")
        self.assertLessEqual(max(len(b["doing"]) for b in says.values()), 120)
        self.assertEqual(out["memory_shared"], 1)  # ⑤
        self.assertEqual(self.notes, [{"text": "[4AI 합의 · Gemini·피클 · r4-1] HOT 은 2048바이트 이하", "type": "state"}])
        self.assertEqual(self.applied, [])  # ⑥ 최신이면 손대지 않음
        self.assertIn("09:00 파이프라인 1건", out["line"])
        self.assertIn("기억 공유 1", out["line"])
        saved = json.loads((self.root / H.LAST_FILE).read_text(encoding="utf-8"))
        self.assertEqual(saved["shared_keys"], ["k1"])
        self.assertEqual(len((self.root / H.LOG_FILE).read_text(encoding="utf-8").splitlines()), 1)

    def test_second_run_does_not_reshare_and_applies_when_behind(self):
        self.go()
        self.notes.clear()
        out = self.go(deploy_info=lambda: {"in_sync": False})
        self.assertEqual(self.notes, [])
        self.assertEqual(out["memory_shared"], 0)
        self.assertEqual(self.applied, [1])
        self.assertEqual(out["applied"], "spawned")
        self.assertIn("적용 spawned", out["line"])

    def test_failed_note_is_retried_next_time(self):
        out = self.go(post_note=lambda body: (503, {"ok": False, "error": "relay_not_deployed"}, ""))
        self.assertEqual(out["memory_shared"], 0)
        self.go()
        self.assertEqual(len(self.notes), 1)

    def test_board_off_writes_nothing_but_still_records(self):
        self.env = {"FOURAI_BOARD": "0"}
        out = self.go()
        self.assertEqual((self.board_posts, self.notes, out["said"], out["routed"]), ([], [], {}, None))
        self.assertTrue((self.root / H.LAST_FILE).exists())

    def test_reads_failing_still_records_a_line(self):
        def bad():
            raise OSError("down")
        out = self.go(read_remote=bad, read_board=bad, read_usage=bad)
        self.assertEqual(out["action"], "ran")
        self.assertIn("못 읽음", out["line"])
        self.assertEqual(out["verify"]["published"], "unknown")

    def test_off_and_standby(self):
        self.assertEqual(self.go(environ={"FOURAI_HOURLY": "0"})["action"], "off")
        out = self.go(standby=True, node="h2", read_status=lambda: {"nodes": {"h1": {"age_s": 120}}})
        self.assertEqual((out["action"], out["why"]), ("skipped", "h1_alive"))
        out = self.go(standby=True, node="h2", read_status=lambda: {"nodes": {"h1": {"age_s": 4000}}})
        self.assertEqual(out["action"], "ran")
        self.assertTrue(out["standby"])


class Cli(unittest.TestCase):
    def test_hourly_command_runs_without_bridge(self):
        with tempfile.TemporaryDirectory() as d:
            res = subprocess.run([sys.executable, "-B", str(HUB / "4ai.py"), "--root", str(Path(d) / "hub"), "hourly", "--json"],
                                 capture_output=True, text=True, timeout=120, env={**os.environ})
            self.assertEqual(res.returncode, 0, res.stderr[-800:])
            out = json.loads(res.stdout.strip().splitlines()[-1])
            self.assertEqual(out["action"], "ran")
            self.assertEqual(out["said"], {})
            self.assertTrue((Path(d) / "hub" / H.LAST_FILE).exists())


class FakeCrontab:
    def __init__(self, text="", fail_install=False, garble=False, missing=False):
        self.text, self.fail_install, self.garble, self.missing = text, fail_install, garble, missing
        self.installs = []

    def __call__(self, cmd, input=None, **kw):
        if cmd == ["crontab", "-l"]:
            if self.missing and not self.installs:
                return SimpleNamespace(returncode=1, stdout="", stderr="no crontab for ubuntu")
            return SimpleNamespace(returncode=0, stdout=self.text, stderr="")
        if cmd == ["crontab", "-"]:
            self.installs.append(input)
            if self.fail_install and len(self.installs) == 1:
                return SimpleNamespace(returncode=1, stdout="", stderr="bad")
            self.text = input + ("# garbled\n" if self.garble and len(self.installs) == 1 else "")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        raise AssertionError(cmd)


class Cronsync(unittest.TestCase):
    OLD = "4-59/10 * * * * nice -n 19 timeout 300 /usr/bin/python3 $HOME/4ai-hub/4ai.py round --pipeline\n" \
          "5,35 * * * * $HOME/pickle-memory/tools/sync.sh\n"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.here = self.home / "4ai-hub"
        self.here.mkdir()
        self.env = {}

    def tearDown(self):
        self.tmp.cleanup()

    def ensure(self, fake, node="h1", here=None, now=1000.0):
        return CS.ensure(self.here, here or self.here, node=node, home=self.home, run=fake, environ=self.env, now=now)

    def test_adds_one_line_and_keeps_the_rest(self):
        fake = FakeCrontab(self.OLD)
        self.assertEqual(self.ensure(fake), {"action": "added", "node": "h1"})
        self.assertTrue(fake.text.startswith(self.OLD))
        added = fake.text[len(self.OLD):].splitlines()
        self.assertEqual(added, [CS.COMMENT, CS.LINES["h1"]])
        self.assertEqual(self.ensure(fake), {"action": "same"})
        self.assertEqual(len(fake.installs), 1)

    def test_h2_runs_standby_and_empty_crontab(self):
        fake = FakeCrontab(missing=True)
        self.assertEqual(self.ensure(fake, node="h2")["action"], "added")
        self.assertIn("hourly --standby", fake.text)
        self.assertTrue(fake.text.startswith(CS.COMMENT))

    def test_guards(self):
        fake = FakeCrontab(self.OLD)
        self.assertEqual(self.ensure(fake, node=""), {"action": "not_oracle"})
        self.assertEqual(self.ensure(fake, here=self.home / "elsewhere"), {"action": "not_installed"})
        self.env = {"FOURAI_CRONSYNC": "0"}
        self.assertEqual(self.ensure(fake), {"action": "off"})
        self.assertEqual(fake.installs, [])

    def test_mismatch_is_rolled_back_and_retried_after_a_day(self):
        fake = FakeCrontab(self.OLD, garble=True)
        self.assertEqual(self.ensure(fake), {"action": "failed"})
        self.assertEqual(fake.text, self.OLD)  # 되돌림
        self.assertEqual(self.ensure(fake, now=2000.0), {"action": "skipped_failed"})
        fake.garble = False
        self.assertEqual(self.ensure(fake, now=1000.0 + CS.RETRY_S + 1)["action"], "added")

    def test_install_error_restores(self):
        fake = FakeCrontab(self.OLD, fail_install=True)
        self.assertEqual(self.ensure(fake), {"action": "failed"})
        self.assertEqual(fake.installs[-1], self.OLD)

    def test_installer_and_cronsync_agree(self):
        path = HUB / "deploy" / "install_oracle.py"
        if not path.exists():  # 오라클 selfupdate 임시 트리에는 설치 스크립트가 없다(DEPLOY_FILES 밖)
            self.skipTest("no installer in this tree")
        src = path.read_text(encoding="utf-8")
        self.assertIn("4ai.py hourly{'' if tag == '1' else ' --standby'}", src)
        self.assertIn(CS.MARK, CS.LINES["h1"])
        self.assertIn(CS.MARK, CS.LINES["h2"])


class QuestionTurn(unittest.TestCase):
    def test_question_follows_round_counter_not_capped_log(self):
        with tempfile.TemporaryDirectory() as d:
            store = make_store(Path(d))
            store.write_state({"rounds": 7})
            self.assertEqual(service._next_question(store), service.DEFAULT_QUESTIONS[7 % 5])
            store.write_state({"rounds": 2003})  # 기록은 2,000줄에서 잘려도 카운터는 계속 간다
            self.assertEqual(service._next_question(store), service.DEFAULT_QUESTIONS[2003 % 5])


if __name__ == "__main__":
    unittest.main()
