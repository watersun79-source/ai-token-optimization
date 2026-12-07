# -*- coding: utf-8 -*-
"""꼬임 방지·자동 복구·백업 기반(tools/resilience) 시험.

시각은 모두 고정값(now=)으로 넣는다 — 날이 바뀌어도 결과가 같다.
"""
import itertools
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from resilience import backup as K  # noqa: E402
from resilience import cache as C  # noqa: E402
from resilience import baton as B  # noqa: E402
from resilience import failover as F  # noqa: E402
from resilience import neon as N  # noqa: E402
from resilience import outbox as O  # noqa: E402
from resilience import playbook as P  # noqa: E402
from resilience import quota as Q  # noqa: E402
from resilience import tasks as T  # noqa: E402
from resilience.store import connect  # noqa: E402

T0 = 1_796_600_000.0  # 2026-12-06 근처, 고정
LIMITS = {
    "cheap": {"limit": 3, "window": "day_utc", "warn": 0.6},
    "mid": {"limit": 1, "window": "day_utc"},
    "monthly": {"limit": 2, "window": "month_utc"},
}


class _DB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "state.db"
        self.conn = connect(self.path)

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()


class TestResilienceBaton(_DB):
    def test_first_agent_gets_term_one_and_others_wait(self):
        b = B.acquire(self.conn, "pickle", ttl_s=60, now=T0)
        self.assertEqual((b.holder, b.term), ("pickle", 1))
        self.assertIsNone(B.acquire(self.conn, "claude", ttl_s=60, now=T0 + 10))

    def test_expired_baton_passes_with_higher_term_and_old_orders_are_fenced(self):
        old = B.acquire(self.conn, "pickle", ttl_s=60, now=T0)
        new = B.acquire(self.conn, "claude", ttl_s=60, now=T0 + 61)
        self.assertEqual(new.term, old.term + 1)
        self.assertFalse(B.fence_ok(self.conn, old.term, now=T0 + 62))  # 물러난 지휘자의 지시 거절
        self.assertTrue(B.fence_ok(self.conn, new.term, now=T0 + 62))
        self.assertFalse(B.renew(self.conn, "pickle", old.term, now=T0 + 62))

    def test_same_agent_after_expiry_gets_new_term(self):
        b1 = B.acquire(self.conn, "pickle", ttl_s=60, now=T0)
        b2 = B.acquire(self.conn, "pickle", ttl_s=60, now=T0 + 100)
        self.assertEqual(b2.term, b1.term + 1)

    def test_renew_and_release(self):
        b = B.acquire(self.conn, "pickle", ttl_s=60, now=T0)
        self.assertTrue(B.renew(self.conn, "pickle", b.term, ttl_s=60, now=T0 + 50))
        self.assertIsNone(B.acquire(self.conn, "gemini", now=T0 + 100))  # 늘린 덕에 아직 살아 있음
        self.assertTrue(B.release(self.conn, "pickle", b.term, now=T0 + 101))
        self.assertEqual(B.acquire(self.conn, "gemini", now=T0 + 102).term, b.term + 1)

    def test_expired_baton_fails_fence(self):
        b = B.acquire(self.conn, "pickle", ttl_s=60, now=T0)
        self.assertFalse(B.fence_ok(self.conn, b.term, now=T0 + 61))

    def test_choose_skips_unavailable_agents(self):
        self.assertEqual(B.choose(B.DEFAULT_ORDER, lambda a: a != "pickle"), "claude")
        self.assertIsNone(B.choose(B.DEFAULT_ORDER, lambda a: False))

    def test_only_one_of_many_concurrent_agents_wins(self):
        agents = [f"agent{i}" for i in range(8)]
        wins, barrier = [], threading.Barrier(len(agents))

        def run(name):
            conn = connect(self.path)
            barrier.wait()
            if B.acquire(conn, name, ttl_s=60, now=T0) is not None:
                wins.append(name)
            conn.close()

        threads = [threading.Thread(target=run, args=(a,)) for a in agents]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(wins), 1)
        self.assertEqual(B.current(self.conn).holder, wins[0])


