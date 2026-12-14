# -*- coding: utf-8 -*-
"""chatgpt · claude · gemini 슬롯 건강 — Fire 수 · gemini_worker 상태를 SSH 없이 공개 상태에서 본다(2026-12-08)."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
import gemini_worker as GW  # noqa: E402
from four_ai_hub import selfupdate as SU  # noqa: E402
from four_ai_hub import service  # noqa: E402

NOW = datetime(2026, 12, 8, 7, 0, tzinfo=timezone(timedelta(hours=9))).timestamp()
SECRET = "AIzaSy" + "X" * 20


def iso(seconds_ago):
    return datetime.fromtimestamp(NOW - seconds_ago, timezone.utc).isoformat(timespec="seconds")


class TestGeminiWorkerPublic(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def view(self, state):
        (self.root / service.GEMINI_STATE).write_text(json.dumps(state), encoding="utf-8")
        return service.gemini_worker_public(self.root, now=NOW)

    def test_states(self):
        self.assertIsNone(service.gemini_worker_public(self.root, now=NOW))
        ok = {"last_heartbeat": iso(20), "last_result": {"action": "idle", "why": "turn=claude"},
              "last_turn_at": iso(600)}
        self.assertEqual(self.view(ok)["state"], "ok")
        self.assertEqual(self.view({**ok, "last_heartbeat": iso(900)})["state"], "silent")
        cool = {**ok, "last_result": {"action": "idle", "why": "quota_cooldown"}}
        self.assertEqual(self.view(cool)["state"], "quota_cooldown")
        bad = {**ok, "last_result": {"action": "failed", "error": "http_404"}}
        self.assertEqual(self.view(bad), {"state": "failing", "error": "http_404", "last_turn_at": iso(600)})

    def test_transient_503_with_recent_success_is_not_failing(self):
        """일시 503 은 최근 성공이 있으면 ok(retrying) — 아침 카드·doctor 경고가 흔들리지 않게(2026-12-15)."""
        ok = {"last_heartbeat": iso(20), "last_result": {"action": "idle", "why": "turn=claude"},
              "last_turn_at": iso(60)}
        flaky = {**ok, "last_result": {"action": "failed", "error": "http_503"}}
        self.assertEqual(self.view(flaky), {"state": "ok", "retrying": "http_503", "last_turn_at": iso(60)})
        # 오래 성공이 없으면(15분 초과) 실패로 올린다 — 계속 막힌 것은 진짜 문제다
        stale = {**ok, "last_turn_at": iso(3600),
                 "last_result": {"action": "failed", "error": "http_503"}}
        self.assertEqual(self.view(stale)["state"], "failing")
        # 404(모델 이름·키 문제)는 일시 실패가 아니다
        real = {**ok, "last_result": {"action": "failed", "error": "http_404"}}
        self.assertEqual(self.view(real)["state"], "failing")

    def test_no_heartbeat_age_so_the_fingerprint_is_stable(self):
        a = self.view({"last_heartbeat": iso(20), "last_result": {"action": "idle"}})
        b = self.view({"last_heartbeat": iso(30), "last_result": {"action": "idle"}})
        self.assertEqual(a, b)

    def test_error_text_cannot_leak_a_key_or_url(self):
        out = self.view({"last_heartbeat": iso(20),
                         "last_result": {"action": "failed",
                                         "error": f"https://generativelanguage.googleapis.com/x?key={SECRET} boom"}})
        self.assertNotIn(SECRET, json.dumps(out))
        self.assertNotIn("/", out["error"])


class TestGeminiFailCode(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(GW.fail_code([{"model": "m", "status": 404, "error": "x"}]), "http_404")
        self.assertEqual(GW.fail_code([{"model": "m", "error": "URLError: <urlopen error timed out>"}]), "URLError")
        self.assertEqual(GW.fail_code([]), "no_model")
        self.assertNotIn(SECRET, GW.fail_code([{"error": f"key={SECRET}"}]) + "")


class TestDeploy(unittest.TestCase):
    def test_in_selfupdate_list(self):
        self.assertIn("tests/test_slot_health.py", SU.DEPLOY_FILES)


if __name__ == "__main__":
    unittest.main()
