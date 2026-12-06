# -*- coding: utf-8 -*-
"""오라클↔Worker 왕복 시험 — pull(ack) → 순서형 파이프라인 진행 → publish."""
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from four_ai_hub import bridge as B  # noqa: E402
from four_ai_hub import memory, pipeline, service  # noqa: E402
from four_ai_hub.schema import validate_submission  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_store, submission  # noqa: E402


class FakeWorker(BaseHTTPRequestHandler):
    queue: list = []
    published: dict = {}
    fail_writes = False  # 2026-12-07 06:xx KST 실측처럼 쓰기 경로만 500(error code 1101)
    writes = 0

    def log_message(self, *a):
        return

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/4ai/health":
            return self._json(200, {"ok": True, "queued": len(FakeWorker.queue)})
        if self.path.startswith("/4ai/inbox"):
            if "ack=1" in self.path:
                if FakeWorker.fail_writes:
                    return self._json(500, {"error": "error code: 1101"})
                FakeWorker.writes += 1
            items = list(FakeWorker.queue)
            if "ack=1" in self.path:
                FakeWorker.queue.clear()
            return self._json(200, {"ok": True, "items": items, "remaining": len(FakeWorker.queue)})
        if self.path == "/4ai/state":
            return self._json(200, FakeWorker.published or {"ok": False})
        return self._json(404, {})

    def do_POST(self):
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length).decode() or "{}")
        if FakeWorker.fail_writes:
            return self._json(500, {"error": "error code: 1101"})
        if self.path == "/4ai/state":
            FakeWorker.writes += 2  # state + history
            FakeWorker.published = body.get("state") or {}
            return self._json(200, {"ok": True})
        if self.path == "/4ai/guide":
            return self._json(200, {"ok": True})
        return self._json(404, {})


class TestBridgeRoundTrip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeWorker)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))
        self.keys = Path(self.tmp.name) / "keys.env"
        self.keys.write_text(
            f"FOURAI_BRIDGE_URL=http://127.0.0.1:{self.port}\nFOURAI_ORACLE_TOKEN=t\n",
            encoding="utf-8")
        FakeWorker.queue.clear()
        FakeWorker.published = {}
        FakeWorker.fail_writes = False
        FakeWorker.writes = 0

    def tearDown(self):
        self.tmp.cleanup()

    def test_pull_advance_publish(self):
        sha = memory.canonical_sha(self.store.repo())
        raw = submission("chatgpt", key="rule.k", text="HOT 은 2048바이트 이하", canonical=sha)
        sub, errors, _ = validate_submission(raw)
        self.assertEqual(errors, [])
        FakeWorker.queue.append({"key": "4ai:q:1", "received_ts": 1, "body": sub})

        br = B.Bridge(self.store, keys_path=self.keys)
        pulled = br.pull()
        self.assertTrue(pulled["ok"])
        self.assertEqual(pulled["added"], 1)
        self.assertEqual(len(self.store.inbox()), 1)

        result = service.run_pipeline(self.store, question="브리지 시험", allow_mock=False,
                                      bridge_ok=True)
        self.assertEqual(result["pipeline"]["progress"], "1/4")
        self.assertEqual(result["pipeline"]["current"], "claude")
        self.assertEqual(result["log"][0]["mode"], "live")

        st = self.store.state()
        self.assertEqual(st["pipeline"]["current"], "claude")
        self.assertTrue(st["pipeline_handoff"]["confirmed"])

        pushed = br.publish(st)
        self.assertTrue(pushed["ok"])
        self.assertEqual(FakeWorker.published["pipeline"]["current"], "claude")

        # 한 번 ack 한 제출은 다시 오지 않는다
        self.assertEqual(br.pull()["added"], 0)

    def test_worker_write_failure_does_not_stop_pipeline(self):
        """Worker 쓰기가 죽어도(1101) 오라클 파이프라인은 제 시한대로 진행하고, 살아나면 최신 상태를 올린다."""
        from datetime import timedelta
        from four_ai_hub.schema import parse_iso
        t0 = "2026-12-07T05:44:00+09:00"
        stuck = pipeline.new_pipeline("쓰기 장애 시험", memory.canonical_sha(self.store.repo()), t0)
        pipeline.PipelineStore(self.store.root).save(stuck)
        br = B.Bridge(self.store, keys_path=self.keys)
        FakeWorker.fail_writes = True
        FakeWorker.queue.append({"key": "4ai:q:1", "received_ts": 1, "body": {"agent": "claude"}})

        pulled = br.pull()
        self.assertFalse(pulled["ok"])  # 꺼내기 실패는 기록만 한다
        result = service.run_pipeline(self.store, allow_mock=False, bridge_ok=False,
                                      now=parse_iso(t0) + timedelta(minutes=31))
        self.assertEqual(result["pipeline"]["progress"], "1/4")  # chatgpt 시한 건너뛰기는 그대로
        self.assertFalse(br.publish(self.store.state())["ok"])
        self.assertEqual(FakeWorker.published, {})

        FakeWorker.fail_writes = False  # 한도 초기화 · 장애 회복
        FakeWorker.queue.clear()
        self.assertTrue(br.publish(self.store.state())["ok"])
        self.assertEqual(FakeWorker.published["pipeline"]["progress"], "1/4")

    def test_quiet_cycle_writes_only_on_change(self):
        """빈 큐 · 바뀐 것 없는 10분 크론 6번 → Worker KV 쓰기 0(옛 코드는 6×3=18)."""
        br = B.Bridge(self.store, keys_path=self.keys)
        service.run_pipeline(self.store, question="조용한 회차", allow_mock=False, bridge_ok=True)
        self.assertTrue(br.publish(self.store.state())["ok"])
        base = FakeWorker.writes
        for _ in range(6):
            self.assertTrue(br.pull()["ok"])
            service.run_pipeline(self.store, allow_mock=False, bridge_ok=True)  # chatgpt 시한 안 — 대기
            self.assertTrue(br.publish(self.store.state())["ok"])
        self.assertEqual(FakeWorker.writes, base)


if __name__ == "__main__":
    unittest.main()
