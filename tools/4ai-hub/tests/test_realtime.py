# -*- coding: utf-8 -*-
"""실시간 이어가기 — 차례 시한(멈춘 AI 건너뛰기)과 중계 슬롯.

2026-12-06 17:34 KST 이후 ChatGPT 차례가 4시간 넘게 0/4 로 멈춘 실측의 회귀 시험이다.
"""
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from adapters import base, relay_adapter  # noqa: E402
from four_ai_hub import memory, pipeline, schema, service  # noqa: E402
import helpers  # noqa: E402
from helpers import make_store, recent, submission  # noqa: E402

T0 = recent(-240)  # 실행 시각 4시간 전 — 큐(24시간) 안에서 시한 · 건너뛰기를 잰다


def at(minutes: float):
    return schema.parse_iso(T0) + timedelta(minutes=minutes)


def keyfile(tmp: str, **kv) -> Path:
    p = Path(tmp) / "keys.env"
    p.write_text("\n".join(f"{k}={v}" for k, v in kv.items()) + "\n", encoding="utf-8")
    return p


class EnvGuard:
    """FOURAI_* 환경변수를 시험 동안만 바꾼다."""

    NAMES = ("FOURAI_TURN_TIMEOUT_MIN", "FOURAI_RELAY_STATE")

    def __enter__(self):
        self.saved = {k: os.environ.get(k) for k in self.NAMES}
        for k in self.NAMES:
            os.environ.pop(k, None)
        return self

    def __exit__(self, *exc):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class TestSkipUnit(unittest.TestCase):
    def setUp(self):
        self.p = pipeline.new_pipeline("q", "a" * 64, T0)

    def test_not_overdue_before_timeout(self):
        self.assertFalse(pipeline.overdue(self.p, at(29), 30 * 60))
        self.assertTrue(pipeline.overdue(self.p, at(30), 30 * 60))

    def test_zero_timeout_disables(self):
        self.assertFalse(pipeline.overdue(self.p, at(600), 0))

    def test_skip_moves_to_next_and_counts_progress(self):
        pipeline.skip_turn(self.p, "chatgpt", at(31).isoformat(), "test")
        self.assertEqual(pipeline.expected_agent(self.p), "claude")
        self.assertEqual(pipeline.progress(self.p), "1/4")
        self.assertEqual(pipeline.skipped_agents(self.p), ["chatgpt"])
        self.assertEqual(self.p["submissions"], [])  # 건너뛴 차례는 제출이 아니다

    def test_next_turn_waits_from_skip_time(self):
        pipeline.skip_turn(self.p, "chatgpt", at(31).isoformat(timespec="seconds"), "test")
        self.assertEqual(pipeline.waiting_since(self.p), at(31))
        self.assertFalse(pipeline.overdue(self.p, at(50), 30 * 60))
        self.assertTrue(pipeline.overdue(self.p, at(61), 30 * 60))

    def test_pickle_is_never_skipped(self):
        for agent in ("chatgpt", "claude", "gemini"):
            pipeline.skip_turn(self.p, agent, at(1).isoformat(), "test")
        self.assertEqual(pipeline.expected_agent(self.p), "pickle")
        self.assertFalse(pipeline.overdue(self.p, at(999), 30 * 60))
        with self.assertRaises(ValueError):
            pipeline.skip_turn(self.p, "pickle", at(999).isoformat(), "test")

    def test_skip_out_of_order_rejected(self):
        with self.assertRaises(ValueError):
            pipeline.skip_turn(self.p, "claude", at(31).isoformat(), "test")


