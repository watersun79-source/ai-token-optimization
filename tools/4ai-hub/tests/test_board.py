# -*- coding: utf-8 -*-
"""협업 판(Worker /4ai/board) — 판의 질문을 파이프라인 회차로 받고, 끝나면 결과를 달아 닫는다.

실제 Worker 를 부르지 않는다: board._config · board._request 를 가짜로 바꾼다.
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_store  # noqa: E402

from four_ai_hub import board as B  # noqa: E402
from four_ai_hub import pipeline, service  # noqa: E402

TASKS = [
    {"id": "T1", "kind": "task", "title": "보통 일", "owner": "any", "state": "todo", "ago_s": 9000},
    {"id": "T2", "kind": "ask", "title": "사람 몫 질문", "owner": "user", "state": "todo", "ago_s": 8000},
    {"id": "T3", "kind": "ask", "title": "gpt-oss 하루 30회를 어디에 먼저 쓸까", "detail": "밤 회차 · 낮 회차 비교",
     "owner": "4ai", "state": "todo", "ago_s": 7000},
    {"id": "T4", "kind": "ask", "title": "새 질문", "owner": "any", "state": "todo", "ago_s": 60},
    {"id": "T5", "kind": "ask", "title": "이미 도는 질문", "owner": "4ai", "state": "doing", "ago_s": 99999},
]


class FakeWorker:
    def __init__(self, tasks=None, get_status=200, post_status=200):
        self.tasks = list(TASKS if tasks is None else tasks)
        self.get_status = get_status
        self.post_status = post_status
        self.calls = []

    def __call__(self, method, url, token, body=None, timeout=20):
        self.calls.append((method, url, token, body))
        if method == "GET":
            if self.get_status != 200:
                return self.get_status, {"error": "not_found"}, f"http_{self.get_status}"
            return 200, {"ok": True, "tasks": self.tasks}, ""
        if self.post_status != 200:
            return self.post_status, {"ok": False, "error": "no_task"}, f"http_{self.post_status}"
        return 200, {"ok": True, "id": body.get("id"), "task": {"id": body.get("id"), "state": body.get("state")}}, ""


class BoardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"FOURAI_BOARD": "1"})
        self.env.start()
        self.cfg = mock.patch.object(B, "_config", lambda keys_path=None: ("https://hub.test", "oracle-tok"))
        self.cfg.start()

    def tearDown(self):
        self.cfg.stop()
        self.env.stop()
        self.tmp.cleanup()


class TestPick(unittest.TestCase):
    def test_pick_oldest_open_ask_for_4ai(self):
        self.assertEqual(B.pick_ask(TASKS)["id"], "T3")  # 일 · 사람 몫 · 이미 도는 것은 빼고 가장 오래 기다린 것

    def test_tie_goes_to_smaller_number(self):
        tie = [{"id": "T12", "kind": "ask", "title": "b", "owner": "any", "state": "todo", "ago_s": 5},
               {"id": "T9", "kind": "ask", "title": "a", "owner": "4ai", "state": "todo", "ago_s": 5}]
        self.assertEqual(B.pick_ask(tie)["id"], "T9")

    def test_none(self):
        self.assertIsNone(B.pick_ask([]))
        self.assertIsNone(B.pick_ask([TASKS[0], TASKS[1], TASKS[4]]))

    def test_question_with_detail(self):
        self.assertEqual(B.question_of(TASKS[2]), "gpt-oss 하루 30회를 어디에 먼저 쓸까 — 밤 회차 · 낮 회차 비교")
        self.assertEqual(B.question_of(TASKS[3]), "새 질문")

    def test_result_note_short(self):
        st = {"confirmed": [{"text": "밤 회차에 " + "가" * 300}, {"text": "낮은 몫 아낌"}, {"text": "셋째"}],
              "unverified": [{}, {}], "next_actions": ["피클이 상한 조정"], "quorum": "3/4"}
        note = B.result_note(st, "p-1")
        self.assertLessEqual(len(note), 400)
        self.assertIn("확정: 밤 회차에", note)
        self.assertIn("낮은 몫 아낌", note)
        self.assertNotIn("셋째", note)
        self.assertIn("미검증 2", note)
        self.assertIn("다음: 피클이 상한 조정", note)
        self.assertIn("참여 3/4", note)
        self.assertTrue(note.endswith("(p-1)"))
        self.assertEqual(B.result_note({}), "확정 없음 · 미검증 0")


class TestTakeAndFinish(BoardCase):
    def test_disabled_by_env(self):
        fake = FakeWorker()
        with mock.patch.dict(os.environ, {"FOURAI_BOARD": "0"}), mock.patch.object(B, "_request", fake):
            self.assertIsNone(B.take_ask(self.root, "p-1"))
            self.assertFalse(B.finish(self.root, "T3", {}, "p-1"))
        self.assertEqual(fake.calls, [])

    def test_no_bridge_config(self):
        fake = FakeWorker()
        with mock.patch.object(B, "_config", lambda keys_path=None: ("", "")), mock.patch.object(B, "_request", fake):
            self.assertIsNone(B.take_ask(self.root, "p-1"))
        self.assertEqual(fake.calls, [])

    def test_take_claims_doing(self):
        fake = FakeWorker()
        with mock.patch.object(B, "_request", fake):
            got = B.take_ask(self.root, "p-2026", now=1000.0)
        self.assertEqual(got, {"id": "T3", "question": "gpt-oss 하루 30회를 어디에 먼저 쓸까 — 밤 회차 · 낮 회차 비교"})
        self.assertEqual([c[0] for c in fake.calls], ["GET", "POST"])
        self.assertEqual(fake.calls[0][1], "https://hub.test/4ai/board")
        body = fake.calls[1][3]
        self.assertEqual(body, {"action": "update", "id": "T3", "state": "doing", "note": "p-2026 회차 질문으로 받음"})
        self.assertEqual(B._read_mark(self.root)["took"], "T3")

    def test_nothing_to_take_means_one_get(self):
        fake = FakeWorker(tasks=[TASKS[0]])
        with mock.patch.object(B, "_request", fake):
            self.assertIsNone(B.take_ask(self.root, "p-1"))
        self.assertEqual([c[0] for c in fake.calls], ["GET"])

    def test_unreachable_cools_down(self):
        fake = FakeWorker(get_status=404)   # 판이 아직 배포 전인 Worker
        with mock.patch.object(B, "_request", fake):
            self.assertIsNone(B.take_ask(self.root, "p-1", now=1000.0))
            self.assertIsNone(B.take_ask(self.root, "p-2", now=1000.0 + B.COOLDOWN_S - 1))
            self.assertEqual(len(fake.calls), 1)   # 10분 동안 다시 부르지 않는다
            fake.get_status = 200
            self.assertEqual(B.take_ask(self.root, "p-3", now=1000.0 + B.COOLDOWN_S + 1)["id"], "T3")
        self.assertEqual(B._read_mark(self.root)["fail_at"], 0)

    def test_claim_failure_does_not_take(self):
        fake = FakeWorker(post_status=400)
        with mock.patch.object(B, "_request", fake):
            self.assertIsNone(B.take_ask(self.root, "p-1"))

    def test_finish_posts_done_with_result(self):
        fake = FakeWorker()
        st = {"confirmed": [{"text": "밤 회차에 먼저 쓴다"}], "unverified": [], "next_actions": [], "quorum": "4/4"}
        with mock.patch.object(B, "_request", fake):
            self.assertTrue(B.finish(self.root, "T3", st, "p-9"))
            self.assertFalse(B.finish(self.root, None, st, "p-9"))
        self.assertEqual(len(fake.calls), 1)
        body = fake.calls[0][3]
        self.assertEqual((body["action"], body["id"], body["state"]), ("update", "T3", "done"))
        self.assertEqual(body["note"], "확정: 밤 회차에 먼저 쓴다 · 미검증 0 · 참여 4/4 (p-9)")


class TestPipelineUsesBoard(BoardCase):
    def setUp(self):
        super().setUp()
        self.store = make_store(self.root / "hub")

    def test_round_takes_board_question_and_closes_it(self):
        fake = FakeWorker()
        with mock.patch.object(B, "_request", fake):
            result = service.run_pipeline(self.store, allow_mock=True)
        self.assertTrue(result["complete"])
        self.assertEqual(result["pipeline"]["question"], "gpt-oss 하루 30회를 어디에 먼저 쓸까 — 밤 회차 · 낮 회차 비교")
        self.assertEqual(result["pipeline"]["board_task"], "T3")
        self.assertTrue(result["board"])
        posts = [c[3] for c in fake.calls if c[0] == "POST"]
        self.assertEqual([(b["id"], b["state"]) for b in posts], [("T3", "doing"), ("T3", "done")])
        self.assertIn("미검증", posts[1]["note"])
        self.assertEqual(result["state"]["pipeline"]["board_task"], "T3")

    def test_explicit_question_skips_board(self):
        fake = FakeWorker()
        with mock.patch.object(B, "_request", fake):
            result = service.run_pipeline(self.store, question="따로 받은 질문", allow_mock=True)
        self.assertEqual(result["pipeline"]["question"], "따로 받은 질문")
        self.assertNotIn("board_task", result["pipeline"])
        self.assertEqual(fake.calls, [])

    def test_no_ask_falls_back_to_default_questions(self):
        fake = FakeWorker(tasks=[])
        with mock.patch.object(B, "_request", fake):
            result = service.run_pipeline(self.store, allow_mock=True)
        self.assertIn(result["pipeline"]["question"], service.DEFAULT_QUESTIONS)
        self.assertNotIn("board", result)

    def test_manual_turns_close_board_task(self):
        from helpers import submission
        fake = FakeWorker()
        with mock.patch.object(B, "_request", fake):
            for a in pipeline.ORDER:
                last = service.submit_pipeline_turn(self.store, a, submission(a, key="k", status="확정"))
        self.assertTrue(last["ok"])
        self.assertTrue(last["board"])
        self.assertEqual([(c[3]["id"], c[3]["state"]) for c in fake.calls if c[0] == "POST"], [("T3", "doing"), ("T3", "done")])


class TestCli(unittest.TestCase):
    def test_target_prefers_slot_token(self):
        with mock.patch.object(B, "_config", lambda keys_path=None: ("", "oracle-tok")):
            self.assertEqual(B.cli_target(environ={"FOURAI_BOARD_TOKEN": "slot"}), (B.DEFAULT_URL, "slot", "slot"))
            self.assertEqual(B.cli_target(environ={}), (B.DEFAULT_URL, "oracle-tok", "oracle"))
        with mock.patch.object(B, "_config", lambda keys_path=None: ("https://x.test/", "")):
            self.assertEqual(B.cli_target(environ={}), ("https://x.test", "", ""))

    def test_body_drops_empty(self):
        args = SimpleNamespace(doing=None, state="done", title=None, detail="", kind=None, owner=None, id="T3",
                               note="끝", as_="gemini")
        self.assertEqual(B.cli_body("update", args), {"action": "update", "state": "done", "id": "T3", "note": "끝", "as": "gemini"})


class TestDeployed(unittest.TestCase):
    def test_board_files_ship_to_oracle(self):
        from four_ai_hub import selfupdate as SU
        self.assertIn("four_ai_hub/board.py", SU.DEPLOY_FILES)
        self.assertIn("tests/test_board.py", SU.DEPLOY_FILES)


if __name__ == "__main__":
    unittest.main()
