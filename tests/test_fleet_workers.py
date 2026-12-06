import hashlib
import json
import os
import sys
import unittest
from pathlib import Path

# 오라클에서 이 시험이 돌아도 군단의 hub_selfupdate_worker 가 실제 배포를 띄우지 않게 한다.
os.environ["FOURAI_SELFUPDATE"] = "0"

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "workers"))
import orchestrator  # noqa: E402


class TestBackupAuditWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.backup_audit_worker()

    def test_passes(self):
        self.assertTrue(self.result["ok"], f"backup_audit_worker failed: {self.result}")

    def test_core_files_present(self):
        self.assertEqual(self.result["missing"], [])
        for name in ("HOT.md", "WARM.md", "RECOVERY.md", "PROTOCOL.md", "MANIFEST.json"):
            self.assertTrue(self.result["files_present"][name], f"{name} missing")

    def test_hashes_match_manifest(self):
        manifest = json.loads((ROOT / "MANIFEST.json").read_text(encoding="utf-8"))["files"]
        checked = 0
        for name, info in manifest.items():
            p = ROOT / name
            if not p.exists():
                continue
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), info["sha256"])
            checked += 1
        self.assertGreaterEqual(checked, 5)
        self.assertEqual(self.result["manifest_hashes"]["bad_files"], [])

    def test_hot_warm_version_consistent(self):
        versions = self.result["versions"]
        self.assertTrue(versions["hot_warm_consistent"], versions)
        self.assertTrue(self.result["dates"]["consistent"], self.result["dates"])


class TestRuleConflictWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.rule_conflict_worker()

    def test_passes(self):
        self.assertTrue(self.result["ok"], f"rule_conflict_worker failed: {self.result}")

    def test_no_duplicates_or_contradictions(self):
        self.assertEqual(self.result["duplicate_ids"], [])
        self.assertEqual(self.result["duplicates"], [])
        self.assertEqual(self.result["contradictions"], [])

    def test_superseded_references_resolve(self):
        self.assertEqual(self.result["broken_superseded_refs"], [])
        for item in self.result["superseded"]:
            self.assertRegex(item["replaced_by"], r"^W-\d{4}$")

    def test_scans_all_rules(self):
        warm_rules = [
            ln for ln in (ROOT / "WARM.md").read_text(encoding="utf-8").splitlines()
            if ln.startswith("W-") and ln.count("|") >= 4 and ln.split("|")[2].strip() == "rule"
        ]
        self.assertEqual(self.result["rules_scanned"], len(warm_rules))
        self.assertGreater(self.result["active_rules"], 0)


class TestDriftWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.drift_worker()

    def test_passes(self):
        self.assertTrue(self.result["ok"], f"drift_worker failed: {self.result}")

    def test_core_docs_present(self):
        self.assertEqual(self.result["missing_files"], [])
        self.assertTrue(all(self.result["core_docs"].values()), self.result["core_docs"])

    def test_hot_pointer_targets_exist(self):
        self.assertEqual(self.result["dangling_hot_refs"], [])
        self.assertGreater(self.result["hot_warm_refs"], 0)

    def test_manifest_only_points_at_existing_core_docs(self):
        self.assertEqual(self.result["manifest_points_missing"], [])

    def test_dashboard_matches_worker_count(self):
        self.assertEqual(self.result["dashboard"], "fresh")


class TestRepoScanWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = orchestrator.repo_scan_worker()

    def test_no_private_data_in_public_tree(self):
        self.assertEqual(self.result["pii_hits"], [], f"개인정보 패턴: {self.result['pii_hits']}")
        self.assertTrue(self.result["ok"], f"repo_scan_worker failed: {self.result}")

    def test_no_oversize_files(self):
        self.assertEqual(self.result["oversize"], [])

    def test_scans_whole_tree(self):
        self.assertGreater(self.result["files_scanned"], 30)
        self.assertGreater(self.result["bytes_scanned"], 100_000)


class TestSquadTelemetryWorker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = orchestrator.run_squad()

    def test_telemetry_summarises_squad(self):
        telemetry = next(w for w in self.report["workers"] if w["worker"] == "squad_telemetry_worker")
        expected = len(orchestrator.PARALLEL_WORKERS)
        self.assertTrue(telemetry["ok"], telemetry)
        self.assertEqual(telemetry["workers_expected"], len(orchestrator.ALL_WORKERS))
        self.assertEqual(telemetry["success_rate_pct"], 100.0)
        self.assertEqual(telemetry["coverage"], f"{expected}/{expected}")
        self.assertIsNotNone(telemetry["slowest"])
        self.assertGreater(telemetry["total_ms"], 0)

    def test_network_and_dashboard_workers_reported(self):
        names = {w["worker"] for w in self.report["workers"]}
        for name in ("web_scout_worker", "dashboard_worker"):
            self.assertIn(name, names)

    def test_telemetry_file_written(self):
        path = ROOT / "docs" / "telemetry.json"
        self.assertTrue(path.exists())
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("latest", data)
        self.assertIsInstance(data["history"], list)
        self.assertGreaterEqual(len(data["history"]), 1)
        self.assertLessEqual(len(data["history"]), 60)


if __name__ == "__main__":
    unittest.main()
