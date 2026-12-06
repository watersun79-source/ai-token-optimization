# -*- coding: utf-8 -*-
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from four_ai_hub import service, store as store_mod  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import make_store, submission  # noqa: E402


class TestStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_dedupe(self):
        from four_ai_hub.schema import validate_submission
        sub, _, _ = validate_submission(submission("gemini"))
        first = self.store.add_submissions([sub])
        second = self.store.add_submissions([sub])
        self.assertEqual(first["added"], 1)
        self.assertEqual(second["added"], 0)
        self.assertEqual(second["duplicate"], 1)

    def test_prune_old(self):
        from four_ai_hub.schema import validate_submission
        old = submission("gemini")
        old["created_at"] = "2026-11-20T00:00:00+09:00"
        sub, errors, _ = validate_submission(old, max_age_h=24 * 365)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])
        fresh, _, _ = validate_submission(submission("claude"))
        self.store.add_submissions([fresh])
        self.store.add_submissions([])
        ids = [r["submission_id"] for r in self.store.inbox()]
        self.assertIn(fresh["submission_id"], ids)
        self.assertNotIn(sub["submission_id"], ids)

    def test_config_repo(self):
        self.assertTrue((self.store.repo() / "HOT.md").exists())

    def test_state_alias_written(self):
        self.store.write_state({"round_id": "r1", "ok": True})
        self.assertTrue((self.store.root / "4ai_status.json").exists())
        self.assertEqual(json.loads(self.store.alias_path.read_text())["round_id"], "r1")

    def test_weights_update(self):
        consensus = {"clusters": [{"conflict": False, "status": "확정",
                                   "claims": [{"agent": "gemini", "stance": "support"}]}]}
        reward = {"rl_4ai_reward": 8.0}
        w = self.store.update_weights(consensus, [{"agent": "gemini"}], reward)
        self.assertIn("gemini", w["agents"])
        self.assertEqual(w["agents"]["gemini"]["submissions"], 1)

    def test_bridge_markdown_written(self):
        self.store.write_bridge("### x\n[확정] a")
        self.assertIn("[확정]", (self.store.root / "bridge.md").read_text(encoding="utf-8"))


class TestRound(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_round_with_only_pickle_is_honest(self):
        result = service.run_round(self.store, allow_mock=True)
        st = result["state"]
        self.assertEqual(st["quorum"], "1/4")
        self.assertEqual(st["reward"]["local_agents"], ["pickle"])
        self.assertEqual(sorted(st["reward"]["mock_agents"]), ["chatgpt", "claude", "gemini"])
        self.assertIsNotNone(st["simulation"])
        self.assertLess(st["rl_4ai_reward"], 7.0)
        self.assertTrue(st["canonical_sha"])

    def test_round_with_two_live_agents_promotes_memory(self):
        extra = [
            submission("gemini", key="rule.hot_limit", text="HOT 은 2048바이트 이하를 유지한다",
                       canonical=None),
            submission("claude", key="rule.hot_limit", text="HOT 은 2048바이트 이하를 유지한다",
                       canonical=None),
        ]
        # canonical 은 실제 기준본으로 맞춘다
        from four_ai_hub import memory
        sha = memory.canonical_sha(self.store.repo())
        for e in extra:
            e["canonical_sha"] = sha
        result = service.run_round(self.store, extra_submissions=extra)
        st = result["state"]
        self.assertEqual(st["quorum"], "3/4")
        keys = [p["key"] for p in st["promoted"]]
        self.assertIn("rule-hot-limit", keys)
        self.assertEqual(st["memory_total"], 1)
        self.assertGreater(st["rl_4ai_reward"], 6.0)

    def test_round_state_has_bridge_fields(self):
        result = service.run_round(self.store)
        st = result["state"]
        for key in ("round_id", "canonical_sha", "consensus_score", "reward", "confirmed",
                    "unverified", "conflicts", "next_actions", "agents", "state_sha16"):
            self.assertIn(key, st)
        self.assertIn("[확정]", result["bridge"])
        self.assertIn("rl_4ai_reward", result["bridge"])

    def test_round_is_deterministic_across_stores(self):
        tmp2 = tempfile.TemporaryDirectory()
        store2 = make_store(Path(tmp2.name))
        a = service.run_round(self.store)
        b = service.run_round(store2)
        self.assertEqual(a["state"]["canonical_sha"], b["state"]["canonical_sha"])
        self.assertEqual(a["state"]["consensus_score"], b["state"]["consensus_score"])
        self.assertEqual(a["state"]["rl_4ai_reward"], b["state"]["rl_4ai_reward"])
        tmp2.cleanup()

    def test_read_view(self):
        service.run_round(self.store)
        view = service.read_view(self.store)
        self.assertTrue(view["round_id"])
        self.assertIn("how_to_submit", view)

    def test_extra_submissions_deduped_against_inbox(self):
        from four_ai_hub import memory
        from four_ai_hub.schema import validate_submission
        sha = memory.canonical_sha(self.store.repo())
        subs = []
        for agent in ("chatgpt", "gemini"):
            raw = submission(agent, key="k.dup", canonical=sha)
            raw["mode"] = "live"
            sub, errors, _ = validate_submission(raw)
            self.assertEqual(errors, [])
            subs.append(sub)
        self.store.add_submissions(subs)
        result = service.run_round(self.store, extra_submissions=subs, collect_adapters=False)
        self.assertEqual(result["state"]["quorum"], "2/4")
        self.assertEqual(result["state"]["reward"]["components"]["consensus"], 0.875)

    def test_fleet_status_merge_preserves_other_sections(self):
        fleet_dir = Path(self.tmp.name) / "pickle-memory"
        fleet_dir.mkdir(parents=True, exist_ok=True)
        fleet = fleet_dir / "fleet-status.json"
        fleet.write_text(json.dumps({"clone": {"ok": True, "rounds": 7}, "sync": {"in_sync": True}}),
                         encoding="utf-8")
        service.run_round(self.store, allow_mock=True)
        data = json.loads(fleet.read_text(encoding="utf-8"))
        self.assertEqual(data["clone"]["rounds"], 7)
        self.assertTrue(data["sync"]["in_sync"])
        self.assertIn("4ai", data)
        self.assertEqual(data["4ai"]["agents"], ["pickle"])
        self.assertIn("turn", data["4ai"])

    def test_no_mock_round(self):
        result = service.run_round(self.store, allow_mock=False)
        self.assertIsNone(result["state"]["simulation"])
        self.assertEqual(result["state"]["reward"]["mock_agents"], [])


if __name__ == "__main__":
    unittest.main()