class TestPipelineTimeout(unittest.TestCase):
    def setUp(self):
        self.env = EnvGuard().__enter__()
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))
        self.keys = keyfile(self.tmp.name, FOURAI_ROOT=self.tmp.name)
        self.canonical = memory.canonical_sha(self.store.repo())
        stuck = pipeline.new_pipeline("멈춘 회차", self.canonical, T0)
        pipeline.PipelineStore(self.store.root).save(stuck)

    def tearDown(self):
        self.env.__exit__()
        self.tmp.cleanup()

    def run_at(self, minutes):
        return service.run_pipeline(self.store, allow_mock=False, keys_path=self.keys, now=at(minutes))

    def test_stuck_turn_waits_inside_timeout(self):
        result = self.run_at(10)
        self.assertEqual(result["log"], [{"agent": "chatgpt", "status": "waiting", "mode": "absent"}])
        self.assertEqual(result["pipeline"]["progress"], "0/4")

    def test_stuck_turn_skipped_after_timeout_then_next_waits(self):
        result = self.run_at(31)
        self.assertEqual([(r["agent"], r["status"]) for r in result["log"]],
                         [("chatgpt", "skipped"), ("claude", "waiting")])
        self.assertEqual(result["pipeline"]["progress"], "1/4")
        self.assertEqual(result["pipeline"]["current"], "claude")

    def test_pipeline_completes_with_only_real_turns(self):
        self.run_at(31)          # chatgpt 건너뜀
        self.run_at(62)          # claude 건너뜀
        result = self.run_at(93)  # gemini 건너뜀 → pickle(local) 이 마감
        self.assertTrue(result["complete"])
        turns = {t["agent"]: (t["status"], t["mode"]) for t in result["pipeline"]["turns"]}
        self.assertEqual(turns["chatgpt"], ("skipped", "timeout"))
        self.assertEqual(turns["gemini"], ("skipped", "timeout"))
        self.assertEqual(turns["pickle"][1], "local")
        live = result["state"]["reward"].get("live_agents") or []
        self.assertNotIn("chatgpt", live)  # 건너뛴 AI 를 참여로 세지 않는다

    def test_skipped_turn_not_counted_from_old_queue(self):
        """2026-12-07 00:44·02:04 실측 회귀 — 큐에 남은 옛 제출이 마감 회차에 다시 합쳐지지 않는다.

        chatgpt·claude 차례는 시한으로 skipped 인데, 앞 회차들이 이미 쓴 그 둘의 옛 제출이
        24시간 큐에 남아 있어 마감 회차가 quorum 4/4 · inbox_used 20 으로 기록됐다.
        """
        old_ids = []
        for agent in ("chatgpt", "claude"):
            raw = submission(agent, key=f"k.old-{agent}", text="옛 회차 관측: 1호기 tests_ok=false")
            raw["canonical_sha"] = self.canonical
            raw["created_at"] = at(-60).isoformat(timespec="seconds")
            sub, errors, _ = schema.validate_submission(raw)
            self.assertEqual(errors, [])
            self.store.add_submissions([sub])
            old_ids.append(sub["submission_id"])
        p = pipeline.PipelineStore(self.store.root).load()
        p["used"] = old_ids  # 앞 회차가 이미 쓴 제출 — 차례를 채우지 않는다
        pipeline.PipelineStore(self.store.root).save(p)

        self.run_at(31)
        self.run_at(62)
        result = self.run_at(93)
        self.assertTrue(result["complete"])
        turns = {t["agent"]: t["status"] for t in result["pipeline"]["turns"]}
        self.assertEqual((turns["chatgpt"], turns["claude"]), ("skipped", "skipped"))
        st = result["state"]
        live = set(st["reward"].get("live_agents") or [])
        self.assertFalse(live & {"chatgpt", "claude"})
        self.assertEqual(st["inbox_used"], 0)
        self.assertEqual(st["quorum"], "1/4")  # 피클(local) 한 차례만 실제 제출
        self.assertNotIn("k.old-chatgpt", {c["key"] for c in st["confirmed"] + st["unverified"]})

    def test_standalone_round_still_reads_queue(self):
        raw = submission("claude", key="k.queue")
        raw["canonical_sha"] = self.canonical
        sub, errors, _ = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])
        st = service.run_round(self.store, question="단독 회차", allow_mock=False,
                               keys_path=self.keys)["state"]
        self.assertEqual(st["inbox_used"], 1)
        self.assertIn("claude", st["agents"])

    def test_queued_submission_used_right_after_skip(self):
        raw = submission("claude", key="k.claude")
        raw["canonical_sha"] = self.canonical
        sub, errors, _ = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])
        result = self.run_at(31)
        rows = [(r["agent"], r["status"], r.get("mode")) for r in result["log"]]
        self.assertEqual(rows[:2], [("chatgpt", "skipped", "timeout"), ("claude", "done", "live")])

    def test_timeout_zero_keeps_old_behaviour(self):
        os.environ["FOURAI_TURN_TIMEOUT_MIN"] = "0"
        result = self.run_at(600)
        self.assertEqual(result["log"][0]["status"], "waiting")

    def test_ready_ai_submission_skips_overdue_turn(self):
        raw = submission("claude", key="k.ready")
        out = service.submit_pipeline_turn(self.store, "claude", raw, keys_path=self.keys, now=at(31))
        self.assertTrue(out["ok"])
        self.assertEqual(out["next"], "gemini")
        p = pipeline.PipelineStore(self.store.root).load()
        self.assertEqual(p["turns"][0]["status"], "skipped")

    def test_ready_ai_still_rejected_inside_timeout(self):
        raw = submission("claude", key="k.early")
        with self.assertRaises(ValueError):
            service.submit_pipeline_turn(self.store, "claude", raw, keys_path=self.keys, now=at(5))

    def test_late_answer_for_skipped_turn_does_not_fill_next_round(self):
        prev = pipeline.PipelineStore(self.store.root).load()
        for agent in ("chatgpt", "claude", "gemini"):
            pipeline.skip_turn(prev, agent, at(40).isoformat(timespec="seconds"), "test")
        prev["turns"][3].update(status="submitted", mode="local", completed_at=at(45).isoformat(timespec="seconds"))
        prev["status"] = "completed"
        prev["completed_at"] = at(45).isoformat(timespec="seconds")
        pipeline.PipelineStore(self.store.root).save(prev)
        late = submission("chatgpt", key="k.late")
        late["canonical_sha"] = self.canonical
        late["created_at"] = at(42).isoformat(timespec="seconds")  # 건너뛴 뒤, 회차 마감 전
        sub, errors, _ = schema.validate_submission(late)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])
        used = service.seed_used(self.store, prev, at(50).isoformat(timespec="seconds"))
        self.assertIn(sub["submission_id"], used)


