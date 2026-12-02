import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "workers"))
import orchestrator  # noqa: E402


class TestGitHubWorkerSquad(unittest.TestCase):
    def test_parallel_worker_squad(self):
        report = orchestrator.run_squad()
        self.assertTrue(report["all_ok"], f"Worker squad failed: {report}")
        self.assertEqual(len(report["workers"]), 7)
        names = [w["worker"] for w in report["workers"]]
        self.assertEqual(len(names), len(set(names)), f"Duplicate worker names: {names}")
        self.assertIn("memory_reinforce_worker", names)
        print(f"[squad] cores={report['runner_cores']} elapsed={report['elapsed_secs']}s workers=7/7")

    def test_command_structure(self):
        report = orchestrator.run_squad()
        self.assertEqual(report["commander"], "Pickle AI (물과태양)")
        self.assertIsInstance(report["runner_cores"], int)
        self.assertGreater(report["runner_cores"], 0)
        self.assertEqual({w["worker"] for w in report["workers"]}, {
            "integrity_worker", "search_worker", "privacy_worker", "protocol_worker",
            "memory_reinforce_worker", "web_scout_worker", "dashboard_worker",
        })


if __name__ == "__main__":
    unittest.main()
