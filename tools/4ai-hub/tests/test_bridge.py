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