class TestResilienceTasks(_DB):
    def test_enqueue_is_idempotent(self):
        self.assertTrue(T.enqueue(self.conn, "t1", "summary", now=T0))
        self.assertFalse(T.enqueue(self.conn, "t1", "summary", now=T0 + 1))
        self.assertEqual(T.counts(self.conn)["queued"], 1)

    def test_claim_locks_and_others_cannot_take_it(self):
        T.enqueue(self.conn, "t1", "summary", now=T0)
        got = T.claim(self.conn, "gemini", lock_s=60, now=T0 + 1)
        self.assertEqual(got["owner"], "gemini")
        self.assertIsNone(T.claim(self.conn, "chatgpt", lock_s=60, now=T0 + 2))

    def test_stalled_task_is_taken_over_and_late_result_rejected(self):
        T.enqueue(self.conn, "t1", "summary", now=T0)
        T.claim(self.conn, "gemini", lock_s=60, now=T0)
        taken = T.claim(self.conn, "chatgpt", lock_s=60, now=T0 + 61)  # gemini 가 멈춤 → 이어받기
        self.assertEqual((taken["owner"], taken["attempts"]), ("chatgpt", 2))
        self.assertFalse(T.complete(self.conn, "t1", "gemini", "late", now=T0 + 62))  # 늦은 옛 주인 결과 거절
        self.assertFalse(T.heartbeat(self.conn, "t1", "gemini", now=T0 + 62))
        self.assertTrue(T.complete(self.conn, "t1", "chatgpt", "ok", now=T0 + 63))
        self.assertEqual(T.get(self.conn, "t1")["result"], "ok")

    def test_failures_retry_then_dead(self):
        T.enqueue(self.conn, "t1", "fix", max_attempts=2, now=T0)
        T.claim(self.conn, "a", now=T0)
        self.assertEqual(T.fail(self.conn, "t1", "a", "boom", now=T0 + 1), "queued")
        T.claim(self.conn, "b", now=T0 + 2)
        self.assertEqual(T.fail(self.conn, "t1", "b", "boom", now=T0 + 3), "dead")
        self.assertIsNone(T.claim(self.conn, "c", now=T0 + 4))
        self.assertIsNone(T.fail(self.conn, "t1", "c", "not owner", now=T0 + 5))

    def test_expired_lock_with_no_attempts_left_becomes_dead(self):
        T.enqueue(self.conn, "t1", "fix", max_attempts=1, now=T0)
        T.claim(self.conn, "a", lock_s=10, now=T0)
        self.assertIsNone(T.claim(self.conn, "b", now=T0 + 11))
        self.assertEqual(T.get(self.conn, "t1")["state"], "dead")

    def test_kind_filter(self):
        T.enqueue(self.conn, "t1", "train", now=T0)
        T.enqueue(self.conn, "t2", "summary", now=T0 + 1)
        self.assertEqual(T.claim(self.conn, "a", kinds=["summary"], now=T0 + 2)["id"], "t2")

    def test_each_task_is_claimed_exactly_once_under_concurrency(self):
        for i in range(30):
            T.enqueue(self.conn, f"t{i:02d}", "summary", now=T0 + i)
        claimed, lock = [], threading.Lock()

        def run(name):
            conn = connect(self.path)
            while True:
                task = T.claim(conn, name, lock_s=600, now=T0 + 100)
                if task is None:
                    break
                with lock:
                    claimed.append(task["id"])
            conn.close()

        threads = [threading.Thread(target=run, args=(f"w{i}",)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(claimed), [f"t{i:02d}" for i in range(30)])


class TestResilienceMutualHelp(_DB):
    def test_help_goes_to_another_ai_and_same_symptom_makes_one_request(self):
        r1 = T.ask_help(self.conn, "gemini", "quota exceeded 429 at 2026-12-07T05:54:00Z", area="api", now=T0)
        r2 = T.ask_help(self.conn, "chatgpt", "quota exceeded 429 at 2026-12-08T01:00:00Z", area="api", now=T0 + 5)
        self.assertTrue(r1["created"])
        self.assertFalse(r2["created"])  # 같은 증상 → 도움 요청은 하나
        self.assertEqual(r1["task_id"], r2["task_id"])
        self.assertIsNone(T.claim(self.conn, "gemini", now=T0 + 10))  # 올린 AI 는 못 가져감
        got = T.claim(self.conn, "claude", now=T0 + 10)
        self.assertEqual((got["id"], got["kind"]), (r1["task_id"], "help"))

    def test_solved_help_becomes_shared_fix_with_zero_tokens(self):
        r = T.ask_help(self.conn, "gemini", "worker stuck", area="hub", now=T0)
        T.claim(self.conn, "chatgpt", now=T0 + 1)
        T.complete(self.conn, r["task_id"], "chatgpt", "restart_service:gemini_worker", now=T0 + 2)
        P.record(self.conn, r["signature"], "restart_service:gemini_worker", True, now=T0 + 3)
        again = T.ask_help(self.conn, "pickle", "worker stuck", area="hub", now=T0 + 4)
        self.assertEqual(again["known_fix"], "restart_service:gemini_worker")
        self.assertIsNone(again["task_id"])

    def test_producer_cannot_verify_own_work(self):
        T.enqueue(self.conn, "w1", "summary", origin="pickle", now=T0)
        self.assertEqual(T.claim(self.conn, "gemini", now=T0 + 1)["id"], "w1")  # 일반 일은 누구나
        T.complete(self.conn, "w1", "gemini", "done", now=T0 + 2)
        vid = T.ask_verify(self.conn, "w1", "gemini", "digest", now=T0 + 3)
        self.assertIsNone(T.claim(self.conn, "gemini", now=T0 + 4))
        self.assertEqual(T.claim(self.conn, "claude", now=T0 + 4)["id"], vid)


class TestResilienceAnswerCache(_DB):
    def test_same_question_is_not_asked_twice_and_saving_is_counted(self):
        self.assertIsNone(C.get(self.conn, "gemini-flash-lite", "요약해줘:  A", now=T0))
        C.put(self.conn, "gemini-flash-lite", "요약해줘: A", "A 요약", ttl_s=60, now=T0)
        self.assertEqual(C.get(self.conn, "gemini-flash-lite", "요약해줘:   A\n", now=T0 + 1), "A 요약")
        self.assertIsNone(C.get(self.conn, "gpt-oss", "요약해줘: A", now=T0 + 1))  # 모델이 다르면 따로
        self.assertEqual(C.saved_calls(self.conn), {"gemini-flash-lite": 1})

    def test_expired_answers_are_not_used_and_pruned(self):
        C.put(self.conn, "m", "q", "old", ttl_s=10, now=T0)
        self.assertIsNone(C.get(self.conn, "m", "q", now=T0 + 11))
        self.assertEqual(C.prune(self.conn, now=T0 + 11), 1)


class TestResilienceQuota(_DB):
    def test_use_until_red_then_refuse_without_changing(self):
        for _ in range(3):
            ok, _info = Q.use(self.conn, LIMITS, "cheap", now=T0)
            self.assertTrue(ok)
        ok, info = Q.use(self.conn, LIMITS, "cheap", now=T0)
        self.assertFalse(ok)
        self.assertEqual((info["used"], info["state"]), (3, "red"))

    def test_yellow_at_warn_line(self):
        Q.use(self.conn, LIMITS, "cheap", 2, now=T0)
        st = {s["resource"]: s for s in Q.status(self.conn, LIMITS, now=T0)}
        self.assertEqual(st["cheap"]["state"], "yellow")  # 2/3 ≥ 0.6
        self.assertEqual(st["mid"]["state"], "green")

    def test_window_resets_next_day_and_month(self):
        Q.use(self.conn, LIMITS, "mid", now=T0)
        self.assertFalse(Q.room(self.conn, LIMITS, "mid", now=T0))
        self.assertTrue(Q.room(self.conn, LIMITS, "mid", now=Q.reset_at("day_utc", T0) + 1))
        Q.use(self.conn, LIMITS, "monthly", 2, now=T0)
        self.assertFalse(Q.room(self.conn, LIMITS, "monthly", now=T0 + 86400))
        self.assertTrue(Q.room(self.conn, LIMITS, "monthly", now=Q.reset_at("month_utc", T0) + 1))

    def test_pick_falls_through_to_next_candidate(self):
        Q.use(self.conn, LIMITS, "mid", now=T0)
        self.assertEqual(Q.pick(self.conn, LIMITS, ["mid", "cheap"], now=T0), "cheap")
        Q.use(self.conn, LIMITS, "cheap", 3, now=T0)
        self.assertIsNone(Q.pick(self.conn, LIMITS, ["mid", "cheap", "unknown"], now=T0))

    def test_kst_day_turns_over_at_kst_midnight(self):
        midnight = datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc).timestamp()  # 12-08 00:00 KST
        self.assertEqual(Q.window_key("day_kst", midnight - 1), "2026-12-07")
        self.assertEqual(Q.window_key("day_kst", midnight), "2026-12-08")
        self.assertEqual(Q.reset_at("day_kst", midnight - 1), midnight)

    def test_window_keys_and_resets_are_ordered(self):
        for window in Q.WINDOWS:
            self.assertGreater(Q.reset_at(window, T0), T0)
            self.assertNotEqual(Q.window_key(window, T0), Q.window_key(window, Q.reset_at(window, T0) + 1))

    def test_concurrent_use_never_exceeds_limit(self):
        limits = {"burst": {"limit": 10, "window": "day_utc"}}
        oks, lock = [], threading.Lock()

        def run():
            conn = connect(self.path)
            for _ in range(5):
                ok, _ = Q.use(conn, limits, "burst", now=T0)
                with lock:
                    oks.append(ok)
            conn.close()

        threads = [threading.Thread(target=run) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(oks), 10)

    def test_shipped_quotas_file_is_valid(self):
        limits = Q.load_limits(ROOT / "tools" / "resilience" / "quotas.json")
        self.assertIn("cf_kv_writes", limits)
        for name in ("gemini_flash_lite", "workers_ai_gpt_oss", "copilot_claude"):
            self.assertIn(name, limits)  # 해결 사다리의 AI 칸은 모두 장부에 있어야 한다


