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
        self.assertEqual(len(report["workers"]), 6)
        print(f"[squad] cores={report['runner_cores']} elapsed={report['elapsed_secs']}s workers=6/6")


if __name__ == "__main__":
    unittest.main()