class TestRelayAdapter(unittest.TestCase):
    def setUp(self):
        self.env = EnvGuard().__enter__()
        self.tmp = tempfile.TemporaryDirectory()
        self.now = [1_000_000.0]
        self.saved = base.post_json
        self.calls = []

    def tearDown(self):
        base.post_json = self.saved
        self.env.__exit__()
        self.tmp.cleanup()

    def relay(self, name="chatgpt", **kv):
        kv.setdefault("FOURAI_RELAY_URL", "https://relay.example/hook")
        keys = keyfile(self.tmp.name, FOURAI_ROOT=self.tmp.name, **kv)
        return relay_adapter.RelayAdapter(name, keys, clock=lambda: self.now[0])

    def reply(self, status=200, data=None, err=""):
        def fake(url, body, headers, timeout=None):
            self.calls.append({"url": url, "body": body, "headers": headers})
            return status, data, err
        base.post_json = fake

    def test_off_without_url(self):
        r = self.relay(FOURAI_RELAY_URL="")
        self.assertFalse(r.available())
        self.assertIsNone(r.propose("q", "a" * 64, []))

    def test_only_listed_agents(self):
        self.assertTrue(self.relay("chatgpt").available())
        self.assertTrue(self.relay("claude").available())
        self.assertFalse(self.relay("gemini").available())
        self.assertTrue(self.relay("gemini", FOURAI_RELAY_AGENTS="gemini").available())

    def test_live_claims_and_prompt_contract(self):
        self.reply(data={"claims": [{"key": "k", "text": "주장", "status": "가설"}], "next_actions": ["x"]})
        out = self.relay().propose("질문", "a" * 64, [{"src": "HOT.md:1", "text": "발췌"}],
                                   handoff={"_text": "앞 단계 확정"})
        self.assertEqual(out["mode"], "live")
        self.assertEqual(out["claims"][0]["key"], "k")
        body = self.calls[0]["body"]
        self.assertEqual(body["agent"], "chatgpt")
        self.assertIn("canonical_sha", body["instruction"])
        self.assertIn("앞 단계 확정", body["instruction"])

    def test_shared_secret_sent_as_header_only(self):
        self.reply(data={"claims": [{"key": "k", "text": "t"}]})
        self.relay(FOURAI_RELAY_SECRET="s3cret").propose("q", "a" * 64, [])
        call = self.calls[0]
        self.assertEqual(call["headers"].get(relay_adapter.RELAY_HEADER), "s3cret")
        self.assertNotIn("s3cret", str(call["body"]))

    def test_no_secret_no_header(self):
        self.reply(data={"claims": [{"key": "k", "text": "t"}]})
        self.relay().propose("q", "a" * 64, [])
        self.assertNotIn(relay_adapter.RELAY_HEADER, self.calls[0]["headers"])

    def test_text_shape_is_parsed(self):
        self.reply(data={"text": '```json\n{"claims":[{"key":"k","text":"t"}]}\n```'})
        out = self.relay("claude").propose("q", "a" * 64, [])
        self.assertEqual(out["agent"], "claude")
        self.assertEqual(len(out["claims"]), 1)

    def test_success_then_rate_limited(self):
        self.reply(data={"claims": [{"key": "k", "text": "t"}]})
        r = self.relay(FOURAI_RELAY_MIN_INTERVAL_MIN="60")
        self.assertIsNotNone(r.propose("q", "a" * 64, []))
        self.assertFalse(r.available())
        self.now[0] += 59 * 60
        self.assertFalse(r.available())
        self.now[0] += 2 * 60
        self.assertTrue(r.available())

    def test_failure_retries_sooner_and_hides_url(self):
        self.reply(status=502, data=None, err="http_502")
        r = self.relay(FOURAI_RELAY_RETRY_MIN="10")
        out = r.propose("q", "a" * 64, [])
        self.assertEqual(out["error"], "relay_http_502")
        self.assertNotIn("relay.example", str(out))
        self.now[0] += 9 * 60
        self.assertFalse(r.available())
        self.now[0] += 2 * 60
        self.assertTrue(r.available())

    def test_empty_claims_is_error(self):
        self.reply(data={"claims": []})
        self.assertEqual(self.relay().propose("q", "a" * 64, [])["error"], "relay_no_claims")

    def test_preferred_uses_native_first(self):
        class Native:
            name = "chatgpt"

            def available(self):
                return True

            def propose(self, *a, **k):
                return {"agent": "chatgpt", "mode": "live", "claims": [{"text": "native"}]}

        self.reply(data={"claims": [{"key": "k", "text": "relay"}]})
        pref = relay_adapter.Preferred(Native(), self.relay())
        self.assertEqual(pref.propose("q", "a" * 64, [])["claims"][0]["text"], "native")
        self.assertEqual(self.calls, [])

    def test_pipeline_turn_filled_by_relay(self):
        self.reply(data={"claims": [{"key": "relay.k", "text": "중계 주장", "status": "가설",
                                     "confidence": 0.4}], "next_actions": []})
        store = make_store(Path(self.tmp.name) / "s")
        keys = keyfile(self.tmp.name, FOURAI_ROOT=self.tmp.name,
                       FOURAI_RELAY_URL="https://relay.example/hook", FOURAI_RELAY_AGENTS="chatgpt")
        result = service.run_pipeline(store, question="중계 시험", allow_mock=False, keys_path=keys)
        self.assertEqual((result["log"][0]["agent"], result["log"][0]["status"], result["log"][0]["mode"]),
                         ("chatgpt", "done", "live"))
        self.assertEqual(result["log"][1]["agent"], "claude")



