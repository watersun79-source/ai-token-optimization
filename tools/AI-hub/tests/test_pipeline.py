# -*- coding: utf-8 -*-
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters import base as adapter_base  # noqa: E402
from ai_hub import consensus, memory, pipeline, schema, service  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_store, recent, submission  # noqa: E402


def norm(**kw):
    sub, errors, _ = schema.validate_submission(submission(**kw))
    assert sub is not None, errors
    return sub


class TestPipelineUnit(unittest.TestCase):
    def test_order_is_chatgpt_claude_gemini_pickle(self):
        self.assertEqual(pipeline.ORDER, ("chatgpt", "claude", "gemini", "pickle"))

    def test_new_pipeline_starts_with_chatgpt(self):
        p = pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00")
        self.assertEqual(pipeline.expected_agent(p), "chatgpt")
        self.assertEqual(pipeline.progress(p), "0/4")
        self.assertEqual(len(p["turns"]), 4)

    def test_record_turn_enforces_order(self):
        p = pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00")
        with self.assertRaises(ValueError):
            pipeline.record_turn(p, "claude", norm(agent="claude"), "live", None)
        pipeline.record_turn(p, "chatgpt", norm(agent="chatgpt"), "live", {"to": "claude"})
        self.assertEqual(pipeline.expected_agent(p), "claude")
        self.assertEqual(pipeline.progress(p), "1/4")

    def test_completion_sets_status(self):
        p = pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00")
        for agent in pipeline.ORDER:
            pipeline.record_turn(p, agent, norm(agent=agent), "live", None)
        self.assertEqual(p["status"], "completed")
        self.assertIsNone(pipeline.expected_agent(p))

    def test_next_agent(self):
        self.assertEqual(pipeline.next_agent("chatgpt"), "claude")
        self.assertEqual(pipeline.next_agent("gemini"), "pickle")
        self.assertIsNone(pipeline.next_agent("pickle"))

    def test_build_handoff_extracts_previous_result(self):
        a = norm(agent="chatgpt", key="k1", text="HOT 은 2048바이트 이하", status="확정")
        b = norm(agent="claude", key="k1", text="HOT 은 2048바이트 이하", status="확정",
                 actions=["다음에 WARM 크기 확인"])
        out = consensus.build_consensus([a, b])
        h = pipeline.build_handoff(out, [a, b], "claude", "a" * 64, "질문")
        self.assertEqual(h["to"], "gemini")
        self.assertTrue(h["confirmed"])
        self.assertEqual(h["confirmed"][0]["key"], "k1")
        self.assertIn("다음에 WARM 크기 확인", h["next_actions"])
        self.assertIn("[확정]", pipeline.handoff_text(h))

    def test_handoff_unverified_and_open_questions(self):
        a = norm(agent="chatgpt", key="k2", text="아직 확인 안 된 주장", status="미검증")
        out = consensus.build_consensus([a])
        h = pipeline.build_handoff(out, [a], "chatgpt", "a" * 64, "q")
        self.assertEqual(h["to"], "claude")
        self.assertTrue(h["unverified"])
        self.assertIn("k2", h["open_questions"])
        self.assertIn("미검증", pipeline.handoff_text(h))

    def test_summary_shape(self):
        p = pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00")
        s = pipeline.summary(p)
        self.assertEqual(s["order"], list(pipeline.ORDER))
        self.assertEqual(s["current"], "chatgpt")
        self.assertEqual(s["progress"], "0/4")

    def test_summary_shows_why_a_turn_was_skipped(self):
        p = pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00")
        pipeline.skip_turn(p, "chatgpt", "2026-12-06T14:01:00+09:00", reason="bridge_error:http_502:ai_error;skip_now")
        turns = pipeline.summary(p)["turns"]
        self.assertEqual(turns[0]["skip_reason"], "bridge_error:http_502:ai_error;skip_now")
        self.assertNotIn("skip_reason", turns[1])  # 기다리는 차례에는 없다

    def test_public_turn_keeps_skip_now_visible_and_mode_timeout(self):
        """T630: 즉시 건너뜀(skip_now)과 시한 초과를 공개 차례에서 가를 수 있다 — mode 는 예전 그대로 timeout."""
        p = pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00")
        pipeline.skip_turn(p, "chatgpt", "2026-12-06T14:01:00+09:00", reason="quota_paced;skip_now")
        first = pipeline.summary(p)["turns"][0]
        self.assertEqual((first["mode"], first["skip_now"]), ("timeout", True))
        self.assertEqual(first["skip_reason"], "quota_paced;skip_now")
        self.assertTrue(p["turns"][0]["skip_now"])
        pipeline.skip_turn(p, "claude", "2026-12-06T14:31:00+09:00", reason="overdue>30m;waiting")
        second = pipeline.summary(p)["turns"][1]
        self.assertEqual((second["mode"], second["skip_now"]), ("timeout", False))
        self.assertEqual(second["skip_reason"], "overdue>30m;waiting")

    def test_old_pipeline_json_without_skip_now_is_derived_from_reason(self):
        p = pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00")
        p["turns"][0].update(status="skipped", mode="timeout", skip_reason="no_fire;skip_now")
        p["turns"][1].update(status="skipped", mode="timeout", skip_reason="overdue>30m;waiting")
        turns = pipeline.summary(p)["turns"]
        self.assertEqual((turns[0]["skip_now"], turns[1]["skip_now"]), (True, False))
        self.assertEqual((turns[0]["mode"], turns[1]["mode"]), ("timeout", "timeout"))

    def test_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            ps = pipeline.PipelineStore(tmp)
            self.assertIsNone(ps.load())
            ps.save(pipeline.new_pipeline("q", "a" * 64, "2026-12-06T14:00:00+09:00"))
            self.assertEqual(ps.load()["question"], "q")


class TestPipelineFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_manual_turn_order_and_handoff(self):
        first = service.submit_pipeline_turn(self.store, "chatgpt",
                                             submission("chatgpt", key="k", status="확정"),
                                             question="질문")
        self.assertTrue(first["ok"])
        self.assertEqual(first["next"], "claude")
        self.assertTrue(first["handoff_out"]["confirmed"])

        with self.assertRaises(ValueError):
            service.submit_pipeline_turn(self.store, "gemini",
                                         submission("gemini", key="k"))

        status = service.pipeline_status(self.store)
        self.assertEqual(status["next_agent"], "claude")
        self.assertTrue(status["handoff_to_next"]["confirmed"])

    def test_full_manual_pipeline_finalizes(self):
        q = "파이프라인 시험"
        service.submit_pipeline_turn(self.store, "chatgpt",
                                     submission("chatgpt", key="k", status="확정"), question=q)
        service.submit_pipeline_turn(self.store, "claude",
                                     submission("claude", key="k", status="확정"), question=q)
        service.submit_pipeline_turn(self.store, "gemini",
                                     submission("gemini", key="k", status="확정"), question=q)
        last = service.submit_pipeline_turn(self.store, "pickle",
                                            submission("pickle", key="k", status="확정"), question=q)
        self.assertTrue(last["ok"])
        self.assertIn("state", last)
        st = last["state"]
        self.assertEqual(st["quorum"], "4/4")
        self.assertEqual(st["pipeline"]["status"], "completed")
        self.assertEqual(st["pipeline"]["progress"], "4/4")
        self.assertGreaterEqual(st["rl_4ai_reward"], 8.0)

    def test_auto_pipeline_with_mock(self):
        result = service.run_pipeline(self.store, question="자동 파이프라인", allow_mock=True)
        self.assertTrue(result["complete"])
        modes = [row["mode"] for row in result["log"]]
        self.assertEqual(modes, ["mock", "mock", "mock", "local"])
        self.assertEqual([r["agent"] for r in result["log"]], list(pipeline.ORDER))
        st = result["state"]
        self.assertEqual(st["pipeline"]["progress"], "4/4")

    def test_auto_pipeline_stops_when_ai_absent(self):
        result = service.run_pipeline(self.store, question="멈춤 시험", allow_mock=False)
        self.assertFalse(result["complete"])
        self.assertEqual(result["pipeline"]["current"], "chatgpt")
        self.assertEqual(result["log"][0]["status"], "waiting")

    def test_queued_live_submission_is_used_in_order(self):
        from ai_hub.schema import validate_submission
        from ai_hub import memory
        raw = submission("chatgpt", key="k", status="확정")
        raw["canonical_sha"] = memory.canonical_sha(self.store.repo())
        sub, errors, _ = validate_submission(raw)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])
        result = service.run_pipeline(self.store, question="큐 시험", allow_mock=True)
        # chatgpt 는 실제 제출(mode=live)로 처리된다
        self.assertEqual(result["log"][0]["agent"], "chatgpt")
        self.assertEqual(result["log"][0]["mode"], "live")
        self.assertIn("chatgpt", result["state"]["reward"]["live_agents"])

    def test_pipeline_survives_interruption(self):
        service.submit_pipeline_turn(self.store, "chatgpt",
                                     submission("chatgpt", key="k"), question="이어하기")
        status = service.pipeline_status(self.store)
        self.assertEqual(status["pipeline"]["progress"], "1/4")
        result = service.run_pipeline(self.store, question="이어하기", allow_mock=True)
        self.assertEqual(result["log"][0]["agent"], "claude")
        self.assertEqual(result["pipeline"]["progress"], "4/4")

    def test_completed_pipeline_submissions_are_not_reused(self):
        """지난 회차 제출이 새 파이프라인 차례를 채우지 않는다(같은 제출 중복 계상 방지)."""
        from ai_hub import memory
        for agent in pipeline.ORDER:
            raw = submission(agent, key=f"k-{agent}")
            raw["canonical_sha"] = memory.canonical_sha(self.store.repo())
            service.submit_pipeline_turn(self.store, agent, raw, question="중복 시험")
        done = service.pipeline_status(self.store)["pipeline"]
        self.assertEqual(done["status"], "completed")
        again = service.run_pipeline(self.store, question="다음 회차", allow_mock=True)
        self.assertEqual(again["log"][0]["agent"], "chatgpt")
        self.assertEqual(again["log"][0]["mode"], "mock")  # 지난 live 제출을 재사용하지 않는다


    def test_new_pipeline_inherits_previous_round_submissions(self):
        """새 파이프라인은 앞 회차에 기록된 제출을 다시 쓰지 않는다.

        2026-12-06 17:14 실측 사고 회귀 시험 — `pipeline start` 로 새 파이프라인을 열자
        16:54 회차 Gemini·Pickle 제출이 그대로 2/4·3/4·4/4 를 채워 실제 작업 없이 마감했다.
        """
        from ai_hub import memory, pipeline as PL
        for agent in pipeline.ORDER:
            raw = submission(agent, key=f"old-{agent}")
            raw["canonical_sha"] = memory.canonical_sha(self.store.repo())
            service.submit_pipeline_turn(self.store, agent, raw, question="앞 회차")
        prev = PL.PipelineStore(self.store.root).load()
        self.assertEqual(prev["status"], "completed")

        carried = service.carry_used(prev)
        ids = {s["submission_id"] for s in prev["submissions"]}
        self.assertEqual(set(carried) & ids, ids)  # 앞 회차 제출이 전부 '이미 씀'으로 넘어온다

        started = PL.new_pipeline("새 과제", memory.canonical_sha(self.store.repo()),
                                  recent(0))
        started["used"] = carried
        PL.PipelineStore(self.store.root).save(started)
        result = service.run_pipeline(self.store, question=None, allow_mock=True)
        first = result["log"][0]
        self.assertEqual(first["agent"], "chatgpt")
        self.assertEqual(first["mode"], "mock")  # 앞 회차 live 제출 재사용 금지

    def test_pipeline_start_cli_path_carries_used(self):
        from ai_hub import memory, pipeline as PL
        raw = submission("chatgpt", key="cli-one")
        raw["canonical_sha"] = memory.canonical_sha(self.store.repo())
        service.submit_pipeline_turn(self.store, "chatgpt", raw, question="씨앗")
        prev = PL.PipelineStore(self.store.root).load()
        self.assertEqual(service.carry_used(prev), [prev["submissions"][0]["submission_id"]])


    def test_older_round_submissions_in_inbox_are_not_reused(self):
        """앞 회차보다 더 오래된 큐 항목도 새 파이프라인 차례를 채우지 못한다.

        2026-12-06 17:24 재발 사고: 새 파이프라인이 15:20·15:24 회차 Gemini·Pickle 제출을 받아
        4/4 로 마감했다. 24시간 큐가 여러 회차를 함께 들고 있으므로, 앞 회차 시작 전 항목도
        '이미 씀'으로 넘겨야 한다.
        """
        from ai_hub import memory, pipeline as PL
        from ai_hub.schema import validate_submission

        prev = PL.new_pipeline("앞 회차", memory.canonical_sha(self.store.repo()),
                               recent(-60))
        prev["status"] = "completed"
        PL.PipelineStore(self.store.root).save(prev)

        for seq, agent in enumerate(("gemini", "pickle")):
            raw = submission(agent, key=f"old-{agent}")
            raw["canonical_sha"] = memory.canonical_sha(self.store.repo())
            raw["created_at"] = recent(-70 + seq)  # 앞 회차 시작 전
            sub, errors, _ = validate_submission(raw)
            self.assertEqual(errors, [])
            self.store.add_submissions([sub])

        result = service.run_pipeline(self.store, question="새 회차", allow_mock=True)
        modes = {row["agent"]: row["mode"] for row in result["log"]}
        self.assertEqual(modes.get("gemini"), "mock")  # 옛 제출 재사용 금지(피클은 local 분신이 정상)
        self.assertIn(modes.get("pickle"), ("local", "mock"))
        self.assertEqual(result["pipeline"]["progress"], "4/4")



