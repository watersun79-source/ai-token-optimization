# -*- coding: utf-8 -*-
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from four_ai_hub import consensus, reward, schema  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import submission  # noqa: E402

NOW = datetime(2026, 12, 6, 5, 30, tzinfo=timezone.utc)


def norm(**kw):
    sub, errors, _ = schema.validate_submission(submission(**kw))
    assert sub is not None, errors
    return sub


class TestReward(unittest.TestCase):
    def test_full_four_agents_scores_nine(self):
        subs = [norm(agent=a, key="k") for a in schema.AGENTS]
        out = reward.compute_reward(consensus.build_consensus(subs), subs,
                                    bridge_ok=True, now=NOW)
        self.assertEqual(out["components"]["quorum"], 1.0)
        self.assertAlmostEqual(out["rl_4ai_reward"], 9.0)
        self.assertEqual(out["max"], 9.0)

    def test_mock_does_not_count_for_quorum(self):
        subs = [norm(agent="pickle", key="k", mode="local"),
                norm(agent="gemini", key="k", mode="mock"),
                norm(agent="claude", key="k", mode="mock")]
        out = reward.compute_reward(consensus.build_consensus(subs), subs, bridge_ok=None, now=NOW)
        self.assertEqual(out["components"]["quorum"], 0.25)
        self.assertEqual(out["mock_agents"], ["claude", "gemini"])
        self.assertEqual(out["local_agents"], ["pickle"])
        self.assertLess(out["rl_4ai_reward"], 9.0)

    def test_conflict_lowers_conflict_component(self):
        subs = [norm(agent="pickle", key="k", stance="support"),
                norm(agent="gemini", key="k", stance="support"),
                norm(agent="chatgpt", key="k", stance="refute"),
                norm(agent="claude", key="k", stance="refute")]
        out = reward.compute_reward(consensus.build_consensus(subs), subs, bridge_ok=True, now=NOW)
        self.assertEqual(out["components"]["conflict"], 0.0)

    def test_no_evidence_lowers_evidence(self):
        subs = [norm(agent="pickle", key="k", mode="local", evidence=False)]
        out = reward.compute_reward(consensus.build_consensus(subs), subs, bridge_ok=True, now=NOW)
        self.assertEqual(out["components"]["evidence"], 0.0)

    def test_bridge_absent_half_point(self):
        subs = [norm(agent="pickle", key="k", mode="local")]
        out = reward.compute_reward(consensus.build_consensus(subs), subs, bridge_ok=None, now=NOW)
        self.assertEqual(out["components"]["bridge"], 0.5)

    def test_bridge_failed_quarter_point(self):
        subs = [norm(agent="pickle", key="k", mode="local")]
        out = reward.compute_reward(consensus.build_consensus(subs), subs, bridge_ok=False, now=NOW)
        self.assertEqual(out["components"]["bridge"], 0.25)

    def test_selfcheck_failure_zero(self):
        subs = [norm(agent="pickle", key="k", mode="local")]
        out = reward.compute_reward(consensus.build_consensus(subs), subs,
                                    bridge_ok=True, selfcheck_ok=False, now=NOW)
        self.assertEqual(out["components"]["selfcheck"], 0.0)

    def test_old_submission_not_fresh(self):
        raw = submission("pickle", mode="local")
        raw["created_at"] = "2026-12-04T00:00:00+09:00"
        sub, errors, _ = schema.validate_submission(raw, now=NOW)
        self.assertEqual(errors, [])
        out = reward.compute_reward(consensus.build_consensus([sub]), [sub], bridge_ok=True, now=NOW)
        self.assertEqual(out["components"]["freshness"], 0.0)

    def test_format_penalty_with_errors(self):
        subs = [norm(agent="pickle", key="k", mode="local")]
        out = reward.compute_reward(consensus.build_consensus(subs), subs,
                                    errors=1, bridge_ok=True, now=NOW)
        self.assertEqual(out["components"]["format"], 0.5)

    def test_score_never_exceeds_nine(self):
        subs = [norm(agent=a, key="k") for a in schema.AGENTS]
        out = reward.compute_reward(consensus.build_consensus(subs), subs, bridge_ok=True, now=NOW)
        self.assertLessEqual(out["rl_4ai_reward"], out["max"])
        self.assertEqual(set(out["components"]), set(reward.COMPONENTS))


if __name__ == "__main__":
    unittest.main()
