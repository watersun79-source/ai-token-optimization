# -*- coding: utf-8 -*-
"""자가 치유(four_ai_hub/heal.py) — 되풀이 장애를 태깅하고, 사람이 보기 전에 1차 복구, 이력은 hub.heal(/4ai/brief auto_healed).

무늬: kv_quota · worker_dead|hung|stale · mirror_lag · steal_throttle · bridge_timeout.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from adapters import base as adapter_base  # noqa: E402
from four_ai_hub import bridge as B  # noqa: E402
from four_ai_hub import doctor as D  # noqa: E402
from four_ai_hub import handoff as HO  # noqa: E402
from four_ai_hub import heal as H  # noqa: E402
from four_ai_hub import memory, pipeline, schema, service  # noqa: E402
from four_ai_hub import selfupdate as SU  # noqa: E402
from helpers import make_store  # noqa: E402
from test_ledger import store_with_ledger  # noqa: E402

T = 1_800_000_000.0


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "hub"
        self.root.mkdir()

    def inbox(self):
        return HO.listing(self.root)["items"]


class TestRecord(Base):
    def test_same_pattern_within_an_hour_merges_into_one_row(self):
        H.record(self.root, "worker_dead", "restart_worker", True, now=T)
        H.record(self.root, "worker_dead", "restart_worker", True, now=T + 600)
        rows = H._rows(self.root)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["n"], 2)
        H.record(self.root, "worker_dead", "restart_worker", True, now=T + H.MERGE_S + 700)
        self.assertEqual(len(H._rows(self.root)), 2)

    def test_recurring_after_two_in_seven_days(self):
        H.record(self.root, "kv_quota", "publish_lean", True, now=T)
        self.assertFalse(H.recurring(self.root, "kv_quota", now=T))
        H.record(self.root, "kv_quota", "publish_lean", True, now=T + 86400)
        self.assertTrue(H.recurring(self.root, "kv_quota", now=T + 86400))
        self.assertFalse(H.recurring(self.root, "kv_quota", now=T + 86400 + H.RECUR_WINDOW_S))
        self.assertEqual(H.public(self.root, now=T + 86400)["recurring"], ["kv_quota"])

    def test_each_new_event_goes_to_the_pickle_inbox_once(self):
        H.record(self.root, "worker_hung", "restart_worker", True, detail="stopped", node="h1", now=T)
        H.record(self.root, "worker_hung", "restart_worker", True, node="h1", now=T + 60)  # 합쳐짐 — 큐에 또 안 쌓는다
        items = self.inbox()
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["kind"], items[0]["level"]), ("heal", "info"))
        self.assertIn("worker_hung → restart_worker ok", items[0]["text"])
        H.record(self.root, "worker_hung", "restart_worker", False, node="h1", now=T + 120)
        self.assertEqual(self.inbox()[-1]["level"], "warn")  # 복구 실패는 경고

    def test_public_is_none_without_events_and_stable_between_calls(self):
        self.assertIsNone(H.public(self.root, now=T))
        H.record(self.root, "mirror_lag", "force_publish", True, now=T)
        a, b = H.public(self.root, now=T + 10), H.public(self.root, now=T + 20)
        self.assertEqual(a, b)  # 공개 상태 지문(KV 쓰기)이 시간만으로 바뀌지 않게
        self.assertEqual(a["count_24h"], {"mirror_lag": 1})
        self.assertEqual(a["last"][0]["action"], "force_publish")
        self.assertEqual(H.public(self.root, now=T + 86400 + 1)["count_24h"], {})

    def test_log_is_capped(self):
        rows = [{"at": H._iso(T + i), "code": "x", "action": f"a{i}", "ok": True, "n": 1} for i in range(H.LOG_CAP + 5)]
        H._write_rows(self.root, rows)
        self.assertEqual(len(H._rows(self.root)), H.LOG_CAP)


class TestKvQuota(Base):
    def test_kv_quota_turns_on_lean_publishing_for_a_day(self):
        r = H.on_kv_quota(self.root, node="h1", now=T)
        self.assertEqual((r["code"], r["action"], r["ok"]), ("kv_quota", "publish_lean", True))
        self.assertIsNone(H.on_kv_quota(self.root, node="h1", now=T + 1800))  # 켜져 있으면 다시 적지 않는다
        self.assertFalse(H.publish_allowed(self.root, 300, now=T + 60))
        self.assertTrue(H.publish_allowed(self.root, H.LEAN_MIN_PUBLISH_S, now=T + 60))
        self.assertTrue(H.publish_allowed(self.root, None, now=T + 60))
        self.assertTrue(H.publish_allowed(self.root, 300, now=T + H.LEAN_S + 1))  # 하루 뒤 풀린다

    def test_disabled_heal_tags_but_does_not_act(self):
        with mock.patch.dict(os.environ, {"FOURAI_HEAL": "0"}):
            r = H.on_kv_quota(self.root, now=T)
        self.assertFalse(r["ok"])
        self.assertIsNone(H.flag(self.root, "publish_lean", now=T + 1))
        self.assertEqual(H.count(self.root, "kv_quota", now=T), 1)

    def test_bridge_publish_skips_changed_state_while_lean(self):
        store = make_store(self.tmp / "s")
        br = B.Bridge(store)
        br.url, br.token = "https://hub.example", "tok"
        sent = []

        def fake(method, url, token, body=None, **kw):
            sent.append(url)
            return 200, {"ok": True}, ""
        with mock.patch.object(B, "_request", fake):
            self.assertTrue(br.publish({"round_id": "r1"})["ok"])
            H.on_kv_quota(store.root)
            out = br.publish({"round_id": "r2"})
            self.assertEqual(out.get("skipped"), "lean")
            self.assertEqual(len(sent), 1)
            self.assertIsNone(br.publish({"round_id": "r2"}, force=True).get("skipped"))  # 강제 게시는 언제나
            self.assertEqual(len(sent), 2)


class TestWorkerAndMirror(Base):
    def test_watch_restarts_become_heal_events(self):
        self.assertIsNone(H.from_watch(self.root, {"action": "none", "verdict": "ok"}))
        self.assertIsNone(H.from_watch(self.root, {"action": "cooldown", "verdict": "dead"}))
        r = H.from_watch(self.root, {"action": "restarted", "verdict": "hung", "stopped": "stopped"}, node="h1", now=T)
        self.assertEqual((r["code"], r["action"], r["ok"]), ("worker_hung", "restart_worker", True))
        r = H.from_watch(self.root, {"action": "start_failed", "verdict": "stale"}, now=T + 10)
        self.assertEqual((r["code"], r["ok"]), ("worker_stale", False))

    def test_state_stale_on_h1_force_publishes(self):
        calls = []
        out = H.from_findings(self.root, [{"code": "state_stale"}], "h1",
                              publish=lambda: calls.append(1) or {"ok": True}, now=T)
        self.assertEqual(calls, [1])
        self.assertEqual((out[0]["code"], out[0]["action"], out[0]["ok"]), ("mirror_lag", "force_publish", True))

    def test_state_stale_on_h2_does_not_publish(self):
        out = H.from_findings(self.root, [{"code": "state_stale"}], "h2",
                              publish=lambda: self.fail("2호기는 1호기 상태를 게시하지 않는다"), now=T)
        self.assertEqual(out, [])

    def test_failed_force_publish_is_recorded_as_failed(self):
        def boom():
            raise TimeoutError()
        r = H.on_state_stale(self.root, boom, node="h1", now=T)
        self.assertFalse(r["ok"])
        self.assertEqual(r["detail"], "TimeoutError")


class TestSteal(Base):
    def test_cpu_ticks_reads_steal_and_total(self):
        stat = self.tmp / "stat"
        stat.write_text("cpu  100 0 50 800 10 0 0 40 7 0\ncpu0 1 2 3\n", encoding="utf-8")
        self.assertEqual(H.cpu_ticks(str(stat)), (40, 1000))
        self.assertIsNone(H.cpu_ticks(str(self.tmp / "missing")))

    def test_heavy_steal_turns_on_slow_mode_and_defers_selfupdate(self):
        self.assertIsNone(H.on_steal(self.root, (0, 0), (100, 1000), now=T))  # 10% — 정상
        self.assertIsNone(H.on_steal(self.root, (0, 0), (10, 100), now=T))  # 표본이 너무 짧다
        r = H.on_steal(self.root, (0, 0), (700, 1000), node="h2", now=T)
        self.assertEqual((r["code"], r["action"]), ("steal_throttle", "slow_mode"))
        self.assertIn("70%", r["detail"])
        self.assertTrue(H.defer_selfupdate(self.root, now=T + 60))
        self.assertFalse(H.defer_selfupdate(self.root, now=T + H.SLOW_S + 1))  # 30분 뒤 풀린다

    def test_slow_mode_never_defers_selfupdate_for_more_than_two_hours(self):
        t = T
        while t < T + H.SLOW_MAX_DEFER_S + 1200:
            H.on_steal(self.root, (0, 0), (900, 1000), now=t)  # 스로틀이 계속된다
            t += 600
        self.assertIsNotNone(H.flag(self.root, "slow_mode", now=t - 600))
        self.assertFalse(H.defer_selfupdate(self.root, now=t - 600))

    def test_round_defers_selfupdate_while_slow(self):
        spec = importlib.util.spec_from_file_location("fourai_cli_heal", HUB / "4ai.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        store = make_store(self.tmp / "s")
        with mock.patch.object(cli, "_auto_selfupdate", lambda: {"action": "disabled"}):
            self.assertEqual(cli._selfupdate(store)["action"], "disabled")
            H.on_steal(store.root, (0, 0), (900, 1000))
            self.assertEqual(cli._selfupdate(store)["action"], "deferred_slow")


class TestBridgeTimeout(Base):
    def test_transient_errors(self):
        for e in ("TimeoutError", "bridge_error:TimeoutError", "URLError", "http_504", "bridge_error:http_502:ai_error",
                  "RemoteDisconnected", "http_524"):
            self.assertTrue(H.is_transient(e), e)
        for e in ("http_401", "daily_cap", "quota_paced", "http_429", "", None):
            self.assertFalse(H.is_transient(e), e)

    def test_backoff_doubles_and_is_capped(self):
        mins = []
        t = T
        for _ in range(6):
            r = H.on_bridge_timeout(self.root, "bridge_error:TimeoutError", now=t)
            mins.append(r["action"])
            t += H.MERGE_S + 1  # 따로 적히게
        self.assertEqual(mins[:4], ["bridge_backoff:10m", "bridge_backoff:20m", "bridge_backoff:40m", "bridge_backoff:80m"])
        self.assertEqual(mins[-1], "bridge_backoff:120m")
        self.assertTrue(H.backing_off(self.root, now=t - H.MERGE_S))


class TestPipelineBackoff(unittest.TestCase):
    """chatgpt 중계 시간 초과 → 쉬는 동안 다음 회차가 중계를 부르지 않고 차례를 바로 넘긴다(몫 · 회차 시간 0)."""
    T0 = "2026-12-07T21:00:00+09:00"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = store_with_ledger(self.tmp)
        self.keys = self.tmp / "keys.env"
        self.keys.write_text("FOURAI_BRIDGE_URL=https://hub.example\nFOURAI_ORACLE_TOKEN=oracle-tok\n", encoding="utf-8")
        self.calls = 0
        orig = adapter_base.post_json
        self.addCleanup(setattr, adapter_base, "post_json", orig)

        def fake(*a, **k):
            self.calls += 1
            return 504, None, "http_504"
        adapter_base.post_json = fake

    def at(self, minutes):
        return schema.parse_iso(self.T0) + timedelta(minutes=minutes)

    def fresh(self):
        p = pipeline.new_pipeline("치유 시험", memory.canonical_sha(self.store.repo()), self.T0)
        pipeline.PipelineStore(self.store.root).save(p)

    def run_at(self, minutes):
        return service.run_pipeline(self.store, allow_mock=False, keys_path=self.keys, now=self.at(minutes))

    def test_timeout_backs_off_then_skips_without_calling(self):
        self.fresh()
        first = self.run_at(1)["log"][0]
        self.assertEqual((first["agent"], first["status"]), ("chatgpt", "skipped"))
        self.assertTrue(first["reason"].startswith("bridge_error:http_504"))
        called = self.calls
        self.assertGreater(called, 0)
        self.assertTrue(H.backing_off(self.store.root, now=self.at(2).timestamp()))
        self.fresh()
        again = self.run_at(5)["log"][0]
        self.assertEqual(again, {"agent": "chatgpt", "status": "skipped", "mode": "timeout", "reason": "backoff;skip_now"})
        self.assertEqual(self.calls, called)  # 쉬는 동안 중계를 부르지 않았다
        self.assertEqual(H.public(self.store.root, now=self.at(5).timestamp())["count_24h"], {"bridge_timeout": 1})

    def test_exception_from_the_adapter_is_a_backoff_too(self):
        self.fresh()
        with mock.patch.object(service, "_adapter_proposal", side_effect=TimeoutError()):
            first = self.run_at(1)["log"][0]
        self.assertEqual((first["agent"], first["reason"]), ("chatgpt", "backoff;skip_now"))
        self.assertTrue(H.backing_off(self.store.root, now=self.at(2).timestamp()))


class TestDoctorIntegration(Base):
    def run_doctor(self, store, findings_state, node="h1", publish=None, t=None):
        t = t or time.time()
        with mock.patch.object(D, "local_copy", lambda *a, **k: {"node": node}), \
                mock.patch.object(D, "slack_url", lambda *a: ""):
            return D.run(store, node=node, state=findings_state, status={"nodes": {}}, now=t,
                         force=True, kv={"ts": t - 60, "quota": True, "op": "put", "key": "4ai:state"},
                         publish=publish)

    def test_doctor_heals_kv_quota_and_queues_handoff(self):
        store = make_store(self.tmp / "s")
        out = self.run_doctor(store, None)
        self.assertIn("kv_quota:publish_lean", out["healed"])
        self.assertIsNotNone(H.flag(store.root, "publish_lean"))
        kinds = {(it["kind"], it["level"]) for it in HO.listing(store.root)["items"]}
        self.assertIn(("doctor", "critical"), kinds)  # kv_quota 가 새로 생겼다
        self.assertIn(("heal", "info"), kinds)

    def test_cleared_codes_are_queued(self):
        store = make_store(self.tmp / "s")
        (Path(store.root) / D.MARK).write_text(json.dumps({"codes": ["warn:disk_high:h2"]}), encoding="utf-8")
        with mock.patch.object(D, "local_copy", lambda *a, **k: {"node": "h1"}), \
                mock.patch.object(D, "slack_url", lambda *a: ""):
            D.run(store, node="h1", state={"pipeline_at": helpers.NOW.isoformat()},
                  status={"nodes": {"h1": {"age_s": 1}, "h2": {"age_s": 1}}}, force=True)
        texts = [it["text"] for it in HO.listing(store.root)["items"]]
        self.assertTrue(any("cleared disk_high·h2" in x for x in texts), texts)

    def test_recurring_heal_escalates_to_a_human(self):
        st = {"hub": {"heal": {"count_24h": {"worker_dead": 3, "kv_quota": 1}}}}
        found = [f for f in D.diagnose(state=st, status=None, now=time.time()) if f["code"] == "heal_recurring"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["detail"], "worker_dead=3")
        self.assertIn("heal_recurring", D.FIX)

    def test_settled_heal_stops_warning_and_steal_is_info(self):
        now = time.time()

        def iso(ago):
            return H._iso(now - ago)

        def found(heal):
            return [(f["level"], f["detail"]) for f in D.diagnose(state={"hub": {"heal": heal}}, status=None, now=now)
                    if f["code"] == "heal_recurring"]
        # 고친 뒤 4시간째 조용하다 — 24시간 수는 크지만 더는 경고가 아니다
        self.assertEqual(found({"count_24h": {"worker_hung": 23}, "last_at": {"worker_hung": iso(4 * 3600)}}), [])
        self.assertEqual(found({"count_24h": {"worker_hung": 23}, "last_at": {"worker_hung": iso(600)}}),
                         [("warn", "worker_hung=23")])
        # 하이퍼바이저 steal 만 되풀이 — 사람이 고칠 것이 없으니 info
        self.assertEqual(found({"count_24h": {"steal_throttle": 3}, "last_at": {"steal_throttle": iso(600)}}),
                         [("info", "steal_throttle=3")])
        self.assertEqual(found({"count_24h": {"steal_throttle": 3, "worker_dead": 3},
                                "last_at": {"steal_throttle": iso(60), "worker_dead": iso(60)}}),
                         [("warn", "steal_throttle=3,worker_dead=3")])

    def test_public_carries_last_at_per_code(self):
        H.record(self.root, "worker_hung", "restart_worker", True, now=T)
        H.record(self.root, "worker_hung", "restart_worker", True, now=T + 7200)
        pub = H.public(self.root, now=T + 7300)
        self.assertEqual(pub["count_24h"], {"worker_hung": 2})
        self.assertEqual(pub["last_at"], {"worker_hung": H._iso(T + 7200)})


class TestHubInfoAndDeploy(Base):
    def test_hub_info_carries_heal_and_inbox(self):
        store = make_store(self.tmp / "s")
        H.record(store.root, "worker_dead", "restart_worker", True, node="h1")
        info = service.hub_info(store)
        self.assertEqual(info["heal"]["count_24h"], {"worker_dead": 1})
        self.assertEqual(info["pickle_inbox"]["pending"], 1)

    def test_in_deploy_list(self):
        for f in ("four_ai_hub/heal.py", "four_ai_hub/handoff.py", "tests/test_heal.py", "tests/test_handoff.py"):
            self.assertIn(f, SU.DEPLOY_FILES)

    def test_tests_never_touch_the_real_inbox_or_proc_stat(self):
        self.assertEqual(os.environ.get("FOURAI_PICKLE_INBOX"), HO.ROOT)
        self.assertIsNone(H.cpu_ticks())

    def test_heal_cli_prints_public(self):
        spec = importlib.util.spec_from_file_location("fourai_cli_heal2", HUB / "4ai.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        H.record(self.root, "kv_quota", "publish_lean", True)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli.main(["--root", str(self.root), "heal"]), 0)
        self.assertEqual(json.loads(buf.getvalue())["count_24h"], {"kv_quota": 1})


if __name__ == "__main__":
    unittest.main()
