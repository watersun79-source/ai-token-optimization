import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "workers"))
import orchestrator  # noqa: E402


class TestMemoryReinforceWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.memory_reinforce_worker()

    def test_worker_passes(self):
        self.assertTrue(self.result["ok"], f"memory_reinforce_worker failed: {self.result}")

    def test_counts_are_real(self):
        r = self.result
        warm_items = [
            ln for ln in (ROOT / "WARM.md").read_text(encoding="utf-8").splitlines()
            if ln.startswith("W-") and ln.count("|") >= 4
        ]
        self.assertEqual(r["warm_items"], len(warm_items))
        self.assertGreater(r["warm_items"], 10)
        self.assertGreaterEqual(r["rules_total"], 1)
        self.assertLessEqual(r["rules_total"], r["warm_items"])
        self.assertGreaterEqual(r["recent_rules_7d"], 1)

    def test_core_keywords_recall(self):
        r = self.result
        self.assertEqual(r["missing_core"], [], f"FTS5 missing core keywords: {r['keyword_hits']}")
        for kw in ("오라클", "GitHub", "개인정보", "말투"):
            self.assertGreater(r["keyword_hits"][kw]["hits"], 0, f"no FTS5 hit for {kw}")
            self.assertIsNotNone(r["keyword_hits"][kw]["best_bm25"])

    def test_hot_budget_and_docs(self):
        r = self.result
        self.assertLessEqual(r["hot_bytes"], 2048)
        self.assertTrue(r["hot_budget_ok"])
        self.assertEqual(r["missing_docs"], [])
        self.assertEqual(r["recovery_protocol"], {"RECOVERY.md": True, "PROTOCOL.md": True})

    def test_reinforce_score_range(self):
        score = self.result["reinforce_score"]
        self.assertGreaterEqual(score, 0)
        self.assertLessEqual(score, 100)
        self.assertGreaterEqual(score, 60, f"memory reinforcement score too low: {score}")


if __name__ == "__main__":
    unittest.main()