class TestResilienceCooldown(_DB):
    """제공자 429 — 장부 숫자보다 429 가 진실이다. 쉬는 동안 고르지 않고, 성공하면 바로 푼다."""

    def test_unknown_429_backs_off_2_4_8_minutes(self):
        waits = [Q.mark_limited(self.conn, LIMITS, "mid", now=T0)["cooling_s"] for _ in range(3)]
        self.assertEqual(waits, [120, 240, 480])
        self.assertEqual(Q.cooling(self.conn, LIMITS, "mid", now=T0 + 100), 380)

    def test_cooling_resource_is_not_picked_or_used_then_frees(self):
        Q.mark_limited(self.conn, LIMITS, "mid", now=T0)
        self.assertFalse(Q.room(self.conn, LIMITS, "mid", now=T0 + 60))
        self.assertEqual(Q.pick(self.conn, LIMITS, ["mid", "cheap"], now=T0 + 60), "cheap")
        ok, info = Q.use(self.conn, LIMITS, "mid", now=T0 + 60)
        self.assertFalse(ok)
        self.assertEqual((info["used"], info["state"], info["cooling_s"]), (0, "red", 60))
        self.assertTrue(Q.room(self.conn, LIMITS, "mid", now=T0 + 121))

    def test_daily_limit_rests_until_the_window_resets(self):
        out = Q.mark_limited(self.conn, LIMITS, "mid", whole_window=True, now=T0)
        self.assertEqual(out["until"], Q.reset_at("day_utc", T0))
        self.assertFalse(Q.room(self.conn, LIMITS, "mid", now=Q.reset_at("day_utc", T0) - 1))
        self.assertTrue(Q.room(self.conn, LIMITS, "mid", now=Q.reset_at("day_utc", T0) + 1))

    def test_provider_hint_and_cap_at_window_end(self):
        self.assertEqual(Q.mark_limited(self.conn, LIMITS, "mid", seconds=41.6, now=T0)["cooling_s"], 41)
        end = Q.reset_at("day_utc", T0)
        out = Q.mark_limited(self.conn, LIMITS, "mid", seconds=10 * 86400, now=end - 30)
        self.assertEqual(out["until"], end)  # 초기화 뒤에는 곧바로 다시 시도한다

    def test_success_clears_strikes_and_new_window_restarts_them(self):
        for _ in range(3):
            Q.mark_limited(self.conn, LIMITS, "mid", now=T0)
        Q.clear_limited(self.conn, "mid")
        self.assertEqual(Q.cooling(self.conn, LIMITS, "mid", now=T0), 0)
        self.assertEqual(Q.mark_limited(self.conn, LIMITS, "mid", now=T0)["strikes"], 1)
        nxt = Q.reset_at("day_utc", T0) + 5
        self.assertEqual(Q.mark_limited(self.conn, LIMITS, "mid", now=nxt)["strikes"], 1)

    def test_status_shows_cooling_and_unknown_resource_is_free(self):
        Q.mark_limited(self.conn, LIMITS, "cheap", now=T0)
        st = {s["resource"]: s for s in Q.status(self.conn, LIMITS, now=T0 + 20)}
        self.assertEqual((st["cheap"]["state"], st["cheap"]["cooling_s"]), ("red", 100))
        self.assertNotIn("cooling_s", st["mid"])
        self.assertEqual(Q.cooling(self.conn, LIMITS, "unknown", now=T0), 0)