class Killed(BaseException):
    """크론 timeout 의 SIGTERM 처럼 except Exception 으로 잡히지 않는 중단."""


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.env = EnvGuard().__enter__()
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = base.post_json

    def tearDown(self):
        base.post_json = self.saved
        self.env.__exit__()
        self.tmp.cleanup()

    def test_turn_saved_before_a_later_call_is_cut(self):
        calls = []

        def fake(url, body, headers, timeout=None):
            calls.append(body["agent"])
            if body["agent"] == "claude":
                raise Killed()
            return 200, {"claims": [{"key": "relay.k", "text": "중계 주장", "status": "가설",
                                     "confidence": 0.4}]}, ""
        base.post_json = fake
        store = make_store(Path(self.tmp.name) / "s")
        keys = keyfile(self.tmp.name, FOURAI_ROOT=self.tmp.name,
                       FOURAI_RELAY_URL="https://relay.example/hook")
        with self.assertRaises(Killed):
            service.run_pipeline(store, question="끊김 시험", allow_mock=False, keys_path=keys)
        self.assertEqual(calls, ["chatgpt", "claude"])
        saved = pipeline.PipelineStore(store.root).load()
        self.assertEqual(pipeline.expected_agent(saved), "claude")
        self.assertEqual(pipeline.turn_for(saved, "chatgpt")["mode"], "live")

    def test_relay_off_switch(self):
        keys = keyfile(self.tmp.name, FOURAI_ROOT=self.tmp.name,
                       FOURAI_RELAY_URL="https://relay.example/hook")
        relay = relay_adapter.RelayAdapter("chatgpt", keys)
        self.assertTrue(relay.configured())
        os.environ["FOURAI_RELAY_OFF"] = "1"
        try:
            self.assertFalse(relay.configured())
            self.assertIsNone(relay.propose("q", "a" * 64, []))
        finally:
            os.environ.pop("FOURAI_RELAY_OFF", None)

    def test_published_state_carries_hub_build(self):
        store = make_store(Path(self.tmp.name) / "s")
        keys = keyfile(self.tmp.name, FOURAI_ROOT=self.tmp.name)
        service.run_pipeline(store, question="상태 시험", allow_mock=False, keys_path=keys)
        hub = store.state()["hub"]
        self.assertEqual(len(hub["build"]), 12)
        self.assertIn("in_sync", hub)

class TestHermetic(unittest.TestCase):
    """오라클처럼 키가 채워진 곳에서 시험을 돌려도 실제 키 파일·중계 기록을 건드리지 않는다."""

    def test_default_keys_file_is_the_sandbox(self):
        self.assertEqual(base.key_path(), helpers.SANDBOX / "keys.env")
        self.assertEqual(base.load_keys(), {})
        relay = relay_adapter.RelayAdapter("chatgpt")
        self.assertFalse(relay.configured())
        self.assertTrue(str(relay.state_path).startswith(str(helpers.SANDBOX)))

    def test_key_path_follows_env_at_call_time(self):
        with tempfile.TemporaryDirectory() as d:
            keys = Path(d) / "k.env"
            keys.write_text("FOURAI_RELAY_URL=https://relay.example/h\n", encoding="utf-8")
            saved = os.environ["FOURAI_KEYS"]
            os.environ["FOURAI_KEYS"] = str(keys)
            try:
                self.assertEqual(base.load_keys()["FOURAI_RELAY_URL"], "https://relay.example/h")
            finally:
                os.environ["FOURAI_KEYS"] = saved

if __name__ == "__main__":
    unittest.main()
