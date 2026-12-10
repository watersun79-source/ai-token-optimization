# -*- coding: utf-8 -*-
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from four_ai_hub import bridge as B  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_store, submission  # noqa: E402


class TestBridge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))
        self.keys = Path(self.tmp.name) / "keys.env"
        self.saved = B._request

    def tearDown(self):
        B._request = self.saved
        self.tmp.cleanup()

    def test_not_configured(self):
        br = B.Bridge(self.store, keys_path=self.keys)
        self.assertFalse(br.configured())
        self.assertEqual(br.pull()["error"], "not_configured")
        self.assertEqual(br.publish()["error"], "not_configured")

    def test_pull_accepts_and_rejects(self):
        self.keys.write_text("FOURAI_BRIDGE_URL=https://hub.example\nFOURAI_ORACLE_TOKEN=t\n",
                             encoding="utf-8")
        good = submission("gemini")
        bad = {"agent": "gemini", "claims": []}
        B._request = lambda *a, **k: (200, {"items": [{"body": good}, {"body": bad}]}, "")
        br = B.Bridge(self.store, keys_path=self.keys)
        out = br.pull()
        self.assertTrue(out["ok"])
        self.assertEqual(out["added"], 1)
        self.assertEqual(len(out["rejected"]), 1)
        self.assertEqual(len(self.store.inbox()), 1)

    def test_publish_marks_state_file(self):
        self.keys.write_text("FOURAI_BRIDGE_URL=https://hub.example\nFOURAI_ORACLE_TOKEN=t\n",
                             encoding="utf-8")
        calls = {}

        def fake(method, url, token, body=None, timeout=20):
            calls["url"] = url
            calls["body"] = body
            calls["token"] = token
            return 200, {"ok": True}, ""

        B._request = fake
        br = B.Bridge(self.store, keys_path=self.keys)
        self.store.write_state({"round_id": "r9", "rl_4ai_reward": 8.0})
        out = br.publish()
        self.assertTrue(out["ok"])
        self.assertEqual(calls["url"], "https://hub.example/4ai/state")
        self.assertEqual(calls["body"]["state"]["round_id"], "r9")
        self.assertIn("last_push", br.state_path.read_text(encoding="utf-8"))
        self.assertNotIn("token", br.state_path.read_text(encoding="utf-8"))

    def _configure(self):
        self.keys.write_text("FOURAI_BRIDGE_URL=https://hub.example\nFOURAI_ORACLE_TOKEN=t\n",
                             encoding="utf-8")
        calls = []

        def fake(method, url, token, body=None, timeout=20):
            calls.append((method, url.replace("https://hub.example", "")))
            if url.endswith("/4ai/health"):
                return 200, {"ok": True, "queued": self.queued}, ""
            if "/4ai/inbox" in url:
                return 200, {"ok": True, "items": [{"body": submission("gemini")}]}, ""
            return self.post_status, ({"ok": True} if self.post_status == 200 else None), \
                ("" if self.post_status == 200 else f"http_{self.post_status}")

        self.queued, self.post_status = 0, 200
        B._request = fake
        return B.Bridge(self.store, keys_path=self.keys), calls

    def test_pull_skips_ack_when_queue_empty(self):
        """빈 큐에 ack 를 부르지 않는다 — Worker 는 빈 ack 에도 KV 를 1건 쓴다(2026-12-07 쓰기 한도 사고)."""
        br, calls = self._configure()
        out = br.pull()
        self.assertTrue(out["ok"])
        self.assertEqual(out["skipped"], "empty")
        self.assertEqual(calls, [("GET", "/4ai/health")])
        self.queued = 2
        out = br.pull()
        self.assertEqual(out["added"], 1)
        self.assertEqual(calls[-1], ("GET", "/4ai/inbox?ack=1&limit=50"))

    def test_pull_falls_back_to_ack_when_queue_unknown(self):
        br, calls = self._configure()
        self.queued = None  # 옛 Worker · 읽기 실패 — 예전처럼 꺼낸다
        out = br.pull()
        self.assertEqual(out["added"], 1)
        self.assertIn(("GET", "/4ai/inbox?ack=1&limit=50"), calls)

    def test_publish_only_when_state_changes(self):
        br, calls = self._configure()
        st = {"round_id": "r1", "pipeline": {"progress": "0/4"}, "pipeline_at": "2026-12-07T06:00:00+09:00"}
        self.assertTrue(br.publish(dict(st))["ok"])
        st["pipeline_at"] = "2026-12-07T06:10:00+09:00"  # 시각만 바뀜 → 올리지 않는다
        out = br.publish(dict(st))
        self.assertEqual(out["skipped"], "unchanged")
        st["pipeline"] = {"progress": "1/4"}  # 내용이 바뀜 → 올린다
        self.assertNotIn("skipped", br.publish(dict(st)))
        posts = [c for c in calls if c[0] == "POST"]
        self.assertEqual(len(posts), 2)
        self.assertTrue(br.publish(dict(st), force=True)["ok"])  # 손으로 부르면 그대로 올린다
        self.assertEqual(len([c for c in calls if c[0] == "POST"]), 3)

    def test_publish_heartbeat_after_quiet_period(self):
        br, calls = self._configure()
        st = {"round_id": "r1", "pipeline_at": "a"}
        br.publish(dict(st))
        mark = br._read_mark()
        mark["last_push_ok_at"] = "2026-01-01T00:00:00+00:00"  # 오래전
        br.state_path.write_text(B.json.dumps(mark), encoding="utf-8")
        self.assertNotIn("skipped", br.publish(dict(st, pipeline_at="b")))
        self.assertEqual(len([c for c in calls if c[0] == "POST"]), 2)

    def test_guide_published_only_when_changed(self):
        """참여 안내: 처음 · 바뀌었을 때만 올리고, 같으면 요청 0. 실패는 한 시간 뒤 다시."""
        br, calls = self._configure()
        self.assertTrue(br.publish_guide("# 안내 v1")["ok"])
        self.assertEqual(calls[-1], ("POST", "/4ai/guide"))
        n = len(calls)
        self.assertEqual(br.publish_guide("# 안내 v1")["skipped"], "unchanged")
        self.assertEqual(br.publish_guide("# 안내 v2")["skipped"], "recent")  # 한 시간 안 — 다음에
        self.assertEqual(len(calls), n)  # 건너뛸 때는 요청 0

        def age_out():
            mark = br._read_mark()
            mark["guide_try_at"] = "2026-01-01T00:00:00+00:00"
            br.state_path.write_text(B.json.dumps(mark), encoding="utf-8")

        age_out()
        self.post_status = 500
        self.assertFalse(br.publish_guide("# 안내 v2")["ok"])
        self.assertEqual(br._read_mark()["guide_error"], "http_500")
        age_out()
        self.post_status = 200
        self.assertTrue(br.publish_guide("# 안내 v2")["ok"])
        self.assertIsNone(br._read_mark()["guide_error"])
        self.assertEqual(len([c for c in calls if c == ("POST", "/4ai/guide")]), 3)
        none = B.Bridge(self.store, keys_path=Path(self.tmp.name) / "none.env")
        self.assertEqual(none.publish_guide("x")["error"], "not_configured")

    def test_failed_publish_is_retried_next_run(self):
        """Worker 가 1101 · 5xx 로 실패하면 지문을 남기지 않는다 — 다음 크론이 다시 올린다."""
        br, calls = self._configure()
        self.post_status = 500
        st = {"round_id": "r2", "pipeline_at": "a"}
        out = br.publish(dict(st))
        self.assertFalse(out["ok"])
        self.assertEqual(br._read_mark()["push_fail_streak"], 1)
        self.assertFalse(br.publish(dict(st, pipeline_at="b"))["ok"])  # 건너뛰지 않고 다시 시도
        self.assertEqual(br._read_mark()["push_fail_streak"], 2)
        self.post_status = 200
        self.assertTrue(br.publish(dict(st, pipeline_at="c"))["ok"])
        self.assertEqual(br._read_mark()["push_fail_streak"], 0)
        self.assertEqual(len([c for c in calls if c[0] == "POST"]), 3)

    def test_pull_http_error_recorded(self):
        self.keys.write_text("FOURAI_BRIDGE_URL=https://hub.example\nFOURAI_ORACLE_TOKEN=t\n",
                             encoding="utf-8")
        B._request = lambda *a, **k: (500, None, "http_500")
        br = B.Bridge(self.store, keys_path=self.keys)
        out = br.pull()
        self.assertFalse(out["ok"])
        self.assertIn("http_500", br.state_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
