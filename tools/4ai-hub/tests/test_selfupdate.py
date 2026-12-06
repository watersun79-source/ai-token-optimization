# -*- coding: utf-8 -*-
"""자동 업데이트 — 바뀐 파일만, 시험 통과 시에만 교체하고 실패하면 되돌린다."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))

from four_ai_hub import selfupdate as SU  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401 — 실제 키 파일을 읽지 않게 격리

FILES = ["4ai.py", "four_ai_hub/service.py", "adapters/new_adapter.py"]


class FakeRun:
    """unittest·import 확인 호출을 흉내낸다. codes 는 호출 순서대로 돌려줄 종료 코드."""

    def __init__(self, *codes):
        self.codes = list(codes)
        self.calls = []

    def __call__(self, cmd, cwd=None, env=None, capture_output=None, text=None, timeout=None):
        self.calls.append({"cmd": cmd, "cwd": cwd, "env": env})
        code = self.codes.pop(0) if self.codes else 0
        return SimpleNamespace(returncode=code, stderr="" if code == 0 else "FAILED (failures=1)")


def write(root: Path, rel: str, text: str) -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


class TestSelfUpdate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.src, self.dst = base / "repo" / "tools" / "4ai-hub", base / "4ai-hub"
        for root in (self.src, self.dst):
            write(root, "4ai.py", "cli v1\n")
            write(root, "four_ai_hub/service.py", "service v1\n")
        write(self.src, "adapters/new_adapter.py", "new\n")
        write(self.src, "four_ai_hub/service.py", "service v2\n")

    def tearDown(self):
        self.tmp.cleanup()

    def read(self, rel):
        return (self.dst / rel).read_text(encoding="utf-8")

    def test_plan_lists_only_changed(self):
        p = SU.plan(self.src, self.dst, FILES)
        self.assertEqual(sorted(p["changed"]), ["adapters/new_adapter.py", "four_ai_hub/service.py"])
        self.assertEqual(p["missing_source"], [])

    def test_nothing_to_do(self):
        write(self.dst, "four_ai_hub/service.py", "service v2\n")
        write(self.dst, "adapters/new_adapter.py", "new\n")
        run = FakeRun()
        self.assertEqual(SU.apply(self.src, self.dst, FILES, run=run)["action"], "none")
        self.assertEqual(run.calls, [])

    def test_dry_run_changes_nothing(self):
        out = SU.apply(self.src, self.dst, FILES, dry_run=True, run=FakeRun())
        self.assertEqual(out["action"], "would_update")
        self.assertEqual(self.read("four_ai_hub/service.py"), "service v1\n")

    def test_updates_after_tests_pass(self):
        run = FakeRun(0, 0)
        out = SU.apply(self.src, self.dst, FILES, run=run)
        self.assertEqual(out["action"], "updated")
        self.assertEqual(self.read("four_ai_hub/service.py"), "service v2\n")
        self.assertEqual(self.read("adapters/new_adapter.py"), "new\n")
        self.assertIn("unittest", run.calls[0]["cmd"])
        self.assertTrue(run.calls[0]["cwd"].endswith("staging"))  # 시험은 임시 트리에서
        self.assertTrue((self.dst / "selfupdate.jsonl").exists())

    def test_rejected_when_tests_fail(self):
        out = SU.apply(self.src, self.dst, FILES, run=FakeRun(1))
        self.assertEqual(out["action"], "rejected")
        self.assertFalse(out["ok"])
        self.assertEqual(self.read("four_ai_hub/service.py"), "service v1\n")
        self.assertFalse((self.dst / "adapters/new_adapter.py").exists())

    def test_rolled_back_when_smoke_fails(self):
        out = SU.apply(self.src, self.dst, FILES, run=FakeRun(0, 1))
        self.assertEqual(out["action"], "rolled_back")
        self.assertEqual(self.read("four_ai_hub/service.py"), "service v1\n")
        self.assertFalse((self.dst / "adapters/new_adapter.py").exists())

    def test_tests_run_without_real_keys_or_relay(self):
        saved = os.environ.get("FOURAI_RELAY_URL")
        os.environ["FOURAI_RELAY_URL"] = "https://should-not-leak.example/hook"
        try:
            run = FakeRun(0, 0)
            SU.apply(self.src, self.dst, FILES, run=run)
        finally:
            if saved is None:
                os.environ.pop("FOURAI_RELAY_URL", None)
            else:
                os.environ["FOURAI_RELAY_URL"] = saved
        env = run.calls[0]["env"]
        self.assertNotIn("FOURAI_RELAY_URL", env)
        self.assertEqual(Path(env["FOURAI_KEYS"]).read_text(encoding="utf-8"), "")

    def test_missing_source_is_reported(self):
        out = SU.apply(self.src, self.dst, FILES + ["tests/absent.py"], run=FakeRun())
        self.assertEqual(out["action"], "no_source")
        self.assertIn("tests/absent.py", out["missing"])

    def test_no_repo_copy(self):
        out = SU.apply(Path(self.tmp.name) / "nowhere", self.dst, FILES, run=FakeRun())
        self.assertEqual(out["action"], "no_source")

    def test_source_dir_from_config(self):
        (self.dst / "config.json").write_text('{"repo": "%s"}' % (Path(self.tmp.name) / "repo"),
                                              encoding="utf-8")
        self.assertEqual(SU.source_dir(self.dst), self.src)

    def test_build_info_tracks_install_against_repo_copy(self):
        before = SU.build_info(self.dst, self.src)
        self.assertEqual(len(before["build"]), 12)
        self.assertFalse(before["in_sync"])
        self.assertIsNone(before["last_selfupdate"])
        out = SU.apply(self.src, self.dst, FILES, run=FakeRun(0, 0))
        self.assertEqual(out["action"], "updated")
        after = SU.build_info(self.dst, self.src)
        self.assertNotEqual(after["build"], before["build"])
        self.assertEqual(after["build"], after["source_build"])
        self.assertTrue(after["in_sync"])
        self.assertEqual((after["last_selfupdate"]["action"], after["last_selfupdate"]["changed"]),
                         ("updated", 2))

    def test_last_event_keeps_no_test_output(self):
        SU.apply(self.src, self.dst, FILES, run=FakeRun(1))
        ev = SU.build_info(self.dst, self.src)["last_selfupdate"]
        self.assertEqual(set(ev), {"at", "action", "ok", "changed"})
        self.assertEqual((ev["action"], ev["ok"]), ("rejected", False))

    def test_build_info_without_repo_copy(self):
        info = SU.build_info(self.dst, Path(self.tmp.name) / "없음")
        self.assertIsNone(info["source_build"])
        self.assertIsNone(info["in_sync"])

    def test_deploy_list_matches_repository(self):
        missing = [f for f in SU.DEPLOY_FILES if not (HUB / f).exists()]
        self.assertEqual(missing, [])
        self.assertEqual(len(SU.DEPLOY_FILES), len(set(SU.DEPLOY_FILES)))


if __name__ == "__main__":
    unittest.main()
