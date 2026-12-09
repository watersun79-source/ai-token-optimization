# -*- coding: utf-8 -*-
"""Claude Code 상태줄 사용량(statusline/claude_usage_statusline.py) — 네트워크 · 진짜 홈 없이."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import helpers  # noqa: E402,F401

SCRIPT = HERE.parents[0] / "statusline" / "claude_usage_statusline.py"
spec = importlib.util.spec_from_file_location("claude_usage_statusline", SCRIPT)
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

NOW = 1_800_000_000.0
TOK = "agent-" + "claude-test"
PAYLOAD = {"model": {"display_name": "Opus"}, "session_id": "s1",
           "rate_limits": {"five_hour": {"used_percentage": 82.4, "resets_at": 1_800_003_600},
                           "seven_day": {"used_percentage": 31, "resets_at": 1_800_300_000}}}


class TestStatusLineUsage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.saved = {k: os.environ.get(k) for k in ("HOME", "XDG_CACHE_HOME", "FOURAI_CLAUDE_USAGE_TOKEN")}
        os.environ["HOME"] = str(self.home)
        os.environ["XDG_CACHE_HOME"] = str(self.home / "cache")
        os.environ.pop("FOURAI_CLAUDE_USAGE_TOKEN", None)
        self.addCleanup(self._restore)
        self.sent = []

    def _restore(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def run_main(self, payload, now=NOW):
        out = io.StringIO()
        real = sys.stdout
        sys.stdout = out
        try:
            S.main([], stdin=io.StringIO(json.dumps(payload)), now=now, spawner=self.sent.append)
        finally:
            sys.stdout = real
        return out.getvalue().strip()

    def test_line_shows_windows_and_no_token_means_no_send(self):
        self.assertEqual(self.run_main(PAYLOAD), "Opus · 5h 82.4% · 7d 31%")
        self.assertEqual(self.sent, [])  # 토큰이 없으면 보이기만
        self.assertEqual(self.run_main({"model": {"display_name": "Opus"}}), "Opus")  # 옛 Claude Code(rate_limits 없음)
        self.assertEqual(S.windows({"rate_limits": {"five_hour": {"used_percentage": 150}}}), {})

    def test_sends_rate_limits_once_then_throttles(self):
        (self.home / ".4ai-claude-token").write_text(TOK + "\n")
        self.run_main(PAYLOAD)
        self.assertEqual(len(self.sent), 1)
        sent = self.sent[0]
        self.assertEqual(sent["rate_limits"]["five_hour"], {"used_percentage": 82.4, "resets_at": 1_800_003_600})
        self.assertNotIn(TOK, json.dumps(sent))  # 토큰은 본문 · 상태 파일에 없다
        self.assertNotIn(TOK, (self.home / "cache" / "4ai-claude-usage.json").read_text())
        self.run_main(PAYLOAD, now=NOW + 60)
        self.assertEqual(len(self.sent), 1)  # 15분 안에는 다시 안 보낸다
        self.run_main(PAYLOAD, now=NOW + 1000)
        self.assertEqual(len(self.sent), 1)  # 15분 지나도 바뀐 게 없으면 안 보낸다
        moved = json.loads(json.dumps(PAYLOAD))
        moved["rate_limits"]["five_hour"]["used_percentage"] = 90
        self.run_main(moved, now=NOW + 1000)
        self.assertEqual(len(self.sent), 2)  # 5%p 넘게 바뀜
        reset = json.loads(json.dumps(moved))
        reset["rate_limits"]["five_hour"] = {"used_percentage": 2, "resets_at": 1_800_020_000}
        self.run_main(reset, now=NOW + 2000)
        self.assertEqual(len(self.sent), 3)  # 창이 새로 시작됨

    def test_post_uses_header_token_and_custom_user_agent(self):
        seen = {}

        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout):
            seen["url"], seen["auth"], seen["ua"] = req.full_url, req.get_header("Authorization"), req.get_header("User-agent")
            seen["body"] = json.loads(req.data)
            return Resp()

        self.assertEqual(S.post(S.body(S.windows(PAYLOAD)), TOK, opener=opener), 200)
        self.assertTrue(seen["url"].endswith("/usage/report"))
        self.assertEqual(seen["auth"], "Bearer " + TOK)
        self.assertEqual(seen["ua"], S.UA)
        self.assertEqual(seen["body"]["rate_limits"]["seven_day"]["used_percentage"], 31)

        def boom(req, timeout):
            raise OSError("down")
        self.assertEqual(S.post({}, TOK, opener=boom), 0)  # 실패해도 상태줄을 막지 않는다

    def test_runs_as_a_real_statusline_command(self):
        env = {**os.environ, "HOME": str(self.home), "XDG_CACHE_HOME": str(self.home / "cache")}
        env.pop("FOURAI_CLAUDE_USAGE_TOKEN", None)
        cp = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(PAYLOAD), capture_output=True, text=True,
                            env=env, timeout=30)
        self.assertEqual((cp.returncode, cp.stdout.strip()), (0, "Opus · 5h 82.4% · 7d 31%"))


if __name__ == "__main__":
    unittest.main()
