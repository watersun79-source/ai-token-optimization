# -*- coding: utf-8 -*-
"""claude_fire_watcher — '어느 상태를 믿을 것인가' · 장애 지문 · 발사 집계 시험. 네트워크 없음.

2026-12-07: Cloudflare KV put 한도 소진으로 허브 /4ai/state 가 낡아 claude 차례가
2시간 넘게 열리지 않았다. 로컬 4ai_status.json 을 함께 읽어 더 최신 쪽을 쓰도록
고친 뒤, 그 선택 규칙을 회귀 시험으로 고정한다.
발사 집계(fire-stats.json) · 장애 지문 · 킬 스위치 · 비밀값 부재도 함께 막는다.
"""
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parent
SOURCE = HUB / "claude_fire_watcher.py"


def load_module():
    spec = importlib.util.spec_from_file_location("cfw", SOURCE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cfw = load_module()


def hub_state(at, current="chatgpt", pid="p-hub"):
    return {"round_id": "r4-HUB", "pipeline_at": at,
            "pipeline": {"id": pid, "current": current, "progress": "0/4"}}


def local_state(at, current="claude", pid="p-local", round_id="r4-LOCAL"):
    return {"round_id": round_id, "at": at,
            "pipeline": {"id": pid, "current": current, "progress": "1/4"}}


class PickSource(unittest.TestCase):
    def test_local_newer_wins(self):
        src, chosen = cfw.pick_source(hub_state("2026-12-07T05:54:03+09:00"),
                                      local_state("2026-12-07T08:04:18+09:00"))
        self.assertEqual(src, "local")
        self.assertEqual(chosen["pipeline"]["current"], "claude")
        self.assertEqual(chosen["round_id"], "r4-LOCAL")

    def test_hub_newer_wins(self):
        src, chosen = cfw.pick_source(hub_state("2026-12-07T08:20:00+09:00", current="claude"),
                                      local_state("2026-12-07T08:04:18+09:00"))
        self.assertEqual(src, "hub")
        self.assertEqual(chosen["pipeline"]["current"], "claude")

    def test_no_local_falls_back_to_hub(self):
        src, chosen = cfw.pick_source(hub_state("2026-12-07T05:54:03+09:00"), {})
        self.assertEqual(src, "hub")
        self.assertEqual(chosen["pipeline"]["id"], "p-hub")

    def test_unreadable_hub_time_prefers_local(self):
        src, _ = cfw.pick_source({"pipeline": {"id": "p-hub", "current": "chatgpt"}},
                                 local_state("2026-12-07T08:04:18+09:00"))
        self.assertEqual(src, "local")

    def test_local_without_pipeline_is_ignored(self):
        src, chosen = cfw.pick_source(hub_state("2026-12-07T08:20:00+09:00"),
                                      {"round_id": "r4-LOCAL", "at": "2026-12-07T09:00:00+09:00"})
        self.assertEqual(src, "hub")
        self.assertEqual(chosen["pipeline"]["id"], "p-hub")


class LocalFile(unittest.TestCase):
    def test_local_pipeline_parses_status_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "4ai_status.json"
            path.write_text(json.dumps(local_state("2026-12-07T08:04:18+09:00"),
                                       ensure_ascii=False), encoding="utf-8")
            old = cfw.LOCAL_STATUS
            cfw.LOCAL_STATUS = path
            try:
                got = cfw.local_pipeline()
            finally:
                cfw.LOCAL_STATUS = old
        self.assertEqual(got["pipeline"]["current"], "claude")
        self.assertEqual(got["at"], "2026-12-07T08:04:18+09:00")

    def test_missing_file_is_empty(self):
        old = cfw.LOCAL_STATUS
        cfw.LOCAL_STATUS = Path("/nonexistent/4ai_status.json")
        try:
            self.assertEqual(cfw.local_pipeline(), {})
        finally:
            cfw.LOCAL_STATUS = old


class MirrorGuard(unittest.TestCase):
    def test_lag_bigger_than_threshold_is_stale(self):
        # 05:54(허브) vs 08:04(로컬) = 2시간 10분 → 미러 낡음 판정
        hub, loc = hub_state("2026-12-07T05:54:03+09:00"), local_state("2026-12-07T08:04:18+09:00")
        self.assertGreater((cfw.parse_iso(loc["at"]) - cfw.parse_iso(hub["pipeline_at"])).total_seconds(),
                           cfw.MIRROR_LAG_S)

    def test_fresh_mirror_not_stale(self):
        hub, loc = hub_state("2026-12-07T08:03:00+09:00"), local_state("2026-12-07T08:04:18+09:00")
        self.assertLess((cfw.parse_iso(loc["at"]) - cfw.parse_iso(hub["pipeline_at"])).total_seconds(),
                        cfw.MIRROR_LAG_S)


class FailureSignature(unittest.TestCase):
    def test_healthy_nodes_no_signature(self):
        status = {"nodes": {"h1": {"tests_ok": True, "age_s": 5, "ok": True},
                            "h2": {"tests_ok": True, "age_s": 5, "ok": True}},
                  "stale_after_s": 1200}
        self.assertEqual(cfw.failure_signature(status), [])

    def test_tests_fail_silent_not_ok(self):
        status = {"nodes": {"h1": {"tests_ok": False, "age_s": 5, "ok": True},
                            "h2": {"tests_ok": True, "age_s": 1300, "ok": False}},
                  "stale_after_s": 1200}
        self.assertEqual(cfw.failure_signature(status), ["h1:tests_fail", "h2:silent", "h2:not_ok"])

    def test_no_nodes_is_fleet_failure(self):
        self.assertEqual(cfw.failure_signature({"nodes": {}}), ["fleet:no_nodes"])


class RecordFire(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.stats = self.tmp / "fire-stats.json"
        self._old = cfw.FIRE_STATS_PATH
        cfw.FIRE_STATS_PATH = self.stats
        self.addCleanup(self._restore)

    def _restore(self):
        cfw.FIRE_STATS_PATH = self._old
        self._tmp.cleanup()

    def _load(self):
        return json.loads(self.stats.read_text(encoding="utf-8"))

    def test_first_fire_creates_file(self):
        hour = datetime.now(cfw.KST).hour
        self.assertTrue(cfw.record_fire())
        d = self._load()
        self.assertEqual(d["day"], datetime.now(cfw.KST).date().isoformat())
        self.assertEqual(d["fired"], 1)
        self.assertEqual(d["by_hour"][hour], 1)
        self.assertEqual(len(d["by_hour"]), 24)
        self.assertEqual(d["blocked"], 0)
        self.assertEqual(len(d["blocked_by_hour"]), 24)
        self.assertNotIn("prev", d)

    def test_three_fires_accumulate(self):
        hour = datetime.now(cfw.KST).hour
        for _ in range(3):
            cfw.record_fire()
        d = self._load()
        self.assertEqual(d["fired"], 3)
        self.assertEqual(d["by_hour"][hour], 3)

    def test_failed_does_not_touch_fired(self):
        for _ in range(3):
            cfw.record_fire()
        cfw.record_fire(failed=True)
        d = self._load()
        self.assertEqual(d["failed"], 1)
        self.assertEqual(d["fired"], 3)

    def test_blocked_counts_separately(self):
        hour = datetime.now(cfw.KST).hour
        for _ in range(3):
            cfw.record_fire()
        cfw.record_fire(blocked=True)
        d = self._load()
        self.assertEqual(d["blocked"], 1)
        self.assertEqual(d["blocked_by_hour"][hour], 1)
        self.assertEqual(d["fired"], 3)

    def test_new_day_moves_yesterday_to_prev(self):
        old = {"day": "2026-12-07", "fired": 24, "blocked": 5, "failed": 2,
               "by_hour": [1] * 24, "blocked_by_hour": [0] * 24,
               "prev": {"day": "2026-12-06", "fired": 3}}
        self.stats.write_text(json.dumps(old), encoding="utf-8")
        cfw.record_fire()
        d = self._load()
        self.assertEqual(d["day"], datetime.now(cfw.KST).date().isoformat())
        self.assertEqual(d["fired"], 1)
        self.assertEqual(d["blocked"], 0)
        self.assertEqual(d["failed"], 0)
        self.assertEqual(d["prev"]["day"], "2026-12-07")
        self.assertEqual(d["prev"]["fired"], 24)
        self.assertTrue({"blocked", "failed", "by_hour"} <= set(d["prev"]))

    def test_corrupt_file_recovered(self):
        self.stats.write_text("{broken", encoding="utf-8")
        cfw.record_fire()
        self.assertEqual(self._load()["fired"], 1)

    def test_atomic_write_leaves_no_tmp(self):
        cfw.record_fire()
        self.assertFalse((self.tmp / "fire-stats.json.tmp").exists())

    def test_turn_and_failure_kinds_are_counted_separately(self):
        """T630: 장애·판 깨우기 Fire 는 fired 에만 들어가고 fired_turn(파이프라인 몫)은 늘리지 않는다."""
        hour = datetime.now(cfw.KST).hour
        cfw.record_fire(kind="turn")
        cfw.record_fire(kind="turn")
        cfw.record_fire(kind="failure")
        cfw.record_fire(kind="board")
        d = self._load()
        self.assertEqual(d["fired"], 4)          # fired 는 예전처럼 전체 성공 발사
        self.assertEqual(d["fired_turn"], 2)     # turn 만 파이프라인 몫
        self.assertEqual(d["fired_by_kind"], {"turn": 2, "failure": 1, "board": 1})
        self.assertEqual(d["by_hour"][hour], 4)

    def test_failed_or_blocked_kind_does_not_raise_fired_turn(self):
        cfw.record_fire(kind="turn")
        cfw.record_fire(failed=True, kind="turn")
        cfw.record_fire(blocked=True, kind="turn")
        d = self._load()
        self.assertEqual((d["fired"], d["fired_turn"], d["failed"], d["blocked"]), (1, 1, 1, 1))

    def test_missing_kind_counts_fired_but_not_fired_turn(self):
        cfw.record_fire(kind="turn")
        cfw.record_fire()
        d = self._load()
        self.assertEqual((d["fired"], d["fired_turn"]), (2, 1))
        self.assertEqual(d["fired_by_kind"], {"turn": 1, "unknown": 1})

    def test_legacy_today_file_seeds_fired_turn_from_fired(self):
        """종류 구분이 없던 예전 파일이 오늘 것이면 이미 쏜 발사를 전부 turn 쪽에 넣어 둔다(과소 계상 방지)."""
        legacy = {"day": datetime.now(cfw.KST).date().isoformat(), "fired": 5, "blocked": 1,
                  "failed": 0, "by_hour": [0] * 24, "blocked_by_hour": [0] * 24}
        self.stats.write_text(json.dumps(legacy), encoding="utf-8")
        cfw.record_fire(kind="board")
        d = self._load()
        self.assertEqual((d["fired"], d["fired_turn"]), (6, 5))
        cfw.record_fire(kind="turn")
        self.assertEqual(self._load()["fired_turn"], 6)

    def test_new_day_resets_and_preserves_fired_turn_in_prev(self):
        cfw.record_fire(kind="turn")
        cfw.record_fire(kind="failure")
        d = self._load()
        d["day"] = "2026-12-31"
        self.stats.write_text(json.dumps(d), encoding="utf-8")
        cfw.record_fire(kind="board")
        d = self._load()
        self.assertEqual((d["fired"], d["fired_turn"], d["fired_by_kind"]), (1, 0, {"board": 1}))
        self.assertEqual((d["prev"]["fired"], d["prev"]["fired_turn"]), (2, 1))
        self.assertEqual(d["prev"]["fired_by_kind"], {"turn": 1, "failure": 1})


class Guards(unittest.TestCase):
    def test_kill_switch_stops_check_without_network(self):
        with tempfile.TemporaryDirectory() as d:
            off = Path(d) / ".claude_fire_off"
            off.touch()
            old = cfw.OFF_PATH
            cfw.OFF_PATH = off
            try:
                self.assertEqual(cfw.check_once({}), {"action": "off", "why": "kill_switch"})
            finally:
                cfw.OFF_PATH = old

    def test_turn_text_carries_slot_token_only_when_present(self):
        self.assertNotIn("FOURAI_CLAUDE_TOKEN", cfw.turn_text("r1", "1/4", {}))
        text = cfw.turn_text("r1", "1/4", {"FOURAI_CLAUDE_TOKEN": "slot-abc"})
        self.assertIn("FOURAI_CLAUDE_TOKEN=slot-abc", text)

    def test_missing_fire_env_is_reported_not_raised(self):
        old_dry = cfw.DRY
        cfw.DRY = False
        try:
            ok, detail = cfw.fire("turn", "text", {})
        finally:
            cfw.DRY = old_dry
        self.assertFalse(ok)
        self.assertEqual(detail["error"], "missing_fire_env")

    def test_ts_gap_handles_missing_value(self):
        self.assertEqual(cfw.ts_gap(None), float("inf"))
        self.assertLess(cfw.ts_gap(time.time()), 60)

    def test_source_has_no_plaintext_secrets(self):
        src = SOURCE.read_text(encoding="utf-8")
        patterns = [
            r"trig_[0-9A-Za-z]{10,}",
            r"sk-[A-Za-z0-9]{16,}",
            r"ghp_[A-Za-z0-9]{20,}",
            r"github_pat_[A-Za-z0-9_]{20,}",
            r"xox[baprs]-[A-Za-z0-9-]{10,}",
            r"hooks\.slack\.com/services/\S+",
            r"[\w.+-]+@[\w-]+\.[\w.]+",
            r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
            r"\b01[016789]-?\d{3,4}-?\d{4}\b",
        ]
        for pat in patterns:
            self.assertIsNone(re.search(pat, src), f"secret-like pattern in source: {pat}")


if __name__ == "__main__":
    sys.exit(unittest.main())


class BoardWake(unittest.TestCase):
    """2026-12-23 PR-C — relay 가 남긴 evt-inbox.jsonl 의 claude · [즉시] · todo 판 일로 한 번 깨운다."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.inbox = d / "evt-inbox.jsonl"
        self.saved = {k: getattr(cfw, k) for k in ("EVT_INBOX", "OFF_PATH", "http_json", "local_pipeline",
                                                    "fire", "record_fire", "log", "load_env", "BOARD_ON")}
        self.current = "gemini"
        self.fires = []
        self.fire_ok = True
        self.recorded = []
        cfw.EVT_INBOX = self.inbox
        cfw.OFF_PATH = d / "off-not-there"
        cfw.BOARD_ON = True
        healthy = {"nodes": {"h1": {"ok": True, "tests_ok": True, "age_s": 10},
                             "h2": {"ok": True, "tests_ok": True, "age_s": 10}}}

        def http_json(url, timeout=20):
            if url.endswith("/4ai/state"):
                return True, {"round_id": "r4-X", "pipeline_at": "2026-12-23T05:00:00+09:00",
                              "pipeline": {"id": "p1", "current": self.current, "progress": "2/4"}}
            return True, healthy
        cfw.http_json = http_json
        cfw.local_pipeline = lambda: {}
        def record_fire(**kw):
            self.recorded.append(kw)
            return True
        cfw.record_fire = record_fire
        cfw.log = lambda event: None
        cfw.load_env = lambda: {"FOURAI_CLAUDE_TOKEN": "slot-xyz"}

        def fire(kind, text, env):
            self.fires.append((kind, text))
            return self.fire_ok, {"http": 200 if self.fire_ok else 500}
        cfw.fire = fire

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(cfw, k, v)
        self.tmp.cleanup()

    def write(self, *recs):
        with open(self.inbox, "a", encoding="utf-8") as fh:
            for r in recs:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    def rec(self, bid, owner="claude", urgent=True, state="todo", title="웹훅 확인"):
        return {"id": "e-" + bid, "topic": "board", "board_id": bid, "owner": owner, "state": state,
                "urgent": urgent, "title": title}

    def test_urgent_claude_todo_fires_once_with_board_task(self):
        self.write(self.rec("T9", owner="gemini"), self.rec("T10", urgent=False), self.rec("T11", state="doing"),
                   self.rec("T12"))
        st = {}
        out = cfw.check_once(st)
        self.assertEqual(out["action"], "fired")
        self.assertEqual(out["board"], "T12")
        kind, text = self.fires[0]
        self.assertEqual(kind, "board")
        self.assertEqual(self.recorded[0].get("kind"), "board")  # T630: 판 깨우기는 fired_turn 을 늘리지 않는다
        self.assertIn("BOARD_TASK=T12", text)
        self.assertIn("FOURAI_CLAUDE_TOKEN=slot-xyz", text)
        self.assertEqual(st["board_seen"], ["T12"])
        st["last_fire_ts"] = 0                                   # 전역 최소 간격은 따로 시험한다
        out = cfw.check_once(st)
        self.assertEqual(len(self.fires), 1)                     # 같은 판 일은 다시 쏘지 않는다
        self.assertNotEqual(out["action"], "fired")

    def test_board_gap_and_reserve(self):
        self.write(self.rec("T1"), self.rec("T2"))
        st = {}
        cfw.check_once(st)
        st["last_fire_ts"] = 0
        out = cfw.check_once(st)
        self.assertEqual(len(self.fires), 1)
        self.assertTrue(out["why"].startswith("board_gap_"))     # 판 발사 사이 30분
        st["board_last_ts"] = 0
        st["count"] = cfw.DAILY_CAP - cfw.BOARD_RESERVE
        out = cfw.check_once(st)
        self.assertEqual(len(self.fires), 1)
        self.assertEqual(out["why"], "board_reserve")           # 하루 상한에서 파이프라인 몫을 남긴다

    def test_claude_turn_takes_precedence_and_switch_off(self):
        self.write(self.rec("T5"))
        self.current = "claude"
        out = cfw.check_once({})
        self.assertEqual(self.fires[0][0], "turn")
        self.assertEqual(self.recorded[0].get("kind"), "turn")     # T630: 턴 발사만 fired_turn
        self.assertNotIn("board", out)
        self.current = "gemini"
        self.fires.clear()
        cfw.BOARD_ON = False
        out = cfw.check_once({})
        self.assertEqual(self.fires, [])

    def test_failed_board_fire_gives_up_after_max_attempts(self):
        self.write(self.rec("T7"))
        self.fire_ok = False
        st = {}
        for _ in range(cfw.MAX_ATTEMPTS):
            st["last_fire_ts"] = 0
            st["board_last_ts"] = 0
            st["backoff_until"] = 0
            cfw.check_once(st)
        self.assertEqual(len(self.fires), cfw.MAX_ATTEMPTS)
        self.assertIn("T7", st["board_seen"])                   # 접고 매시 협업 예약에 맡긴다
        st.update(last_fire_ts=0, board_last_ts=0, backoff_until=0)
        cfw.check_once(st)
        self.assertEqual(len(self.fires), cfw.MAX_ATTEMPTS)

    def test_missing_inbox_and_bad_ids_are_ignored(self):
        self.assertIsNone(cfw.board_pending({}))
        self.write({"owner": "claude", "urgent": True, "state": "todo", "board_id": "../x"}, "not json")
        with open(self.inbox, "a", encoding="utf-8") as fh:
            fh.write("{broken\n")
        self.assertIsNone(cfw.board_pending({}))
