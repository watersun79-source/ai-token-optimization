# -*- coding: utf-8 -*-
"""orchestra_verify.py — 임시 git 저장소만 쓴다(원격 · 실제 저장소를 건드리지 않는다)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import orchestra_verify as V  # noqa: E402


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


class TestVerify(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "r"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.invalid")
        git(self.repo, "config", "user.name", "t")
        (self.repo / "a.py").write_text("A = 1\n")
        (self.repo / "shared.py").write_text("S = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")

    def branch(self, name, files):
        git(self.repo, "checkout", "-q", "-b", name, "main")
        for f, text in files.items():
            (self.repo / f).write_text(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", name)
        git(self.repo, "checkout", "-q", "main")

    def test_owned_change_with_passing_command_is_ok(self):
        self.branch("w1", {"a.py": "A = 2\n", "test_a.py": "x = 1\n"})
        res = V.verify(self.repo, "w1", ["a.py", "test_*.py"], ["grep -q 'A = 2' a.py"], fetch=False)
        self.assertTrue(res["ok"], res)
        self.assertEqual(sorted(res["changed"]), ["a.py", "test_a.py"])
        self.assertEqual(res["cmds"][0]["rc"], 0)

    def test_outside_file_or_failing_command_fails(self):
        self.branch("w2", {"a.py": "A = 3\n", "shared.py": "S = 2\n"})
        res = V.verify(self.repo, "w2", ["a.py"], [], fetch=False)
        self.assertFalse(res["ok"])
        self.assertEqual(res["outside"], ["shared.py"])  # 소유권 침범
        res = V.verify(self.repo, "w2", ["*.py"], ["false"], fetch=False)
        self.assertFalse(res["ok"])
        self.assertEqual(res["cmds"][0]["rc"], 1)

    def test_no_changes_is_not_ok_and_worktree_is_cleaned(self):
        git(self.repo, "branch", "w3", "main")
        res = V.verify(self.repo, "w3", ["*"], ["true"], fetch=False)
        self.assertEqual((res["ok"], res["why"]), (False, "no_changes"))
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "worktree", "list"], capture_output=True,
                                        text=True).stdout.count("\n"), 1)

    def test_commands_run_in_bash(self):
        self.branch("w4", {"a.py": "A = 4\n"})
        res = V.verify(self.repo, "w4", ["a.py"], ["true | false; exit ${PIPESTATUS[0]}"], fetch=False)
        self.assertTrue(res["ok"], res)  # 2026-12-10 시범: /bin/sh 는 PIPESTATUS 를 몰라 통과한 시험을 실패로 봤다

    def test_cli_requires_allow(self):
        with self.assertRaises(SystemExit):
            V.main(["--branch", "x", "--no-fetch"])


if __name__ == "__main__":
    unittest.main()
