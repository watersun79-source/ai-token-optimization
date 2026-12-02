import hashlib
import json
import sys
import unittest
from pathlib import Path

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


class TestSquadTelemetryWorker(unittest.TestCase):
    def test_telemetry_summarises_squad(self):
        report = orchestrator.run_squad()
        telemetry = next(w for w in report["workers"] if w["worker"] == "squad_telemetry_worker")
        self.assertTrue(telemetry["ok"], telemetry)
        self.assertEqual(telemetry["workers_expected"], 10)
        self.assertEqual(telemetry["success_rate_pct"], 100.0)
        self.assertEqual(telemetry["coverage"], "8/8")
        self.assertIsNotNone(telemetry["slowest"])
        self.assertGreater(telemetry["total_ms"], 0)

    def test_telemetry_file_written(self):
        orchestrator.run_squad()
        path = ROOT / "docs" / "telemetry.json"
        self.assertTrue(path.exists())
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("latest", data)
        self.assertIsInstance(data["history"], list)
        self.assertGreaterEqual(len(data["history"]), 1)
        self.assertLessEqual(len(data["history"]), 60)


if __name__ == "__main__":
    unittest.main()
