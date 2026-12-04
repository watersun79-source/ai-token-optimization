"""v13 추가 감사 워커 — 워크플로·문서 링크·비밀값·인코딩·WARM 정합성 (2026-12-05)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "workers"))
import orchestrator  # noqa: E402


class TestWorkflowGuardWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.workflow_guard_worker()

    def test_passes(self):
        self.assertTrue(self.result["ok"], self.result["problems"])

    def test_reads_every_workflow(self):
        self.assertGreaterEqual(self.result["files"], 1)
        per_file = self.result["per_file"]
        for name in ("ai-r16-hourly.yml", "validate.yml"):
            self.assertIn(name, per_file)

    def test_least_privilege_checks(self):
        for name, checks in self.result["per_file"].items():
            self.assertTrue(checks["permissions"], f"{name}: permissions 누락")
            self.assertTrue(checks["no_write_perm"], f"{name}: write 권한")
            self.assertTrue(checks["no_pr_target"], f"{name}: pull_request_target")


class TestRegistryWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.test_registry_worker()

    def test_every_worker_has_a_test(self):
        self.assertEqual(self.result["uncovered_workers"], [], self.result)
        self.assertTrue(self.result["ok"])

    def test_no_empty_or_duplicate_test_files(self):
        self.assertEqual(self.result["empty_test_files"], [])
        self.assertEqual(self.result["duplicate_class_names"], [])
        self.assertGreaterEqual(self.result["test_files"], 5)


class TestSecretScanWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.secret_scan_worker()

    def test_no_secret_patterns(self):
        self.assertEqual(self.result["hits"], [], f"비밀값 패턴: {self.result['hits']}")
        self.assertTrue(self.result["ok"])

    def test_scans_whole_tree(self):
        self.assertGreater(self.result["files_scanned"], 30)
        self.assertGreaterEqual(self.result["patterns"], 6)


class TestEncodingWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.encoding_worker()

    def test_valid_utf8(self):
        self.assertEqual(self.result["invalid_utf8"], [])
        self.assertEqual(self.result["nul_bytes"], [])
        self.assertTrue(self.result["ok"])

    def test_reports_hygiene_as_info(self):
        for key in ("crlf_files", "no_final_newline", "trailing_whitespace_lines"):
            self.assertIn(key, self.result)


class TestWarmConsistencyWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.warm_consistency_worker()

    def test_passes(self):
        self.assertTrue(self.result["ok"], self.result)

    def test_index_integrity(self):
        self.assertGreater(self.result["items"], 10)
        self.assertEqual(self.result["duplicate_ids"], [])
        self.assertEqual(self.result["duplicate_tags"], [])
        self.assertEqual(self.result["bad_timestamps"], [])
        self.assertEqual(self.result["bad_types"], [])
        self.assertGreater(self.result["tag_coverage_pct"], 0)


class TestCoreWorkersUntestedElsewhere(unittest.TestCase):
    """등록부 감사가 요구하는 최소 직접 시험 — 군단 보고에만 실리던 기본 워커 셋."""

    def test_search_worker_indexes_warm(self):
        result = orchestrator.search_worker()
        self.assertTrue(result["ok"], result)
        self.assertGreater(result["indexed_rows"], 10)

    def test_privacy_worker_scans_shared_memory(self):
        result = orchestrator.privacy_worker()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["leaks"], [])
        self.assertGreaterEqual(result["scanned_files"], 5)

    def test_protocol_worker_restore_tone(self):
        result = orchestrator.protocol_worker()
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["restore_tone_header"])
        self.assertEqual(result["missing"], [])


class TestParallelModes(unittest.TestCase):
    def test_thread_fallback_runs_subset(self):
        results, mode = orchestrator._run_workers([orchestrator.integrity_worker], 30, "thread")
        self.assertEqual(mode, "thread")
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0]["ok"])

    def test_worker_registry_matches(self):
        self.assertEqual(len(orchestrator.PARALLEL_WORKERS), 15)
        self.assertEqual(len(orchestrator.ALL_WORKERS), 17)


if __name__ == "__main__":
    unittest.main()
