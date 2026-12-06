import os
import sys
import unittest
from pathlib import Path

# 오라클에서 이 시험이 돌아도 군단의 hub_selfupdate_worker 가 실제 배포를 띄우지 않게 한다.
# (모듈을 읽을 때 정해야 프로세스 병렬의 자식도 같은 값을 받는다.)
os.environ["FOURAI_SELFUPDATE"] = "0"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "workers"))
import orchestrator  # noqa: E402

_REPORT = None


def setUpModule():
    """군단은 한 번만 돌린다 — 3개 시험이 같은 결과를 나눠 본다(CI 시간 3배→1배)."""
    global _REPORT
    _REPORT = orchestrator.run_squad()


class TestGitHubWorkerSquad(unittest.TestCase):
    def test_parallel_worker_squad(self):
        report = _REPORT
        self.assertTrue(report["all_ok"], f"Worker squad failed: {report}")
        self.assertEqual(len(report["workers"]), len(orchestrator.ALL_WORKERS))
        self.assertEqual(report["workers_total"], len(orchestrator.ALL_WORKERS))
        names = [w["worker"] for w in report["workers"]]
        self.assertEqual(len(names), len(set(names)), f"Duplicate worker names: {names}")
        for name in orchestrator.ALL_WORKERS:
            self.assertIn(name, names)
        print(f"[squad] cores={report['runner_cores']} mem={report.get('runner_mem_gb')}GB "
              f"mode={report.get('mode')} elapsed={report['elapsed_secs']}s "
              f"workers={len(names)}/{len(orchestrator.ALL_WORKERS)}")

    def test_command_structure(self):
        report = _REPORT
        self.assertEqual(report["commander"], "Pickle AI (물과태양)")
        self.assertIsInstance(report["runner_cores"], int)
        self.assertGreater(report["runner_cores"], 0)
        self.assertIn(report.get("mode"), {"process", "thread"})
        self.assertEqual({w["worker"] for w in report["workers"]}, set(orchestrator.ALL_WORKERS))

    def test_every_worker_reports_timing(self):
        report = _REPORT
        for worker in report["workers"]:
            self.assertIn("duration_ms", worker, f"{worker['worker']} missing duration_ms")
            self.assertGreaterEqual(worker["duration_ms"], 0)


if __name__ == "__main__":
    unittest.main()
