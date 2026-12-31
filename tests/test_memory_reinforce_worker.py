import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "workers"))
import orchestrator  # noqa: E402

KST = timezone(timedelta(hours=9))


def _rule(ts: str) -> list[str]:
    return ["W-9999", ts, "rule", "테스트 규칙"]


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
        # 최근 7일 규칙 수는 실제 날짜에 따라 0 이 될 수 있다(정보 필드). 형식과 일관성만 본다.
        self.assertIsInstance(r["recent_rules_7d"], int)
        self.assertGreaterEqual(r["recent_rules_7d"], 0)
        self.assertLessEqual(r["recent_rules_7d"], r["rules_total"])
        self.assertIsInstance(r["stale_rules_7d"], bool)
        self.assertEqual(r["stale_rules_7d"], r["recent_rules_7d"] == 0)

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


class TestRecentRulesWindow(unittest.TestCase):
    """7일 경계는 벽시계가 아니라 고정 now 로 판정한다."""

    NOW = datetime(2027, 1, 1, 0, 0, tzinfo=KST)
    CUTOFF = datetime(2026, 12, 25, 0, 0, tzinfo=KST)

    def test_full_iso_timestamp_is_used(self):
        # 경계 = 2026-12-25T04:54:35+09:00. 시각까지 비교해야 경계 앞뒤가 갈린다.
        now = datetime(2027, 1, 1, 4, 54, 35, tzinfo=KST)
        rules = [
            _rule("2026-12-25T04:54:35+09:00"),  # 경계와 같음 → 포함
            _rule("2026-12-25T04:54:34+09:00"),  # 1초 전 → 제외
            _rule("2026-12-25T04:54:34"),         # 시간대 없음 → KST 로 간주 → 제외
            _rule("2026-12-24T23:59:59+09:00"),
        ]
        self.assertEqual(orchestrator._count_recent_rules(rules, now), 1)
        self.assertEqual(
            orchestrator._count_recent_rules([_rule("2026-12-25T04:54:34+09:00")], now), 0)

    def test_boundary_date_only_and_invalid_timestamps(self):
        rules = [
            _rule("2026-12-25"),              # 날짜만 → KST 00:00 = 경계와 같으므로 포함
            _rule("2026-12-24"),              # 하루 전 → 제외
            _rule("2026-12-26T12:00:00"),     # 시간대 없음 → KST 로 간주 → 포함
            _rule("not-a-timestamp"),         # 해석 불가 → 건너뜀
        ]
        self.assertEqual(orchestrator._count_recent_rules(rules, self.NOW), 2)

    def test_zero_recent_rules_does_not_fail_worker(self):
        # 7일 지난 규칙뿐이어도 품질 지표가 정상이면 ok 이고 stale_rules_7d 만 True 다.
        far_future = datetime(2035, 1, 1, tzinfo=timezone.utc)
        r = orchestrator.memory_reinforce_worker(now=far_future)
        self.assertEqual(r["recent_rules_7d"], 0)
        self.assertTrue(r["stale_rules_7d"])
        self.assertTrue(r["ok"], f"memory_reinforce_worker failed with stale rules: {r}")


if __name__ == "__main__":
    unittest.main()
