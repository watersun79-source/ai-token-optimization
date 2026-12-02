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
        self.assertEqual(len(report["workers"]), 10)
        self.assertEqual(report["workers_total"], 10)
        names = [w["worker"] for w in report["workers"]]
        self.assertEqual(len(names), len(set(names)), f"Duplicate worker names: {names}")
        for name in orchestrator.ALL_WORKERS:
            self.assertIn(name, names)
        print(f"[squad] cores={report['runner_cores']} elapsed={report['elapsed_secs']}s workers=10/10")

    def test_command_structure(self):
        report = orchestrator.run_squad()
        self.assertEqual(report["commander"], "Pickle AI (물과태양)")
        self.assertIsInstance(report["runner_cores"], int)
        self.assertGreater(report["runner_cores"], 0)
        self.assertEqual({w["worker"] for w in report["workers"]}, set(orchestrator.ALL_WORKERS))

    def test_every_worker_reports_timing(self):
        report = orchestrator.run_squad()
        for worker in report["workers"]:
            self.assertIn("duration_ms", worker, f"{worker['worker']} missing duration_ms")
            self.assertGreaterEqual(worker["duration_ms"], 0)


if __name__ == "__main__":
    unittest.main()
