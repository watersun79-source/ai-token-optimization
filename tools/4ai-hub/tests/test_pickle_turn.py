# -*- coding: utf-8 -*-
"""pickle_turn — gemini(3/4) 직후 pickle(4/4) 즉시 완주 시험."""
import fcntl
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pickle_turn  # noqa: E402
from four_ai_hub import memory, pipeline, schema, service  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_store, recent, submission  # noqa: E402


def canonical(store):
    return memory.canonical_sha(store.repo())


class TestPickleTurn(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    # ── 도우미
    def _fill(self, agents=("chatgpt", "claude", "gemini"), question="즉시 완주 시험"):
        for agent in agents:
            raw = submission(agent, key="k.one", status="확정")
            raw["canonical_sha"] = canonical(self.store)
            out = service.submit_pipeline_turn(self.store, agent, raw, question=question)
            self.assertTrue(out["ok"], out)
        return pipeline.PipelineStore(self.store.root).load()

    # ── 시험
    def test_advances_gemini_to_pickle_and_completes(self):
        p = self._fill()
        self.assertEqual(pipeline.expected_agent(p), "pickle")
        out = pickle_turn.advance(self.store.root)
        self.assertEqual(out["action"], "completed", out)
        self.assertEqual(out["via"], "local")
        self.assertEqual(out["progress"], "4/4")
        self.assertEqual(out["quorum"], "4/4")
        self.assertGreaterEqual(float(out["reward"]), 8.0)

        after = pipeline.PipelineStore(self.store.root).load()
        self.assertEqual(after["status"], "completed")
        self.assertEqual(pipeline.progress(after), "4/4")
        self.assertEqual(len(after["submissions"]), 4)
        turn = pipeline.turn_for(after, "pickle")
        self.assertEqual(turn["status"], "submitted")
        self.assertEqual(turn["mode"], "local")
        st = self.store.state()
        self.assertEqual(st["pipeline"]["progress"], "4/4")
        self.assertEqual(st["round_id"], out["round"])

    def test_idle_and_no_new_pipeline_when_completed(self):
        self._fill()
        pickle_turn.advance(self.store.root)
        pid = pipeline.PipelineStore(self.store.root).load()["id"]
        rounds_before = len(self.store.rounds())
        out = pickle_turn.advance(self.store.root)
        self.assertEqual(out["action"], "idle")
        self.assertEqual(out["why"], "pipeline_completed")
        after = pipeline.PipelineStore(self.store.root).load()
        self.assertEqual(after["id"], pid)  # 새 파이프라인을 만들지 않는다
        self.assertEqual(after["status"], "completed")
        self.assertEqual(len(self.store.rounds()), rounds_before)  # 회차 재계상 없음

    def test_idle_when_turn_is_not_pickle(self):
        self._fill(agents=("chatgpt", "claude"))
        before = pipeline.PipelineStore(self.store.root).load()
        out = pickle_turn.advance(self.store.root)
        self.assertEqual(out["action"], "idle")
        self.assertEqual(out["why"], "turn=gemini")
        after = pipeline.PipelineStore(self.store.root).load()
        self.assertEqual(pipeline.progress(after), pipeline.progress(before))
        self.assertIsNone(pipeline.turn_for(after, "pickle")["submission_id"])

    def test_accepts_hubstore_object(self):
        # gemini_worker 는 이미 만든 HubStore 를 그대로 넘긴다.
        self._fill()
        out = pickle_turn.advance(self.store)
        self.assertEqual(out["action"], "completed", out)
        self.assertEqual(pickle_turn.inspect(self.store)["why"], "pipeline_completed")

    def test_idle_when_no_pipeline(self):
        out = pickle_turn.advance(self.store.root)
        self.assertEqual(out["action"], "idle")
        self.assertEqual(out["why"], "no_pipeline")
        self.assertFalse((self.store.root / "pipeline.json").exists())

    def test_human_queued_pickle_is_used_first(self):
        self._fill()
        raw = submission("pickle", key="human.k", text="사람이 올린 피클 판단", status="확정")
        raw["canonical_sha"] = canonical(self.store)
        sub, errors, _ = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])  # 허브 /submit 과 같은 경로(inbox 만)
        out = pickle_turn.advance(self.store.root)
        self.assertEqual(out["action"], "completed", out)
        self.assertEqual(out["via"], "inbox")
        after = pipeline.PipelineStore(self.store.root).load()
        turn = pipeline.turn_for(after, "pickle")
        self.assertEqual(turn["mode"], "live")
        self.assertEqual(turn["submission_id"], sub["submission_id"])

    def test_stale_inbox_pickle_from_previous_round_is_ignored(self):
        # 앞 회차(다른 파이프라인)에서 남은 pickle 제출은 다시 세지 않는다.
        raw = submission("pickle", key="old.k", text="지난 회차 제출", status="확정")
        raw["created_at"] = recent(-60 * 30)  # 30시간 전 — 큐(24시간) 밖, 제출 유효기간(7일) 안
        raw["canonical_sha"] = canonical(self.store)
        sub, errors, _ = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])
        self._fill()
        out = pickle_turn.advance(self.store.root)
        self.assertEqual(out["action"], "completed")
        self.assertEqual(out["via"], "local")  # 낡은 inbox 제출을 쓰지 않는다

    def test_busy_when_another_advance_holds_lock(self):
        self._fill()
        lock_path = self.store.root / "pickle-turn.lock"
        fh = open(lock_path, "w")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            out = pickle_turn.advance(self.store.root)
            self.assertEqual(out["action"], "busy")
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()

    def test_check_does_not_write(self):
        self._fill()
        before = (self.store.root / "pipeline.json").read_text(encoding="utf-8")
        out = pickle_turn.advance(self.store.root, reason="test", write=False)
        self.assertEqual(out["action"], "would_submit")
        self.assertEqual(out["via"], "local")
        self.assertGreaterEqual(out["claims"], 1)
        self.assertEqual((self.store.root / "pipeline.json").read_text(encoding="utf-8"), before)
        self.assertEqual(pipeline.expected_agent(pipeline.PipelineStore(self.store.root).load()), "pickle")

    def test_inspect_reports_ready(self):
        self._fill()
        out = pickle_turn.inspect(self.store.root)
        self.assertEqual(out["why"], "ready")
        self.assertEqual(out["pipeline"]["current"], "pickle")
        self.assertEqual(out["pipeline"]["progress"], "3/4")

    def test_proposal_is_pii_safe_and_cites_memory(self):
        self._fill()
        p = pipeline.PipelineStore(self.store.root).load()
        proposal = pickle_turn.propose(self.store, p)
        self.assertEqual(proposal["agent"], "pickle")
        self.assertEqual(proposal["mode"], "local")
        self.assertTrue(proposal["claims"])
        for claim in proposal["claims"]:
            self.assertIn(claim["status"], ("확정", "미검증", "가설"))
            self.assertIsInstance(claim.get("evidence"), list)


if __name__ == "__main__":
    unittest.main()
