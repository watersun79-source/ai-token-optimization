"""hub_selfupdate_worker — 오라클 동기화 군단이 허브 설치본을 저장소 main 에 맞춘다 (2026-12-06).

실제 배포 프로세스는 띄우지 않는다: 설치본은 임시 폴더, 띄우기(_spawn)는 가짜로 바꾼다.
"""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "workers"))
import orchestrator  # noqa: E402

sys.path.insert(0, str(orchestrator.HUB_SOURCE))
from ai_hub import selfupdate as SU  # noqa: E402


class FakeSpawn:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, cmd, **kw):
        if self.fail:
            raise OSError("no exec")
        self.calls.append({"cmd": cmd, **kw})
        return object()


def _install(target: Path) -> None:
    """설치본 흉내: 저장소 사본의 배포 파일 전부 + config.json."""
    for rel in SU.DEPLOY_FILES:
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(orchestrator.HUB_SOURCE / rel, dst)
    (target / "config.json").write_text('{"repo": ""}\n', encoding="utf-8")


class TestHubSelfupdateWorker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "AI-hub"
        self.env = mock.patch.dict(os.environ, {"FOURAI_ROOT": str(self.target), "FOURAI_SELFUPDATE": "1"})
        self.env.start()
        self.spawn = FakeSpawn()
        self.swap = mock.patch.object(orchestrator, "_spawn", self.spawn)
        self.swap.start()

    def tearDown(self):
        self.swap.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_not_installed_is_noop(self):
        # GitHub 러너 · 개발 PC: 설치본이 없으면 아무것도 하지 않고 성공으로 보고한다.
        r = orchestrator.hub_selfupdate_worker()
        self.assertEqual((r["ok"], r["action"]), (True, "not_installed"))
        self.assertEqual(self.spawn.calls, [])

    def test_in_sync_does_nothing(self):
        _install(self.target)
        r = orchestrator.hub_selfupdate_worker()
        self.assertEqual((r["ok"], r["action"], r["changed"]), (True, "none", 0))
        self.assertEqual(r["build"], r["source_build"])
        self.assertEqual(self.spawn.calls, [])

    def test_changed_starts_detached_selfupdate(self):
        _install(self.target)
        (self.target / "ai_hub" / "service.py").write_text("# old\n", encoding="utf-8")
        r = orchestrator.hub_selfupdate_worker()
        self.assertEqual((r["ok"], r["action"], r["changed"]), (True, "started", 1))
        self.assertNotEqual(r["build"], r["source_build"])
        self.assertEqual(len(self.spawn.calls), 1)
        call = self.spawn.calls[0]
        cmd = call["cmd"]
        self.assertIn(str(orchestrator.HUB_SOURCE / "ai_hub_cli.py"), cmd)
        self.assertEqual(cmd[cmd.index("--target") + 1], str(self.target))
        self.assertEqual(cmd[cmd.index("--source") + 1], str(orchestrator.HUB_SOURCE))
        self.assertIn("--restart-serve", cmd)
        self.assertIn("-B", cmd)  # 저장소 사본에 바이트코드를 남기지 않는다
        self.assertTrue(call["start_new_session"])  # 동기화 시간 제한에 같이 끊기지 않는다
        self.assertEqual(call["cwd"], str(self.target))
        # 워커는 파일을 직접 바꾸지 않는다 — 교체는 시험을 거치는 selfupdate 몫이다.
        self.assertEqual((self.target / "ai_hub" / "service.py").read_text(encoding="utf-8"), "# old\n")

    def test_missing_file_in_install_counts_as_change(self):
        _install(self.target)
        (self.target / "adapters" / "relay_adapter.py").unlink()  # 옛 설치본에는 새 파일이 없다
        r = orchestrator.hub_selfupdate_worker()
        self.assertEqual((r["action"], r["changed"]), ("started", 1))

    def test_switches_off(self):
        _install(self.target)
        (self.target / "ai_hub_cli.py").write_text("# old\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"FOURAI_SELFUPDATE": "0"}):
            self.assertEqual(orchestrator.hub_selfupdate_worker()["action"], "disabled")
        for flag in ("STOPPED", "NO_SELFUPDATE"):
            (self.target / flag).write_text("", encoding="utf-8")
            self.assertEqual(orchestrator.hub_selfupdate_worker()["action"], "disabled")
            (self.target / flag).unlink()
        self.assertEqual(self.spawn.calls, [])

    def test_spawn_failure_is_reported(self):
        _install(self.target)
        (self.target / "ai_hub_cli.py").write_text("# old\n", encoding="utf-8")
        with mock.patch.object(orchestrator, "_spawn", FakeSpawn(fail=True)):
            r = orchestrator.hub_selfupdate_worker()
        self.assertEqual((r["ok"], r["action"]), (False, "spawn_failed"))

    def test_registered_in_squad(self):
        self.assertIn("hub_selfupdate_worker", orchestrator.PARALLEL_WORKERS)


if __name__ == "__main__":
    unittest.main()
