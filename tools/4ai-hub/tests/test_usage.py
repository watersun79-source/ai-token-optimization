# -*- coding: utf-8 -*-
"""모든 AI · 서버 사용량 한 장(four_ai_hub/usage.py) — 실제 /proc · Cloudflare 를 쓰지 않는다."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401 — 실제 키 파일 · 상태 파일을 쓰지 않게 격리
from helpers import NOW  # noqa: E402
from test_ledger import RES, needs_res, store_with_ledger  # noqa: E402

from four_ai_hub import bridge  # noqa: E402
from four_ai_hub import usage as U  # noqa: E402

T0 = NOW.timestamp()
NOON = __import__("datetime").datetime(2026, 12, 9, 3, 0, tzinfo=__import__("datetime").timezone.utc).timestamp()
TOKEN = "cf" + "tok" + "-FAKE"
ACCT = "acct" + "0123"


def keyfile(path: Path, **kv) -> Path:
    path.write_text("".join(f"{k}={v}\n" for k, v in kv.items()), encoding="utf-8")
    return path


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = {}

    def fake_proc(self):
        proc = self.root / "proc"
        for pid, cmd, rss in (("11", "python3 relay_worker.py --node h1", 51200),
                              ("12", "python3 gemini_worker.py", 30720),
                              ("13", "/opt/chromium/chrome --headless", 102400),
                              ("14", "/opt/chromium/chrome --type=renderer", 51200),
                              ("15", "sshd: ubuntu", 9999),
                              ("16", "/home/u/.4ai-browser/bin/lightpanda serve --host 127.0.0.1", 30720)):
            d = proc / pid
            d.mkdir(parents=True)
            (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode())
            (d / "status").write_text(f"Name:\tx\nVmRSS:\t{rss} kB\n", encoding="utf-8")
        (proc / "self").mkdir()
        return proc


class TestServer(Tmp):
    def test_memory_disk_load_uptime_steal_and_processes(self):
        mem = self.root / "meminfo"
        mem.write_text("MemTotal: 976000 kB\nMemAvailable: 244000 kB\nSwapTotal: 2097152 kB\n"
                       "SwapFree: 1048576 kB\n", encoding="utf-8")
        up = self.root / "uptime"
        up.write_text("864000.5 100.0\n", encoding="utf-8")
        stat = self.root / "stat"
        env = {"FOURAI_MEMINFO": str(mem), "FOURAI_UPTIME": str(up), "FOURAI_PROC_ROOT": str(self.fake_proc())}
        old = os.environ.get("FOURAI_PROC_STAT")
        os.environ["FOURAI_PROC_STAT"] = str(stat)
        self.addCleanup(lambda: os.environ.__setitem__("FOURAI_PROC_STAT", old) if old is not None
                        else os.environ.pop("FOURAI_PROC_STAT", None))
        stat.write_text("cpu 100 0 100 700 0 0 0 100 0 0\n", encoding="utf-8")
        first = U.server(self.root, T0, env)
        self.assertEqual((first["mem_total_mb"], first["mem_avail_mb"], first["mem_pct"]), (953, 238, 75.0))
        self.assertEqual(first["swap_pct"], 50.0)
        self.assertEqual(first["uptime_d"], 10.0)
        self.assertIn("disk_pct", first)
        self.assertNotIn("steal_pct", first)  # 앞 표본이 없다
        self.assertEqual(first["procs_mb"], {"chromium": 150, "gemini_worker": 30, "lightpanda": 30, "relay_worker": 50})
        stat.write_text("cpu 150 0 150 800 0 0 0 200 0 0\n", encoding="utf-8")  # 300 중 steal 100
        self.assertEqual(U.server(self.root, T0 + 600, env)["steal_pct"], 33.3)

    def test_missing_files_are_left_out(self):
        env = {"FOURAI_MEMINFO": str(self.root / "no"), "FOURAI_UPTIME": str(self.root / "no"),
               "FOURAI_PROC_ROOT": str(self.root / "no")}
        out = U.server(self.root, T0, env)
        self.assertNotIn("mem_pct", out)
        self.assertNotIn("procs_mb", out)


class TestCloudflare(Tmp):
    GOOD = {"data": {"viewer": {"accounts": [{
        "workersInvocationsAdaptive": [{"sum": {"requests": 1200}}, {"sum": {"requests": 34}}],
        "kvOperationsAdaptiveGroups": [{"sum": {"requests": 5000}, "dimensions": {"actionType": "read"}},
                                       {"sum": {"requests": 321}, "dimensions": {"actionType": "write"}},
                                       {"sum": {"requests": 2}, "dimensions": {"actionType": "delete"}}]}]}}}

    def test_parse(self):
        self.assertEqual(U.parse_cf(self.GOOD), ({"requests": 1234, "kv": {"read": 5000, "write": 321,
                                                                           "delete": 2, "list": 0}}, ""))
        self.assertEqual(U.parse_cf({"errors": [{"message": "no access"}]}), (None, "cf_graphql"))
        self.assertEqual(U.parse_cf({"data": {}}), (None, "cf_shape"))
        self.assertEqual(U.parse_cf(None), (None, "cf_no_json"))

    def test_off_without_keys_then_hourly_with_cache(self):
        calls = []

        def post(token, body):
            calls.append((token, body))
            return 200, self.GOOD, ""
        self.assertIsNone(U.cf_usage(self.root, NOON, {}, post=post))
        keys = {"CF_ANALYTICS_TOKEN": TOKEN, "CF_ACCOUNT_ID": ACCT}
        first = U.cf_usage(self.root, NOON, keys, post=post)
        self.assertEqual((first["requests"], first["kv"]["write"], first["error"]), (1234, 321, ""))
        self.assertEqual(calls[0][0], TOKEN)
        self.assertEqual(calls[0][1]["variables"]["acct"], ACCT)
        self.assertTrue(calls[0][1]["variables"]["start"].endswith("T00:00:00Z"))
        U.cf_usage(self.root, NOON + 600, keys, post=post)
        self.assertEqual(len(calls), 1)  # 1시간 안에는 다시 묻지 않는다
        U.cf_usage(self.root, NOON + 3700, keys, post=post)
        self.assertEqual(len(calls), 2)
        raw = (self.root / U.CF_FILE).read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, raw)
        self.assertNotIn(ACCT, raw)

    def test_day_start_zero_is_not_kept_for_an_hour(self):
        """UTC 00:00 직후 잰 0 은 아직 쌓이기 전 값 — 10분만 믿고 다시 잰다(2026-12-17 KV 한도 장애)."""
        calls = []

        def post(token, body):
            calls.append(body)
            zero = {"data": {"viewer": {"accounts": [{"workersInvocationsAdaptive": [{"sum": {"requests": 0}}],
                                                      "kvOperationsAdaptiveGroups": []}]}}, "errors": None}
            if len(calls) == 1:
                return 200, zero, ""
            return 200, self.GOOD, ""
        keys = {"CF_ANALYTICS_TOKEN": TOKEN, "CF_ACCOUNT_ID": ACCT}
        midnight = NOON - (NOON % 86400)          # 그날 00:00 UTC
        first = U.cf_usage(self.root, midnight + 13, keys, post=post)
        self.assertEqual(first["requests"], 0)
        # 5분 뒤 — 아직은 첫 표본을 믿는다(10분 안)
        U.cf_usage(self.root, midnight + 313, keys, post=post)
        self.assertEqual(len(calls), 1)
        # 11분 뒤 — 첫 표본(0)을 붙들지 않고 다시 묻는다
        U.cf_usage(self.root, midnight + 700, keys, post=post)
        self.assertEqual(len(calls), 2)
        # 이제 값이 있으니 한 시간은 다시 묻지 않는다
        U.cf_usage(self.root, midnight + 1800, keys, post=post)
        self.assertEqual(len(calls), 2)

    def test_error_keeps_todays_numbers_and_says_why(self):
        keys = {"CF_ANALYTICS_TOKEN": TOKEN, "CF_ACCOUNT_ID": ACCT}
        U.cf_usage(self.root, NOON, keys, post=lambda t, b: (200, self.GOOD, ""))
        out = U.cf_usage(self.root, NOON + 3700, keys, post=lambda t, b: (403, None, "cf_http_403"))
        self.assertEqual((out["error"], out["requests"], out["at"]), ("cf_http_403", 1234, NOON))
        nxt = U.cf_usage(self.root, NOON + 86400, keys, post=lambda t, b: (0, None, "cf_URLError"))
        self.assertNotIn("requests", nxt)  # 어제 숫자를 오늘 것으로 싣지 않는다


@needs_res
class TestAi(Tmp):
    def setUp(self):
        super().setUp()
        self.store = store_with_ledger(self.root / "hub")

    def test_every_quota_is_listed_and_untracked_ones_have_no_numbers(self):
        from four_ai_hub import ledger as L
        led = L.open_ledger(self.store.root, self.store.repo())
        for _ in range(21):
            led.note(L.CHATGPT_BRIDGE, 200, now=T0)
        items = U.ai(self.store.root, self.store.repo(), T0, {})
        names = {i["id"] for i in items}
        limits = json.loads((RES / "quotas.json").read_text(encoding="utf-8"))["resources"]
        self.assertEqual(names, set(limits))
        chat = next(i for i in items if i["id"] == "workers_ai_gpt_oss")
        self.assertEqual((chat["used"], chat["limit"], chat["pct"], chat["who"]), (21, 30, 70, "chatgpt"))
        routine = next(i for i in items if i["id"] == "claude_routine_runs")
        self.assertTrue(routine["resets_at"].endswith("T00:00+09:00"))  # 초기화 시각은 한국시간으로
        kaggle = next(i for i in items if i["id"] == "kaggle_gpu_hours")
        self.assertFalse(kaggle["tracked"])
        self.assertNotIn("used", kaggle)  # 세지 않는 것은 0 으로 지어내지 않는다
        flags = [i["tracked"] for i in items]
        self.assertEqual(flags, sorted(flags, reverse=True))  # 잰 것이 먼저
        self.assertFalse(next(i for i in items if i["id"] == "cf_kv_writes")["tracked"])
        why = {i["id"]: i.get("why") for i in items}
        self.assertIsNone(why["workers_ai_gpt_oss"])  # 잰 것에는 까닭이 없다
        self.assertEqual(why["cf_kv_writes"], "분석 토큰 없음(USER_STEPS ⑧)")
        self.assertEqual(why["copilot_claude"], "Copilot 안 켬")
        self.assertEqual(why["kaggle_gpu_hours"], "캐글 API 가 남은 시간을 안 줌")
        self.assertTrue(all(why[i["id"]] for i in items if not i["tracked"]))  # 미측정은 모두 까닭이 있다
        self.assertIn("캐글 API", U.render_text({"ai": items}))

    def test_untracked_cloudflare_says_what_went_wrong(self):
        keys = {"CF_ANALYTICS_TOKEN": "x" * 8, "CF_ACCOUNT_ID": "y" * 8}
        bad = {"day": "x", "checked_at": T0, "error": "cf_http_403"}
        items = {i["id"]: i for i in U.ai(self.store.root, self.store.repo(), T0, keys, bad)}
        self.assertEqual(items["cf_requests"]["why"], "분석 오류 cf_http_403")
        items = {i["id"]: i for i in U.ai(self.store.root, self.store.repo(), T0, keys, None)}
        self.assertEqual(items["cf_requests"]["why"], "분석 3시간 넘게 못 받음")

    def test_cloudflare_numbers_land_in_the_ledger(self):
        cf = {"day": "x", "at": T0, "requests": 4000, "kv": {"read": 10, "write": 450, "delete": 0, "list": 0}}
        items = {i["id"]: i for i in U.ai(self.store.root, self.store.repo(), T0, {}, cf)}
        self.assertEqual((items["cf_kv_writes"]["used"], items["cf_kv_writes"]["pct"]), (450, 50))
        self.assertEqual(items["cf_requests"]["used"], 4000)
        stale = {**cf, "at": T0 - 4 * 3600}
        items = {i["id"]: i for i in U.ai(self.store.root, self.store.repo(), T0, {}, stale)}
        self.assertFalse(items["cf_kv_writes"]["tracked"])  # 3시간 넘은 분석은 믿지 않는다

    def test_snapshot_writes_usage_json_and_can_be_turned_off(self):
        snap = U.snapshot(self.store, now=T0, node="h1")
        self.assertEqual(snap["node"], "h1")
        self.assertIn("server", snap)
        self.assertEqual(json.loads((self.store.root / U.USAGE_FILE).read_text(encoding="utf-8"))["at"], snap["at"])
        self.assertIn("사용량", U.render_text(snap))
        os.environ["FOURAI_USAGE"] = "0"
        self.addCleanup(os.environ.pop, "FOURAI_USAGE", None)
        self.assertIsNone(U.snapshot(self.store, now=T0))


class TestHotAndPublish(unittest.TestCase):
    def test_hot_lists_seventy_percent_and_full_servers(self):
        items = [{"id": "a", "tracked": True, "used": 21, "limit": 30, "pct": 70},
                 {"id": "b", "tracked": True, "used": 5, "limit": 30, "pct": 17},
                 {"id": "c", "tracked": True, "used": 9, "limit": 9, "pct": 100},
                 {"id": "d", "tracked": False, "limit": 50}]
        self.assertEqual(U.hot(items, {"mem_pct": 91.2, "disk_pct": 20}),
                         ["c 9/9 (100%)", "mem 91%", "a 21/30 (70%)"])

    def test_usage_does_not_change_the_publish_fingerprint(self):
        st = {"round_id": "r1", "consensus_score": 0.5}
        self.assertEqual(bridge.state_fingerprint(st),
                         bridge.state_fingerprint({**st, "usage": {"at": "x", "ai": [{"id": "a", "used": 3}]}}))

    def test_selfupdate_ships_it(self):
        from four_ai_hub import selfupdate as SU
        self.assertIn("four_ai_hub/usage.py", SU.DEPLOY_FILES)
        self.assertIn("tests/test_usage.py", SU.DEPLOY_FILES)


if __name__ == "__main__":
    unittest.main()