class TestDailyCapSkip(unittest.TestCase):
    """브리지 Worker 의 Workers AI 하루 상한(429) — chatgpt 차례를 시한(30분)까지 세워 두지 않는다."""

    T0 = "2026-12-07T19:44:00+09:00"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.store = make_store(tmp)
        self.keys = tmp / "keys.env"
        self.keys.write_text("FOURAI_BRIDGE_URL=https://hub.example\nFOURAI_ORACLE_TOKEN=oracle-tok\n",
                             encoding="utf-8")
        self.saved_env = os.environ.pop("FOURAI_TURN_TIMEOUT_MIN", None)
        self.orig_post = adapter_base.post_json
        self.calls = 0
        p = pipeline.new_pipeline("상한 시험", memory.canonical_sha(self.store.repo()), self.T0)
        pipeline.PipelineStore(self.store.root).save(p)

    def tearDown(self):
        adapter_base.post_json = self.orig_post
        os.environ.pop("FOURAI_TURN_TIMEOUT_MIN", None)
        if self.saved_env is not None:
            os.environ["FOURAI_TURN_TIMEOUT_MIN"] = self.saved_env
        self.tmp.cleanup()

    def worker_replies(self, status):
        def fake(*a, **k):
            self.calls += 1
            return status, None, f"http_{status}"
        adapter_base.post_json = fake

    def run_at(self, minutes):
        now = schema.parse_iso(self.T0) + timedelta(minutes=minutes)
        return service.run_pipeline(self.store, allow_mock=False, keys_path=self.keys, now=now)

    def test_daily_cap_skips_chatgpt_at_once(self):
        self.worker_replies(429)
        result = self.run_at(1)
        self.assertEqual(result["log"][0], {"agent": "chatgpt", "status": "skipped", "mode": "timeout",
                                            "reason": "daily_cap;skip_now"})
        self.assertEqual(result["log"][1]["agent"], "claude")  # claude 는 키 · 제출이 없어 기다린다
        self.assertEqual(result["log"][1]["status"], "waiting")
        self.assertEqual((result["pipeline"]["progress"], result["pipeline"]["current"]), ("1/4", "claude"))
        self.assertEqual(self.calls, 1)
        saved = pipeline.PipelineStore(self.store.root).load()
        self.assertEqual(pipeline.skipped_agents(saved), ["chatgpt"])
        self.assertEqual(saved["turns"][0]["skip_reason"], "daily_cap;skip_now")
        self.assertEqual(self.store.state()["pipeline"]["current"], "claude")  # 상태에도 바로 실린다

    def test_other_worker_errors_still_wait_for_the_timeout(self):
        self.worker_replies(502)
        result = self.run_at(1)
        self.assertEqual(result["log"], [{"agent": "chatgpt", "status": "error", "error": "http_502"}])
        self.assertEqual(result["pipeline"]["progress"], "0/4")
        result = self.run_at(31)
        self.assertEqual(result["log"][0]["reason"], "overdue>30m;error")
        self.assertEqual(result["pipeline"]["progress"], "1/4")

    def test_timeout_off_keeps_waiting_even_on_daily_cap(self):
        os.environ["FOURAI_TURN_TIMEOUT_MIN"] = "0"
        self.worker_replies(429)
        result = self.run_at(120)
        self.assertEqual(result["log"], [{"agent": "chatgpt", "status": "error", "error": "daily_cap"}])
        self.assertEqual(result["pipeline"]["progress"], "0/4")


if __name__ == "__main__":
    unittest.main()
