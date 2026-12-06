# -*- coding: utf-8 -*-
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from four_ai_hub import consensus, schema  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import submission  # noqa: E402


def norm(**kw):
    sub, errors, _ = schema.validate_submission(submission(**kw))
    assert sub is not None, errors
    return sub


class TestConsensus(unittest.TestCase):
    def test_four_agents_agree(self):
        subs = [norm(agent=a, key="memory.hot_limit", text="HOT 은 2048바이트 이하") for a in schema.AGENTS]
        out = consensus.build_consensus(subs)
        self.assertEqual(out["quorum"], 4)
        self.assertEqual(out["consensus_score"], 1.0)
        self.assertEqual(out["conflicts"], [])
        self.assertEqual(out["clusters"][0]["status"], "확정")

    def test_two_agents_consensus_value(self):
        subs = [norm(agent="pickle", key="k", mode="local"),
                norm(agent="gemini", key="k")]
        out = consensus.build_consensus(subs)
        self.assertAlmostEqual(out["consensus_score"], 0.875, places=3)

    def test_conflict_detected(self):
        subs = [norm(agent="pickle", key="plan.date", stance="support"),
                norm(agent="gemini", key="plan.date", stance="support"),
                norm(agent="chatgpt", key="plan.date", stance="refute", refutes="plan.date"),
                norm(agent="claude", key="plan.date", stance="refute", refutes="plan.date")]
        out = consensus.build_consensus(subs)
        self.assertEqual(len(out["conflicts"]), 1)
        self.assertTrue(out["clusters"][0]["conflict"])
        self.assertEqual(out["clusters"][0]["status"], "충돌")

    def test_evidence_weight_matters(self):
        strong = norm(agent="gemini", key="k")
        weak_raw = submission("claude", key="k", evidence=False, confidence=0.9)
        weak, errors, _ = schema.validate_submission(weak_raw)
        self.assertEqual(errors, [])
        out = consensus.build_consensus([strong, weak])
        cluster = out["clusters"][0]
        weights = sorted(c["weight"] for c in cluster["claims"])
        self.assertEqual(weights[0], 0.45)   # 0.9 × 0.5
        self.assertEqual(weights[1], 0.9)    # 0.9 × 1.0

    def test_similar_text_clusters_without_same_key(self):
        a = norm(agent="pickle", key="a", text="오라클 1호기 역할은 공용 기억 무결성 점검이다")
        b = norm(agent="gemini", key="b", text="오라클 1호기 역할은 공용 기억 무결성 점검")
        out = consensus.build_consensus([a, b])
        self.assertEqual(len(out["clusters"]), 1)
        self.assertEqual(out["quorum"], 2)

    def test_different_topics_stay_separate(self):
        a = norm(agent="pickle", key="farm.rice", text="벼 직불금 신청 일정")
        b = norm(agent="gemini", key="card.cashback", text="카드 캐시백 한도 확인")
        out = consensus.build_consensus([a, b])
        self.assertEqual(len(out["clusters"]), 2)
        self.assertEqual(out["consensus_score"], 0.0)

    def test_canonical_majority(self):
        subs = [norm(agent="pickle", key="k", canonical="a" * 64),
                norm(agent="gemini", key="k", canonical="a" * 64),
                norm(agent="claude", key="k", canonical="a" * 64),
                norm(agent="chatgpt", key="k", canonical="b" * 64)]
        out = consensus.build_consensus(subs)
        self.assertEqual(out["canonical_sha"], "a" * 64)
        self.assertAlmostEqual(out["canonical_alignment"], 0.75)

    def test_corroborated_requires_confirmed_real_two(self):
        subs = [norm(agent="pickle", key="k", status="확정", mode="local"),
                norm(agent="gemini", key="k", status="확정")]
        out = consensus.build_consensus(subs)
        self.assertEqual(len(consensus.corroborated(out)), 1)

        mock_subs = [norm(agent="pickle", key="k", status="확정", mode="local"),
                     norm(agent="gemini", key="k", status="확정", mode="mock")]
        mock_out = consensus.build_consensus(mock_subs)
        self.assertEqual(consensus.corroborated(mock_out), [])

    def test_unverified_claim_not_promoted(self):
        subs = [norm(agent="pickle", key="k", status="미검증", mode="local"),
                norm(agent="gemini", key="k", status="미검증")]
        out = consensus.build_consensus(subs)
        self.assertEqual(consensus.corroborated(out), [])

    def test_empty_consensus(self):
        out = consensus.build_consensus([])
        self.assertEqual(out["quorum"], 0)
        self.assertEqual(out["consensus_score"], 0.0)
        self.assertEqual(out["claim_count"], 0)

    def test_similarity(self):
        self.assertGreaterEqual(consensus.similarity("공용 기억 무결성 점검", "공용 기억 무결성 점검한다"), 0.55)
        self.assertLess(consensus.similarity("벼 직불금", "카드 캐시백"), 0.1)


if __name__ == "__main__":
    unittest.main()
