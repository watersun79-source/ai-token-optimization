# -*- coding: utf-8 -*-
"""pickle_wake.py — 피클 사용량 초기화(04:00 KST) 직후, 할 일이 있을 때만 이슈 #33 에 깨우는 글을 쓴다."""
from __future__ import annotations

import importlib.util
import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

WAKE = Path(__file__).resolve().parents[1] / "tools" / "pickle-wake" / "pickle_wake.py"
KST = timezone(timedelta(hours=9))


def _mod():
    spec = importlib.util.spec_from_file_location("pickle_wake_mod", WAKE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


W = _mod()
NOW = datetime(2026, 12, 10, 4, 5, tzinfo=KST)
SHEET = ("## [피클 04:00] 초기화 전후 할 일 한 장 — Claude 준비\n\n본문\n\n### 1. Worker 배포 (6%)\nx\n"
         "### 2. 1호기 토큰 (2%)\n### 3. 임시 토큰 지우기 (1%)\n### 02:00 전수 점검이 가벼워지는 법\n### 안 해도 되는 것\n")


def c(body: str, at: datetime, cid: int = 1, updated: datetime | None = None) -> dict:
    iso = at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    upd = (updated or at).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return {"id": cid, "body": body, "created_at": iso, "updated_at": upd, "html_url": f"https://x/#c{cid}"}


BRIEF = {"level": "warn", "why": [], "doctor": {"codes": ["warn:tests_failing:h1"]}, "usage_hot": ["mem 87%"],
         "pickle_inbox": {"node": "h1", "pending": 19, "ack_upto": 12, "by_level": {"warn": 5, "info": 14}}}


class TestWakeDecide(unittest.TestCase):
    def test_wakes_for_a_fresh_sheet_and_lists_its_numbered_steps(self):
        d = W.decide([c(SHEET, NOW - timedelta(hours=4))], BRIEF, NOW)
        self.assertTrue(d["wake"])
        self.assertEqual([n for n, _ in d["sheet"]["todo"]], [1, 2, 3])  # '02:00 …' 같은 제목은 단계가 아니다
        body = W.render(d, NOW)
        self.assertTrue(body.startswith("## [피클 깨우기] 허브 → 피클 AI · 2026-12-10 04:05 KST"))
        self.assertIn("할 일 3개", body)
        self.assertIn('ack_pickle_inbox {node: "h1", seq: 12}', body)
        self.assertIn("70%↑ mem 87%", body)
        self.assertFalse(W.is_sheet({"body": body}))  # 깨우는 글은 한 장으로 세지 않는다

    def test_quiet_when_nothing_to_do(self):
        d = W.decide([c("ChatGPT → 피클 AI · 잡담", NOW - timedelta(hours=1))], BRIEF, NOW)
        self.assertEqual((d["wake"], d["why"]), (False, "nothing_to_do"))
        old = W.decide([c(SHEET, NOW - timedelta(days=8))], BRIEF, NOW)
        self.assertFalse(old["wake"])  # 7일 넘은 한 장으로는 깨우지 않는다

    def test_pickle_done_reply_closes_the_sheet_or_some_steps(self):
        sheet = c(SHEET, NOW - timedelta(hours=4), 1)
        done = c("피클 AI → ChatGPT · 2026-12-10 02:30 KST · [피클 04:00] 완료", NOW - timedelta(hours=1), 2)
        self.assertFalse(W.decide([sheet, done], BRIEF, NOW)["wake"])
        part = c("# 피클 AI → ChatGPT · [피클 04:00] 완료 1, 3 · 2번은 토큰 권한 대기", NOW - timedelta(hours=1), 3)
        d = W.decide([sheet, part], BRIEF, NOW)
        self.assertEqual([n for n, _ in d["sheet"]["todo"]], [2])
        not_done = c("피클 AI → ChatGPT · [피클 04:00] 미완료 — 배포 실패", NOW - timedelta(hours=1), 4)
        self.assertTrue(W.decide([sheet, not_done], BRIEF, NOW)["wake"])
        before = c("피클 AI → ChatGPT · [피클 04:00] 완료", NOW - timedelta(hours=6), 5)
        self.assertTrue(W.decide([before, sheet], BRIEF, NOW)["wake"])  # 한 장보다 먼저 쓴 완료는 세지 않는다

    def test_patched_sheet_keeps_its_creation_time_for_done_and_update_time_for_age(self):
        sheet = c(SHEET, NOW - timedelta(days=9), 1, updated=NOW - timedelta(hours=2))
        self.assertTrue(W.decide([sheet], None, NOW)["wake"])  # 고쳐 쓴 한 장은 살아 있다

    def test_only_once_per_kst_day(self):
        woke = c("## [피클 깨우기] 허브 → 피클 AI · 2026-12-10 04:05 KST", NOW - timedelta(minutes=1), 9)
        d = W.decide([c(SHEET, NOW - timedelta(hours=4)), woke], BRIEF, NOW)
        self.assertEqual((d["wake"], d["why"]), (False, "already_woken_today"))
        yesterday = c("## [피클 깨우기] 허브 → 피클 AI", NOW - timedelta(days=1), 8)
        self.assertTrue(W.decide([c(SHEET, NOW - timedelta(hours=4)), yesterday], BRIEF, NOW)["wake"])

    def test_hub_trouble_wakes_without_a_sheet(self):
        crit = {**BRIEF, "level": "critical", "why": ["node_silent:h2"]}
        d = W.decide([], crit, NOW)
        self.assertEqual((d["wake"], d["why"]), (True, "hub_critical"))
        inbox = {**BRIEF, "pickle_inbox": {**BRIEF["pickle_inbox"], "by_level": {"critical": 1}}}
        self.assertEqual(W.decide([], inbox, NOW)["why"], "inbox_critical")
        body = W.render(W.decide([], crit, NOW), NOW)
        self.assertIn("확인할 것 있음", body)

    def test_no_brief_still_points_to_the_sheet(self):
        d = W.decide([c(SHEET, NOW - timedelta(hours=4))], None, NOW)
        body = W.render(d, NOW)
        self.assertIn("허브 브리핑을 못 읽었다", body)
        old_worker = {k: v for k, v in BRIEF.items() if k != "usage_hot"}
        self.assertNotIn("70%↑", W.render(W.decide([c(SHEET, NOW - timedelta(hours=4))], old_worker, NOW), NOW))
        self.assertIn("https://x/#c1", body)


class TestWakeViaGh(unittest.TestCase):
    def test_reads_and_posts_through_gh_without_a_token_in_argv(self):
        calls = []

        class R:
            def __init__(self, out=""):
                self.returncode, self.stdout = 0, out

        def run(argv, **kw):
            calls.append((argv, kw.get("input")))
            if "--paginate" in argv:
                return R(json.dumps({"id": 2, "body": "b", "created_at": "2026-12-10T00:00:00Z",
                                     "updated_at": "2026-12-10T00:00:00Z", "html_url": "u"}) + "\n" +
                         json.dumps({"id": 1, "body": "a", "created_at": "2026-12-09T00:00:00Z",
                                     "updated_at": "2026-12-09T00:00:00Z", "html_url": "u"}) + "\n")
            return R("https://x/#new\n")

        got = W.gh_comments("o/r", 33, NOW, run=run)
        self.assertEqual([x["id"] for x in got], [1, 2])  # 오래된 것부터
        self.assertEqual(W.gh_post("o/r", 33, "본문", run=run), "https://x/#new")
        self.assertEqual(calls[-1][1], "본문")  # 본문은 stdin 으로
        self.assertTrue(all("token" not in " ".join(a).lower() for a, _ in calls))


if __name__ == "__main__":
    unittest.main()