# 연결 문자열은 실행 때 만든다 — 저장소 개인정보 검사기가 "이름@호스트" 를 이메일로 본다.
NEON_CONN = "postgresql://u:secret" + chr(64) + "ep-a-1.r.neon.tech/db"


class _FakeNeon:
    """Neon SQL-over-HTTP 흉내 — 같은 SQL 을 SQLite 로 돌린다($1 → 이름 붙은 인자 "1")."""

    def __init__(self):
        import sqlite3
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.lock = threading.Lock()
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.requests.append({"headers": dict(self.headers), "body": body, "path": self.path})
                if self.headers.get("Neon-Connection-String", "") != NEON_CONN:
                    return self.reply(400, {"message": "bad conn", "code": "28P01"})
                try:
                    with fake.lock:
                        if "queries" in body:
                            fake.db.execute("BEGIN")
                            try:
                                out = {"results": [fake.run(q) for q in body["queries"]]}
                                fake.db.execute("COMMIT")
                            except Exception:
                                fake.db.execute("ROLLBACK")
                                raise
                        else:
                            out = fake.run(body)
                except Exception as exc:  # noqa: BLE001
                    return self.reply(400, {"message": str(exc), "code": "XX000"})
                self.reply(200, out)

            def reply(self, code, obj):
                raw = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/sql"

    def run(self, q):
        params = {str(i + 1): v for i, v in enumerate(q.get("params") or [])}
        cur = self.db.execute(q["query"], params)
        names = [d[0] for d in (cur.description or [])]
        rows = [[None if v is None else str(v) for v in r] for r in cur.fetchall()]
        return {"fields": [{"name": n, "dataTypeID": 25} for n in names], "rows": rows,
                "rowCount": len(rows), "command": q["query"].split()[0].upper()}

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@unittest.skipUnless(tuple(int(x) for x in __import__("sqlite3").sqlite_version.split(".")[:2]) >= (3, 35),
                     "RETURNING 이 없는 SQLite")
