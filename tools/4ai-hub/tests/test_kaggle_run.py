# -*- coding: utf-8 -*-
"""캐글 실행기(four_ai_hub/kaggle_run.py) — 가짜 kaggle CLI 로. 토큰 값은 결과 · 파일에 남지 않는다."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from four_ai_hub import kaggle_run as K  # noqa: E402

T = 1_800_000_000.0
SECRET = "KGAT_" + "f" * 24
KEYS = {"KAGGLE_USERNAME": "picklebot", "KAGGLE_API_TOKEN": SECRET}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "hub"
        self.root.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        exe = self.tmp / "kaggle"
        exe.write_text("")
        self.env = {"FOURAI_KAGGLE_CLI": str(exe)}
        self.calls = []
        self.mark = False

    def runner(self, outputs):
        outputs = list(outputs)

        def run(cmd, **kw):
            self.calls.append((cmd, kw))
            rc, out = outputs.pop(0)
            if cmd[1:3] == ["kernels", "output"]:
                folder = Path(cmd[cmd.index("-p") + 1])
                (folder / "pickle-run-x.log").write_text(json.dumps(
                    [{"stream_name": "stdout", "time": 1, "data": "step 1\n"},
                     {"stream_name": "stdout", "time": 2, "data": "done 42\n"}]
                    + ([{"stream_name": "stdout", "time": 3, "data": "\n" + K.RUN_MARK + "=754\n"}] if self.mark else [])))
                (folder / "result.csv").write_text("a\n1\n")
            return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr="")
        return run


class TestCreds(Base):
    def test_new_token_old_key_and_file(self):
        self.assertTrue(K._creds(KEYS, self.home)["configured"])
        self.assertEqual(K._creds({"KAGGLE_USERNAME": "u", "KAGGLE_KEY": "k"}, self.home)["env"],
                         {"KAGGLE_USERNAME": "u", "KAGGLE_KEY": "k"})
        self.assertFalse(K._creds({}, self.home)["configured"])
        (self.home / ".kaggle").mkdir()
        (self.home / ".kaggle" / "kaggle.json").write_text(json.dumps({"username": "fileuser", "key": "x"}))
        c = K._creds({}, self.home)
        self.assertEqual((c["configured"], c["user"], c["env"]), (True, "fileuser", {}))

    def test_token_without_username_is_not_enough(self):
        self.assertFalse(K._creds({"KAGGLE_API_TOKEN": SECRET}, self.home)["configured"])


class TestRun(Base):
    def test_not_configured_and_missing_cli(self):
        self.assertEqual(K.run(self.root, {"code": "x"}, keys={}, home=self.home, environ=self.env)["error"],
                         "kaggle_not_configured")
        self.assertEqual(K.run(self.root, {"code": "x"}, keys=KEYS, home=self.home,
                               environ={"FOURAI_KAGGLE_CLI": "/nope"})["error"], "kaggle_cli_missing")

    def test_push_writes_private_script_kernel(self):
        run = self.runner([(0, "Kernel version 1 successfully pushed.")])
        out = K.run(self.root, {"code": "print(42)", "gpu": True}, keys=KEYS, home=self.home, environ=self.env,
                    runner=run, now=T)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["kernel"], f"picklebot/{out['slug']}")
        self.assertTrue(out["slug"].startswith("pickle-run-"))
        cmd, kw = self.calls[0]
        self.assertEqual(cmd[1:3], ["kernels", "push"])
        self.assertEqual(kw["env"]["KAGGLE_API_TOKEN"], SECRET)  # 토큰은 환경 변수로만 넘긴다
        meta = json.loads((self.root / "kaggle" / out["slug"] / "kernel-metadata.json").read_text())
        self.assertEqual((meta["is_private"], meta["enable_gpu"], meta["kernel_type"]), (True, True, "script"))
        body = (self.root / "kaggle" / out["slug"] / "run.py").read_text()
        self.assertEqual(body, K.PRELUDE + "print(42)")  # 돈 시간을 남기는 한 줄 + 원래 코드
        self.assertEqual(out["line_shift"], 1)
        printed = subprocess.run([sys.executable, "-c", body], capture_output=True, text=True, timeout=30)
        self.assertEqual(printed.returncode, 0, printed.stderr)
        self.assertEqual(printed.stdout.splitlines()[0], "42")
        self.assertEqual(K.run_secs(printed.stdout)[0], 0)  # 끝날 때 __PK_RUN_SECS__=0
        self.assertNotIn(SECRET, json.dumps(out))

    def test_push_failure_hides_secret_and_daily_cap(self):
        run = self.runner([(1, f"401 Unauthorized for token {SECRET}")])
        out = K.run(self.root, {"code": "print(1)"}, keys=KEYS, home=self.home, environ=self.env, runner=run, now=T)
        self.assertEqual(out["error"], "push_failed")
        self.assertNotIn(SECRET, out["detail"])
        (self.root / "kaggle").mkdir(exist_ok=True)
        (self.root / "kaggle" / "runs.json").write_text(json.dumps({"day": "2027-01-15", "n": K.RUN_DAILY_CAP}))
        self.assertEqual(K.run(self.root, {"code": "x"}, keys=KEYS, home=self.home, environ=self.env,
                               now=T)["error"], "daily_cap")

    def test_future_import_keeps_code_as_is(self):
        code = "from __future__ import annotations\nprint(1)"
        self.assertEqual(K.with_prelude(code), (code, 0))

    def test_bad_code(self):
        self.assertEqual(K.run(self.root, {"code": "  "}, keys=KEYS, home=self.home, environ=self.env)["error"],
                         "bad_code")


class TestStatus(Base):
    def test_running_then_complete_with_output_tail(self):
        run = self.runner([(0, 'picklebot/pickle-run-20270115-080000 has status "KernelWorkerStatus.RUNNING"')])
        out = K.status(self.root, {"slug": "pickle-run-20270115-080000"}, keys=KEYS, home=self.home, environ=self.env, runner=run)
        self.assertEqual((out["status"], "output_tail" in out), ("running", False))
        run = self.runner([(0, 'picklebot/pickle-run-20270115-080000 has status "complete"'), (0, "Output file downloaded")])
        out = K.status(self.root, {"slug": "picklebot/pickle-run-20270115-080000"}, keys=KEYS, home=self.home, environ=self.env,
                       runner=run)
        self.assertEqual(out["status"], "complete")
        self.assertEqual(out["output_tail"], "step 1\ndone 42\n")
        self.assertIn("result.csv", out["files"])
        self.assertNotIn("run_secs", out)  # 표시가 없으면(옛 실행 · __future__) 지어내지 않는다
        self.mark = True
        run = self.runner([(0, 'picklebot/pickle-run-20270115-080000 has status "complete"'), (0, "Output file downloaded")])
        out = K.status(self.root, {"slug": "pickle-run-20270115-080000"}, keys=KEYS, home=self.home, environ=self.env,
                       runner=run)
        self.assertEqual(out["run_secs"], 754)
        self.assertNotIn(K.RUN_MARK, out["output_tail"])  # 표시 줄은 출력에서 지운다
        self.assertIn("done 42", out["output_tail"])

    def test_bad_slug_is_refused(self):
        for slug in ("../etc", "A B", "", "someone-elses-kernel"):
            self.assertEqual(K.status(self.root, {"slug": slug}, keys=KEYS, home=self.home,
                                      environ=self.env)["error"], "bad_slug")


if __name__ == "__main__":
    unittest.main()
