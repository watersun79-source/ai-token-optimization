# -*- coding: utf-8 -*-
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ai_hub import guide, memory  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_repo  # noqa: E402


class TestGuide(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = make_repo(Path(cls.tmp.name))
        cls.text = guide.build_guide(str(cls.repo))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_has_entry_points(self):
        for token in ("/4ai/state", "/4ai/submit", "/4ai/guide", "127.0.0.1:8788", "ai_hub_cli.py read"):
            self.assertIn(token, self.text)

    def test_has_submission_contract(self):
        for token in ('"agent"', '"canonical_sha"', '"claims"', '"status"', '"evidence"',
                      "확정", "미검증", "가설"):
            self.assertIn(token, self.text)

    def test_has_mcp_entry(self):
        for token in ("/mcp", "get_4ai_state", "get_fleet_status", "submit_4ai_turn",
                      "arguments.token", "Add custom connector"):
            self.assertIn(token, self.text)

    def test_has_reward_table(self):
        for token in ("rl_4ai_reward", "quorum", "evidence", "consensus", "conflict",
                      "selfcheck", "9.0"):
            self.assertIn(token, self.text)

    def test_embeds_canonical_sha(self):
        self.assertIn(memory.canonical_sha(self.repo), self.text)

    def test_no_public_ip_or_private_data(self):
        self.assertNotIn("132.145", self.text)
        self.assertNotIn("168.110", self.text)
        self.assertIsNone(re.search(r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}", self.text))
        self.assertNotIn("watersun79@gmail.com", self.text)

    def test_web_goes_through_browse(self):
        # 2026-12-10 사용자: 피클 · Claude 는 원격 브라우저(browse)로 웹을 읽어 한도를 아낀다
        for token in ("`browse`", "max_chars", "find", "act", "get_4ai_brief"):
            self.assertIn(token, self.text)

    def test_all_agents_listed(self):
        for agent in ("pickle", "chatgpt", "gemini", "claude"):
            self.assertIn(f"`{agent}`", self.text)


if __name__ == "__main__":
    unittest.main()
