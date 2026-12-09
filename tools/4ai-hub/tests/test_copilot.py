# -*- coding: utf-8 -*-
"""claude 칸 대체 경로(Copilot CLI) — 실제 CLI · 토큰 · /proc 를 쓰지 않는다(가짜 실행기를 꽂는다)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401 — 실제 키 파일 · 상태 파일을 쓰지 않게 격리

from adapters import copilot_adapter as CP  # noqa: E402
from adapters import relay_adapter  # noqa: E402
from four_ai_hub.schema import validate_submission  # noqa: E402

KST = timezone(timedelta(hours=9))
T0 = datetime(2026, 12, 28, 10, 0, tzinfo=KST).timestamp()
TOKEN = "github" + "_pat_" + "FAKE0123456789"
SNIPPETS = [{"src": "HOT.md:4", "text": "HOT 은 2048바이트 이하", "doc": "HOT.md"}]
GOOD = ('```json\n{"claims":[{"key":"hot.size","text":"HOT 은 2048바이트 이하다","status":"확정",'
        '"confidence":0.9,"stance":"support","evidence":[{"kind":"doc","ref":"HOT.md:4"}]}],'
        '"next_actions":["다음 회차에 다시 본다"]}\n```')


class Runner:
    def __init__(self, stdout=GOOD, rc=0, stderr="", exc=None):
        self.stdout, self.rc, self.stderr, self.exc = stdout, rc, stderr, exc
        self.calls = []

    def __call__(self, args, cwd, env, timeout):
        self.calls.append({"args": list(args), "cwd": cwd, "env": dict(env), "timeout": timeout,
                           "cwd_exists": Path(cwd).is_dir(), "cwd_files": os.listdir(cwd)})
        if self.exc:
            raise self.exc
        return subprocess.CompletedProcess(args, self.rc, self.stdout, self.stderr)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="4ai-copilot-test-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, True))
        self.keys = self.tmp / "keys.env"
        self.state = self.tmp / "copilot-state.json"
        self.mem = self.tmp / "meminfo"
        self.mem.write_text("MemTotal: 975000 kB\nMemAvailable: 600000 kB\n", encoding="utf-8")
        self.now = T0
        self.run = Runner()
        self.set_keys()
        for name in ("FOURAI_RELAY_OFF", "FOURAI_COPILOT_OFF"):
            old = os.environ.pop(name, None)
            if old is not None:
                self.addCleanup(os.environ.__setitem__, name, old)

    def set_keys(self, **extra):
        kv = {"FOURAI_COPILOT": "1", "COPILOT_GITHUB_TOKEN": TOKEN}
        kv.update(extra)
        self.keys.write_text("".join(f"{k}={v}\n" for k, v in kv.items() if v is not None), encoding="utf-8")

    def adapter(self, which=lambda name: "/usr/local/bin/" + name):
        return CP.CopilotAdapter(self.keys, state_file=self.state, clock=lambda: self.now, run=self.run,
                                 meminfo=str(self.mem), which=which)

    def saved(self):
        return json.loads(self.state.read_text(encoding="utf-8"))


class TestGate(Base):
    def test_off_unless_switched_on(self):
        self.set_keys(FOURAI_COPILOT=None)
        ad = self.adapter()
        self.assertEqual(ad.why_not(), "off")
        self.assertIsNone(ad.public())
        self.assertIsNone(ad.propose("q", "abc", SNIPPETS))
        self.assertEqual(self.run.calls, [])

    def test_install_check_round_and_kill_switch(self):
        for name in ("FOURAI_RELAY_OFF", "FOURAI_COPILOT_OFF"):
            os.environ[name] = "1"
            try:
                self.assertEqual(self.adapter().why_not(), "off")
            finally:
                os.environ.pop(name)

    def test_needs_token_or_login_and_cli(self):
        self.set_keys(COPILOT_GITHUB_TOKEN=None)
        self.assertEqual(self.adapter().why_not(), "no_token")
        self.set_keys(COPILOT_GITHUB_TOKEN=None, FOURAI_COPILOT_AUTH="login")
        self.assertIsNone(self.adapter().why_not())
        self.set_keys()
        self.assertEqual(self.adapter(which=lambda name: None).why_not(), "no_cli")
        self.set_keys(FOURAI_COPILOT_BIN=str(self.tmp / "nope"))
        self.assertEqual(self.adapter().why_not(), "no_cli")

    def test_low_memory_skips_without_counting(self):
        self.mem.write_text("MemAvailable: 150000 kB\n", encoding="utf-8")
        ad = self.adapter()
        self.assertEqual(ad.why_not(), "low_mem")
        self.assertIsNone(ad.propose("q", "abc", SNIPPETS))
        self.assertFalse(self.state.exists())


class TestPropose(Base):
    def test_fills_the_claude_turn_with_a_valid_submission(self):
        out = self.adapter().propose("HOT 크기는", "abc123", SNIPPETS, handoff={"_text": "앞 단계"})
        self.assertNotIn("error", out)
        self.assertEqual((out["agent"], out["mode"], out["model"]), ("claude", "live", "copilot:auto"))
        sub, errors, _ = validate_submission(out)
        self.assertEqual(errors, [])
        self.assertEqual(sub["model"], "copilot:auto")
        st = self.saved()
        self.assertEqual((st["day_used"], st["month_used"], st["day"], st["month"]),
                         (1, 1, "2026-12-28", "2026-12"))
        self.assertTrue(st["last"]["ok"])

    def test_no_tools_empty_folder_minimal_env(self):
        os.environ["FOURAI_TEST_OTHER_SECRET"] = "x"
        self.addCleanup(os.environ.pop, "FOURAI_TEST_OTHER_SECRET", None)
        self.adapter().propose("q", "abc", SNIPPETS)
        call = self.run.calls[0]
        args = call["args"]
        self.assertEqual(args[0], "/usr/local/bin/copilot")
        self.assertEqual(args[1], "-p")
        self.assertIn("claude", args[2])
        for flag in ("-s", "--no-ask-user", "--deny-tool=shell", "--deny-tool=write", "--deny-tool=url"):
            self.assertIn(flag, args)
        self.assertFalse(any(a.startswith("--allow") or a == "--yolo" for a in args))
        self.assertFalse(any(a.startswith("--model") for a in args))
        self.assertTrue(call["cwd_exists"])
        self.assertEqual(call["cwd_files"], [])
        self.assertFalse(Path(call["cwd"]).exists())  # 끝나면 지운다
        self.assertEqual(call["env"]["COPILOT_GITHUB_TOKEN"], TOKEN)
        self.assertEqual(call["env"]["COPILOT_AUTO_UPDATE"], "false")
        self.assertNotIn("FOURAI_TEST_OTHER_SECRET", call["env"])
        self.assertLessEqual(call["timeout"], 120)
        self.assertNotIn(TOKEN, self.state.read_text(encoding="utf-8"))

    def test_model_choice_is_passed_and_labelled(self):
        self.set_keys(FOURAI_COPILOT_MODEL="claude-haiku-4.5")
        out = self.adapter().propose("q", "abc", SNIPPETS)
        self.assertIn("--model=claude-haiku-4.5", self.run.calls[0]["args"])
        self.assertEqual(out["model"], "copilot:claude-haiku-4.5")

    def test_daily_cap_then_next_day(self):
        ad = self.adapter()
        ad.propose("q", "abc", SNIPPETS)
        self.assertEqual(ad.why_not(), "daily_cap")
        self.assertIsNone(ad.propose("q", "abc", SNIPPETS))
        self.assertEqual(len(self.run.calls), 1)
        self.now = T0 + 86400
        self.assertIsNone(ad.why_not())

    def test_two_a_day_are_spread_over_the_day(self):
        self.set_keys(FOURAI_COPILOT_DAILY="2")
        self.now = datetime(2026, 12, 28, 1, 0, tzinfo=KST).timestamp()
        ad = self.adapter()
        ad.propose("q", "abc", SNIPPETS)
        self.assertEqual(ad.why_not(), "paced")
        self.now = datetime(2026, 12, 28, 12, 30, tzinfo=KST).timestamp()
        self.assertIsNone(ad.why_not())
        ad.propose("q", "abc", SNIPPETS)
        self.assertEqual(ad.why_not(), "daily_cap")

    def test_monthly_cap(self):
        self.state.write_text(json.dumps({"month": "2026-12", "month_used": 45}), encoding="utf-8")
        self.assertEqual(self.adapter().why_not(), "monthly_cap")
        self.now = datetime(2027, 1, 1, 10, 0, tzinfo=KST).timestamp()  # UTC 로는 1월 1일 01:00
        self.assertIsNone(self.adapter().why_not())

    def test_quota_error_rests_until_kst_midnight(self):
        self.set_keys(FOURAI_COPILOT_DAILY="3")
        self.run = Runner(stdout="", rc=1, stderr=f"Error: monthly quota exceeded for {TOKEN}")
        ad = self.adapter()
        out = ad.propose("q", "abc", SNIPPETS)
        self.assertEqual(out["error"], "copilot_quota")
        self.assertEqual(ad.why_not(), "resting")
        self.now = datetime(2026, 12, 28, 23, 59, tzinfo=KST).timestamp()
        self.assertEqual(ad.why_not(), "resting")
        self.now = datetime(2026, 12, 29, 0, 1, tzinfo=KST).timestamp()
        self.assertIsNone(ad.why_not())
        raw = self.state.read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, raw)
        self.assertNotIn("monthly quota", raw)  # 원문은 남기지 않는다 — 낱말만

    def test_other_failures_rest_and_are_counted(self):
        self.set_keys(FOURAI_COPILOT_DAILY="5")
        cases = [(Runner(stdout="", rc=1, stderr="Error: not logged in"), "copilot_auth", 24 * 3600),
                 (Runner(stdout="", rc=1, stderr="error: unknown option '--no-ask-user'"), "copilot_args", 6 * 3600),
                 (Runner(stdout="", rc=2, stderr="boom"), "copilot_exit", 6 * 3600),
                 (Runner(exc=subprocess.TimeoutExpired("copilot", 120)), "copilot_timeout", 6 * 3600)]
        for i, (runner, kind, rest) in enumerate(cases):
            self.run = runner
            self.state.unlink(missing_ok=True)
            ad = self.adapter()
            out = ad.propose("q", "abc", SNIPPETS)
            self.assertEqual(out["error"], kind, i)
            st = self.saved()
            self.assertEqual(st["day_used"], 1)
            self.assertAlmostEqual(st["rest_until"], T0 + rest, delta=1)
            self.assertEqual(st["last"]["err"], kind)

    def test_answer_without_claims_is_an_error(self):
        self.run = Runner(stdout="I can't help with that.")
        ad = self.adapter()
        self.assertEqual(ad.propose("q", "abc", SNIPPETS)["error"], "copilot_no_json")
        self.assertEqual(self.saved()["last"]["err"], "copilot_no_json")
        self.assertEqual(ad.public()["last"], "copilot_no_json")

    def test_success_clears_an_old_rest(self):
        self.state.write_text(json.dumps({"rest_until": T0 - 1}), encoding="utf-8")
        out = self.adapter().propose("q", "abc", SNIPPETS)
        self.assertNotIn("error", out)
        self.assertNotIn("rest_until", self.saved())


class TestCheckAndPublic(Base):
    def test_check_uses_one_request(self):
        self.run = Runner(stdout='{"ok": true}')
        res = self.adapter().check()
        self.assertEqual(res, {"ok": True, "model": "copilot:auto"})
        self.assertEqual(self.saved()["day_used"], 1)
        self.assertEqual(self.adapter().check(), {"ok": False, "why_not": "daily_cap"})

    def test_public_is_stable_and_secret_free(self):
        ad = self.adapter()
        self.assertEqual(ad.public(), {"day_used": 0, "daily": 1, "month_used": 0, "monthly": 45,
                                       "model": "auto"})
        ad.propose("q", "abc", SNIPPETS)
        pub = ad.public()
        self.assertEqual((pub["day_used"], pub["month_used"], pub["last"]), (1, 1, "ok"))
        self.assertEqual(pub["last_at"], "2026-12-28T10:00+09:00")
        self.now += 600
        self.assertEqual(ad.public(), pub)  # 시간만 흘러서는 바뀌지 않는다(상태 지문)
        self.assertNotIn(TOKEN, json.dumps(pub))
        self.mem.write_text("MemAvailable: 1000 kB\n", encoding="utf-8")
        self.assertEqual(ad.public(), pub)  # 메모리 출렁임도 싣지 않는다
        self.set_keys(COPILOT_GITHUB_TOKEN=None)
        self.assertEqual(ad.public()["blocked"], "no_token")


class TestChain(unittest.TestCase):
    class Stub:
        def __init__(self, name, on, tag):
            self.name, self.on, self.tag = name, on, tag

        def available(self):
            return self.on

        def propose(self, question, canonical, snippets, handoff=None):
            return {"agent": self.name, "tag": self.tag}

    def test_first_available_wins(self):
        api, cop = self.Stub("claude", False, "api"), self.Stub("claude", True, "copilot")
        chain = relay_adapter.Chain(api, cop)
        self.assertEqual(chain.name, "claude")
        self.assertTrue(chain.available())
        self.assertEqual(chain.propose("q", "c", [])["tag"], "copilot")
        api.on = True
        self.assertEqual(chain.propose("q", "c", [])["tag"], "api")
        api.on = cop.on = False
        self.assertFalse(chain.available())
        self.assertIsNone(chain.propose("q", "c", []))

    def test_service_wires_copilot_into_the_claude_slot_only(self):
        from four_ai_hub import service
        ad = service._adapters()
        self.assertIsInstance(ad["claude"].native, relay_adapter.Chain)
        self.assertEqual([type(a).__name__ for a in ad["claude"].native.adapters],
                         ["AnthropicAdapter", "CopilotAdapter"])
        self.assertFalse(ad["claude"].available())  # 시험 키 파일은 비어 있다 — 예전처럼 꺼짐
        self.assertNotIsInstance(ad["chatgpt"].native, relay_adapter.Chain)


class TestDeploy(unittest.TestCase):
    def test_selfupdate_ships_the_adapter_and_its_tests(self):
        from four_ai_hub import selfupdate as SU
        self.assertIn("adapters/copilot_adapter.py", SU.DEPLOY_FILES)
        self.assertIn("tests/test_copilot.py", SU.DEPLOY_FILES)


if __name__ == "__main__":
    unittest.main()