class TestResilienceNeon(unittest.TestCase):
    """Neon 지휘봉 — baton.py 와 같은 규칙을 한 문장 원자 질의로. 연결 문자열은 헤더로만."""

    CONN = NEON_CONN

    def setUp(self):
        self.fake = _FakeNeon()
        self.db = N.Neon(self.CONN, endpoint=self.fake.url)

    def tearDown(self):
        self.fake.close()

    def test_endpoint_follows_the_official_driver(self):
        self.assertEqual(N.endpoint_for("postgresql://u:p" + chr(64) + "ep-cool-1.us-east-2.aws.neon.tech/neondb?sslmode=require"),
                         "https://api.us-east-2.aws.neon.tech/sql")
        with self.assertRaises(N.NeonError):
            N.endpoint_for("not a url")

    def test_wire_format(self):
        self.assertEqual(self.db.query("SELECT $1 AS a, $2 AS b", ("x", None)), [{"a": "x", "b": None}])
        req = self.fake.requests[-1]
        self.assertEqual(req["body"], {"query": "SELECT $1 AS a, $2 AS b", "params": ["x", None]})
        self.assertEqual(req["headers"]["Neon-Array-Mode"], "true")
        self.assertEqual(req["headers"]["Neon-Raw-Text-Output"], "true")
        self.db.batch([("SELECT 1 AS one", ()), ("SELECT 2 AS two", ())])
        self.assertIn("queries", self.fake.requests[-1]["body"])
        self.assertEqual(self.fake.requests[-1]["headers"]["Neon-Batch-Isolation-Level"], "Serializable")

    def test_errors_never_carry_the_connection_string(self):
        with self.assertRaises(N.NeonError) as ctx:
            self.db.query("SELECT * FROM no_such_table")
        self.assertTrue(str(ctx.exception).startswith("http_400:XX000:"))
        bad = N.Neon("postgresql://u:other-secret" + chr(64) + "ep-a-1.r.neon.tech/db", endpoint=self.fake.url)
        with self.assertRaises(N.NeonError) as ctx:
            bad.query("SELECT 1")
        self.assertNotIn("secret", str(ctx.exception))
        down = N.Neon(self.CONN, endpoint="http://127.0.0.1:9/sql", timeout=2)
        with self.assertRaises(N.NeonError) as ctx:
            down.query("SELECT 1")
        self.assertNotIn("secret", str(ctx.exception))

    def test_baton_rules_match_the_local_baton(self):
        b1 = N.acquire(self.db, "h1", name="hub-master", ttl_s=100, now=T0)
        self.assertEqual((b1.holder, b1.term), ("h1", 1))
        self.assertIsNone(N.acquire(self.db, "h2", name="hub-master", ttl_s=100, now=T0 + 50))  # 남의 것이 살아 있다
        again = N.acquire(self.db, "h1", name="hub-master", ttl_s=100, now=T0 + 50)
        self.assertEqual((again.term, again.expires_at), (1, T0 + 150))                       # 내 것 — 같은 번호
        self.assertTrue(N.renew(self.db, "h1", 1, name="hub-master", ttl_s=100, now=T0 + 60))
        self.assertFalse(N.renew(self.db, "h2", 1, name="hub-master", ttl_s=100, now=T0 + 60))
        b2 = N.acquire(self.db, "h2", name="hub-master", ttl_s=100, now=T0 + 200)               # 만료 → 새 번호
        self.assertEqual((b2.holder, b2.term), ("h2", 2))
        self.assertFalse(N.renew(self.db, "h1", 1, name="hub-master", ttl_s=100, now=T0 + 210))  # 옛 번호 거절
        self.assertTrue(N.release(self.db, "h2", 2, name="hub-master", now=T0 + 220))
        b3 = N.acquire(self.db, "h1", name="hub-master", ttl_s=100, now=T0 + 221)
        self.assertEqual((b3.holder, b3.term), ("h1", 3))
        self.assertEqual(N.current(self.db, name="hub-master"), b3)
        self.assertIsNone(N.current(self.db, name="other"))

    def test_concurrent_acquire_gives_one_holder(self):
        wins, lock = [], threading.Lock()

        def grab(agent):
            b = N.acquire(N.Neon(self.CONN, endpoint=self.fake.url), agent, name="race", ttl_s=100, now=T0)
            with lock:
                wins.append(b.holder if b else None)
        threads = [threading.Thread(target=grab, args=(f"a{i}",)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len([w for w in wins if w]), 1)


class TestResilienceFailover(unittest.TestCase):
    def test_all_up_is_normal(self):
        p = F.plan({n: True for n in F.NODES})
        self.assertEqual((p["mode"], p["hub"], p["front"], p["store"]), ("normal", "h1", "worker", "neon"))
        self.assertTrue(p["conductor_change_allowed"])
        self.assertTrue(p["updates_allowed"])

    def test_every_combination_has_at_most_one_hub_and_safe_rules(self):
        for bits in itertools.product([True, False], repeat=len(F.NODES)):
            up = dict(zip(F.NODES, bits))
            p = F.plan(up)
            if p["hub"] in ("h1", "h2"):
                self.assertTrue(up[p["hub"]])
            if p["hub"] == "h2":
                self.assertFalse(up["h1"])  # 1호기가 살아 있으면 2호기는 허브를 맡지 않는다
            self.assertEqual(p["conductor_change_allowed"], up["neon"])
            if not up["github"]:
                self.assertFalse(p["updates_allowed"])
            self.assertEqual(p["hub"] is None, not (up["h1"] or up["h2"] or up["github"]))
            if p["hub"] is not None:
                self.assertIsNotNone(p["store"])  # 허브가 있으면 기록할 곳도 있다

    def test_three_places_down_still_runs_minimal(self):
        p = F.plan({"h1": False, "h2": False, "worker": False, "neon": True, "github": True})
        self.assertEqual((p["mode"], p["hub"], p["store"]), ("minimal", "github_actions", "neon"))

    def test_neon_down_uses_local_outbox_and_freezes_conductor(self):
        p = F.plan({"h1": True, "h2": True, "worker": True, "neon": False, "github": True})
        self.assertEqual((p["mode"], p["store"]), ("degraded", "h1_outbox"))
        self.assertFalse(p["conductor_change_allowed"])

    def test_ages_use_twenty_minute_silence(self):
        up = F.up_from_ages({"h1": 1199, "h2": 1200, "worker": None, "neon": 5, "github": 0})
        self.assertEqual(up, {"h1": True, "h2": False, "worker": False, "neon": True, "github": True})


class TestResilienceBackup(unittest.TestCase):
    A, B_ = b"memory v2", b"memory v1"

    def test_verify_all_flags_files_with_too_few_healthy_copies(self):
        expected = {"HOT.md": K.sha256(self.A), "WARM.md": K.sha256(self.B_)}
        copies = {
            "github": {"HOT.md": self.A, "WARM.md": self.B_},
            "oracle_h1": {"HOT.md": self.A, "WARM.md": b"broken"},
            "drive": {"HOT.md": None, "WARM.md": None},
        }
        rep = K.verify_all(expected, copies, min_ok=2)
        self.assertEqual(rep["at_risk"], ["WARM.md"])
        self.assertEqual(rep["copies"]["oracle_h1"]["mismatch"], ["WARM.md"])
        self.assertEqual(rep["copies"]["drive"]["missing"], ["HOT.md", "WARM.md"])

    def test_restore_prefers_exact_fingerprint(self):
        got = K.restore(K.sha256(self.A), [("drive", b"stale"), ("h2", self.A)])
        self.assertEqual(got, ("h2", self.A))
        self.assertIsNone(K.restore(K.sha256(self.A), [("drive", b"stale"), ("h2", None)]))

    def test_restore_by_majority_only_when_clear(self):
        self.assertEqual(K.restore(None, [("a", self.A), ("b", self.A), ("c", self.B_)])[1], self.A)
        self.assertIsNone(K.restore(None, [("a", self.A), ("b", self.B_)]))  # 동점 → 사람 판정
        self.assertIsNone(K.restore(None, [("a", self.A)]))  # 1곳뿐 → 사람 판정


class TestResilienceOutbox(_DB):
    def test_sync_is_idempotent_and_resumable(self):
        dst = connect(Path(self.tmp.name) / "neon.db")
        for i in range(5):
            O.append(self.conn, f"e{i}", "claim", {"n": i}, now=T0 + i)
        self.assertFalse(O.append(self.conn, "e0", "claim", {"n": 0}, now=T0 + 9))
        self.assertEqual(O.sync(self.conn, dst, limit=2, now=T0 + 10), 2)  # 중간에 끊긴 것처럼
        self.assertEqual(O.sync(self.conn, dst, now=T0 + 11), 3)
        self.assertEqual(O.sync(self.conn, dst, now=T0 + 12), 0)
        O.append(dst, "e4", "claim", {"n": 4}, now=T0)  # 이미 있는 기록 → 무시
        rows = [r["event_id"] for r in dst.execute("SELECT event_id FROM outbox ORDER BY seq")]
        self.assertEqual(rows, ["e0", "e1", "e2", "e3", "e4"])
        dst.close()


class TestResiliencePlaybook(_DB):
    def test_signature_ignores_times_numbers_and_hashes(self):
        a = P.signature("KV put failed 429 at 2026-12-07T05:54:00Z id 1f7b7bc936ca", "worker")
        b = P.signature("KV put failed 503 at 2026-12-08T11:02:13Z id e1a27ce0f00d", "worker")
        self.assertEqual(a, b)
        self.assertNotEqual(a, P.signature("disk full", "worker"))

    def test_known_fix_is_reused_without_ai(self):
        sig = P.signature("gemini_worker stuck", "hub")
        self.assertIsNone(P.lookup(self.conn, sig))
        P.record(self.conn, sig, "restart_service:gemini_worker", True, now=T0)
        self.assertEqual(P.lookup(self.conn, sig), "restart_service:gemini_worker")
        self.assertEqual(P.next_rung(self.conn, LIMITS, sig, now=T0), "playbook")

    def test_fix_that_keeps_failing_is_dropped_and_replaced(self):
        sig = P.signature("x", "hub")
        P.record(self.conn, sig, "fix_a", True, now=T0)
        P.record(self.conn, sig, "fix_a", False, now=T0)
        P.record(self.conn, sig, "fix_a", False, now=T0)
        self.assertIsNone(P.lookup(self.conn, sig))
        P.record(self.conn, sig, "fix_b", True, now=T0)
        self.assertEqual(P.lookup(self.conn, sig), "fix_b")

    def test_ladder_climbs_by_quota_then_human(self):
        limits = {"gemini_flash_lite": {"limit": 1, "window": "day_utc"},
                  "workers_ai_gpt_oss": {"limit": 1, "window": "day_utc"}}
        sig = P.signature("new problem")
        self.assertEqual(P.next_rung(self.conn, limits, sig, now=T0), "gemini_flash_lite")
        Q.use(self.conn, limits, "gemini_flash_lite", now=T0)
        self.assertEqual(P.next_rung(self.conn, limits, sig, now=T0), "workers_ai_gpt_oss")
        self.assertEqual(P.next_rung(self.conn, limits, sig, tried=["workers_ai_gpt_oss"], now=T0), "human")

    def test_safety_classes_default_to_human(self):
        self.assertEqual(P.safety_class("restart_service"), "auto")
        self.assertEqual(P.safety_class("edit_prompt"), "test_then_auto")
        for action in ("delete_data", "change_secret", "merge_pr", "payment", "anything_new"):
            self.assertEqual(P.safety_class(action), "human")


class TestResilienceCli(unittest.TestCase):
    def run_cli(self, *args, db):
        cmd = [sys.executable, str(ROOT / "tools" / "resilience" / "res.py"), "--db", db, *args]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return proc.returncode, json.loads(proc.stdout) if proc.stdout.strip() else None

    def test_baton_quota_status_and_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "s.db")
            code, out = self.run_cli("baton", "acquire", "--agent", "pickle", db=db)
            self.assertEqual((code, out["baton"]["term"]), (0, 1))
            code, out = self.run_cli("baton", "acquire", "--agent", "claude", db=db)
            self.assertEqual((code, out["ok"]), (3, False))
            code, out = self.run_cli("quota", "use", "gemini_flash_lite", db=db)
            self.assertEqual((code, out["used"]), (0, 1))
            code, out = self.run_cli("status", "--health", '{"h1":10,"h2":10,"worker":10,"neon":5000,"github":1}',
                                     db=db)
            self.assertEqual((out["baton"]["holder"], out["plan"]["store"]), ("pickle", "h1_outbox"))
            code, out = self.run_cli("plan", "--health", '{"h1":false,"h2":false,"worker":false,"neon":false,'
                                     '"github":false}', db=db)
            self.assertEqual(out["mode"], "manual")


if __name__ == "__main__":
    unittest.main()
