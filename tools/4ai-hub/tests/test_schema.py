# -*- coding: utf-8 -*-
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from four_ai_hub import schema  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import recent, submission  # noqa: E402


class TestSchema(unittest.TestCase):
    def test_valid_submission_normalized(self):
        raw = submission("gemini")
        sub, errors, blocked = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.assertIsNotNone(sub)
        self.assertEqual(sub["agent"], "gemini")
        self.assertEqual(sub["claims"][0]["status"], "확정")
        self.assertEqual(sub["mode"], "live")
        self.assertEqual(blocked, 0)
        self.assertTrue(sub["submission_id"].startswith("gemini-"))

    def test_unknown_agent_rejected(self):
        sub, errors, _ = schema.validate_submission(submission("gemini"))
        self.assertIsNotNone(sub)
        bad, errors, _ = schema.validate_submission(submission("gemini", ), agent="gpt5")
        self.assertIsNone(bad)
        self.assertIn("agent_unknown", errors)

    def test_status_fallback_and_confidence_clamp(self):
        raw = submission("chatgpt")
        raw["claims"][0]["status"] = "아마"
        raw["claims"][0]["confidence"] = 4.2
        sub, errors, _ = schema.validate_submission(raw)
        self.assertIn("claim_1_status_bad", errors)
        self.assertIsNone(sub)

    def test_confidence_clamped_when_otherwise_valid(self):
        raw = submission("chatgpt")
        raw["claims"][0]["confidence"] = -3
        sub, errors, _ = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.assertEqual(sub["claims"][0]["confidence"], 0.0)

    def test_pii_is_scrubbed(self):
        raw = submission("claude")
        phone = "010" + "-" + "0000" + "-" + "0000"
        email = "user" + "@" + "example.com"
        raw["claims"][0]["text"] = f"연락처 {phone} 로 보내고 {email} 확인"
        sub, errors, blocked = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(blocked, 2)
        self.assertNotIn(phone, sub["claims"][0]["text"])
        self.assertIn("[PII:phone]", sub["claims"][0]["text"])
        self.assertIn("[PII:email]", sub["claims"][0]["text"])

    def test_stale_submission_rejected(self):
        raw = submission("gemini")
        raw["created_at"] = "2026-11-01T00:00:00+09:00"
        sub, errors, _ = schema.validate_submission(raw)
        self.assertIsNone(sub)
        self.assertIn("submission_stale", errors)

    def test_future_submission_rejected(self):
        raw = submission("gemini")
        raw["created_at"] = recent(60 * 24 * 30)  # 실행 시각 30일 뒤
        sub, errors, _ = schema.validate_submission(raw)
        self.assertIn("submission_future", errors)

    def test_empty_claims_rejected(self):
        raw = submission("gemini")
        raw["claims"] = []
        sub, errors, _ = schema.validate_submission(raw)
        self.assertIsNone(sub)
        self.assertIn("claims_empty", errors)

    def test_key_derived_from_text(self):
        raw = submission("gemini")
        raw["claims"][0].pop("key")
        sub, errors, _ = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.assertTrue(sub["claims"][0]["key"].startswith("hot-은-2048"))

    def test_too_many_claims_truncated(self):
        raw = submission("gemini")
        raw["claims"] = [dict(raw["claims"][0], claim_id=f"c{i}", key=f"k{i}") for i in range(30)]
        sub, errors, _ = schema.validate_submission(raw)
        self.assertIn("claims_too_many", errors)
        self.assertIsNone(sub)

    def test_sha256_and_text_key(self):
        self.assertEqual(len(schema.sha256_hex("x")), 64)
        self.assertEqual(schema.text_key("HOT 은 2048 바이트"), "hot-은-2048-바이트")

    def test_scrub_nested(self):
        phone = "010" + "-" + "2222" + "-" + "3333"
        email = "x" + "@" + "y.co"
        obj, n = schema.scrub({"a": [phone], "b": {"c": email}})
        self.assertEqual(n, 2)
        self.assertEqual(obj["a"][0], "[PII:phone]")
        self.assertEqual(obj["b"]["c"], "[PII:email]")


if __name__ == "__main__":
    unittest.main()
