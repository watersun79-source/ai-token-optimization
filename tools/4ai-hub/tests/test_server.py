# -*- coding: utf-8 -*-
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from four_ai_hub import server as S  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_store, submission  # noqa: E402


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.store = make_store(Path(cls.tmp.name))
        cls.httpd = S.make_server(cls.store, host="127.0.0.1", port=0,
                                  guide_text="# 4AI guide\nSUBMIT HERE\n")
        cls.port = cls.httpd.server_address[1]
        cls.token = S.ensure_token(cls.store.root)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def req(self, method, path, body=None, token=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode() if body is not None else None
        headers = {"content-type": "application/json"}
        if token:
            headers["x-4ai-token"] = token
        r = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_health_public(self):
        code, body = self.req("GET", "/health")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])

    def test_guide_public(self):
        code, body = self.req("GET", "/guide")
        self.assertEqual(code, 200)
        self.assertIn("SUBMIT HERE", body)

    def test_state_shape(self):
        code, body = self.req("GET", "/state")
        self.assertEqual(code, 200)
        st = json.loads(body)
        self.assertTrue(st.get("ok") is False or st.get("round_id"))

    def test_submit_requires_token(self):
        code, body = self.req("POST", "/submit", submission("gemini"))
        self.assertEqual(code, 401)

    def test_submit_with_token(self):
        code, body = self.req("POST", "/submit", submission("gemini"), token=self.token)
        self.assertEqual(code, 200)
        out = json.loads(body)
        self.assertTrue(out["ok"])
        self.assertTrue(out["queued"])

    def test_submit_bad_body(self):
        code, body = self.req("POST", "/submit", {"agent": "gemini", "claims": []}, token=self.token)
        self.assertEqual(code, 422)
        self.assertIn("claims_empty", json.loads(body)["errors"])

    def test_round_with_token(self):
        code, body = self.req("POST", "/round", {"question": "상태 점검"}, token=self.token)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["question"], "상태 점검")

    def test_bridge_and_memory(self):
        code, _ = self.req("GET", "/bridge.md")
        self.assertEqual(code, 200)
        code, _ = self.req("GET", "/memory")
        self.assertEqual(code, 200)

    def test_read_view(self):
        code, body = self.req("GET", "/read?topic=HOT")
        self.assertEqual(code, 200)
        self.assertIn("how_to_submit", json.loads(body))

    def test_unknown(self):
        code, _ = self.req("GET", "/nope")
        self.assertEqual(code, 404)

    def test_token_file_private(self):
        path = self.store.root / ".local-token"
        if not path.exists():
            self.skipTest("FOURAI_LOCAL_TOKEN 환경변수 경로")
        mode = path.stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()
