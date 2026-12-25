# -*- coding: utf-8 -*-
"""오라클 중계(ai_hub/relay.py) — 일 처리 · 메모 인수인계 · 상주 루프 · 지키미 · Chromium 설치. 밖으로 나가지 않는다."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from ai_hub import handoff as HO  # noqa: E402
from ai_hub import relay as R  # noqa: E402
from ai_hub.wsclient import WSClosed, WSError  # noqa: E402

T = 1_800_000_000.0
KEYS = {"FOURAI_BRIDGE_URL": "https://hub.example.dev/", "FOURAI_ORACLE_TOKEN": "tok-123"}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "hub"
        self.root.mkdir()
        self.code = Path(tmp.name) / "code"
        (self.code / "ai_hub").mkdir(parents=True)
        (self.code / "relay_worker.py").write_text("# worker\n")
        (self.code / "ai_hub" / "x.py").write_text("x = 1\n")


class TestRelayMessages(Base):
    def make(self):
        sent = []
        return R.Relay(self.root, "h1", sent.append, threaded=False), sent

    def test_browse_job_result_carries_id_and_node(self):
        rl, sent = self.make()
        with mock.patch.object(R.B, "run_browse", return_value={"ok": True, "text": "본문", "via": "fetch"}) as rb:
            rl.handle(json.dumps({"type": "job", "id": "j1", "job": "browse", "args": {"url": "https://e.com/a"}}))
        rb.assert_called_once()
        self.assertEqual(sent[0]["type"], "result")
        self.assertEqual((sent[0]["id"], sent[0]["ok"], sent[0]["node"]), ("j1", True, "h1"))
        self.assertEqual(sent[0]["result"]["text"], "본문")
        self.assertEqual(rl.last_job["host"], "e.com")  # 기록에는 주소 전체가 아니라 호스트만
        self.assertFalse(rl.busy)
        log = (self.root / R.LOG).read_text(encoding="utf-8")
        self.assertNotIn("/a", log)

    def test_kaggle_jobs_and_unknown_job(self):
        rl, sent = self.make()
        with mock.patch.object(R.K, "run", return_value={"ok": True, "slug": "s"}), \
                mock.patch.object(R.K, "status", return_value={"ok": True, "status": "running"}):
            rl.handle(json.dumps({"type": "job", "id": "a", "job": "kaggle_run", "args": {"code": "print(1)"}}))
            rl.handle(json.dumps({"type": "job", "id": "b", "job": "kaggle_status", "args": {"slug": "s"}}))
        rl.handle(json.dumps({"type": "job", "id": "c", "job": "rm_rf"}))
        self.assertEqual([m["ok"] for m in sent], [True, True, False])
        self.assertEqual(sent[2]["result"]["error"], "unknown_job:rm_rf")

    def test_busy_node_refuses_second_job(self):
        rl, sent = self.make()
        rl.busy = True
        rl.handle(json.dumps({"type": "job", "id": "j2", "job": "browse", "args": {}}))
        self.assertEqual(sent, [{"type": "result", "id": "j2", "ok": False, "error": "busy", "node": "h1"}])

    def test_job_exception_is_contained(self):
        rl, sent = self.make()
        with mock.patch.object(R.B, "run_browse", side_effect=RuntimeError("x")):
            rl.handle(json.dumps({"type": "job", "id": "j3", "job": "browse", "args": {}}))
        self.assertEqual(sent[0]["result"]["error"], "exception:RuntimeError")
        self.assertFalse(rl.busy)

    def test_memory_notes_go_to_pickle_queue_and_are_acked(self):
        rl, sent = self.make()
        rl.handle(json.dumps({"type": "memory", "notes": [
            {"id": "n1", "agent": "chatgpt", "type": "rule", "text": "앞으로 보고는  짧게"},
            {"id": "n2", "agent": "gemini", "text": ""},  # 빈 메모는 버린다
        ]}))
        items = HO.listing(self.root)["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]["kind"], items[0]["level"]), ("memory", "warn"))
        self.assertIn("[chatgpt·rule] 앞으로 보고는 짧게", items[0]["text"])
        self.assertEqual(sent, [{"type": "memory_ack", "ids": ["n1"], "node": "h1"}])
        rl.handle(json.dumps({"type": "memory", "notes": [{"id": "n1", "agent": "chatgpt", "text": "again"}]}))
        self.assertEqual(len(HO.listing(self.root)["items"]), 1)  # 같은 메모 id 는 한 항목

    def test_gh_items_go_to_inbox_acked_and_main_push_wakes_selfupdate_once(self):
        clock = [T]
        sent, spawned = [], []
        rl = R.Relay(self.root, "h1", sent.append, environ={}, clock=lambda: clock[0], threaded=False,
                     spawn=spawned.append)
        push = {"id": "g1", "delivery": "d-1", "event": "push", "repo": R.GH_SELF_REPO, "ref": "refs/heads/main",
                "after": "b" * 40, "commits": 2, "secret": "x"}
        pr = {"id": "g2", "event": "pull_request", "repo": "watersun79-source/fleet-hub", "action": "opened",
              "number": 7, "title": "  여러   칸  제목  "}
        rl.handle(json.dumps({"type": "gh", "items": [push, pr, {"no": "id"}]}))
        self.assertEqual(sent, [{"type": "gh_ack", "ids": ["g1", "g2"], "node": "h1"}])
        lines = [json.loads(x) for x in (self.root / R.GH_INBOX).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["id"] for x in lines], ["g1", "g2"])
        self.assertNotIn("secret", lines[0])          # 아는 칸만 적는다
        self.assertEqual(lines[1]["title"], "여러 칸 제목")
        self.assertEqual(len(spawned), 1)              # 이 저장소 main push → 깨우기 한 번
        self.assertIn("selfupdate", spawned[0][-1])
        self.assertIn("git pull --ff-only", spawned[0][-1])
        clock[0] = T + 60
        rl.handle(json.dumps({"type": "gh", "items": [{**push, "id": "g3"}]}))
        self.assertEqual(len(spawned), 1)              # 5분 안 두 번째는 건너뜀(크론이 백업)
        clock[0] = T + R.GH_WAKE_MIN_S + 1
        rl.handle(json.dumps({"type": "gh", "items": [{**push, "id": "g4"}]}))
        self.assertEqual(len(spawned), 2)
        log = (self.root / R.LOG).read_text(encoding="utf-8")
        self.assertIn('"event": "gh_wake"', log)
        self.assertIn('"skip": "recent"', log)

    def test_gh_other_repo_branch_or_delete_does_not_wake(self):
        spawned = []
        rl = R.Relay(self.root, "h1", lambda m: None, environ={}, threaded=False, spawn=spawned.append)
        rl.handle(json.dumps({"type": "gh", "items": [
            {"id": "a", "event": "push", "repo": "watersun79-source/fleet-hub", "ref": "refs/heads/main"},
            {"id": "b", "event": "push", "repo": R.GH_SELF_REPO, "ref": "refs/heads/feature"},
            {"id": "c", "event": "push", "repo": R.GH_SELF_REPO, "ref": "refs/heads/main", "deleted": True},
            {"id": "d", "event": "pull_request", "repo": R.GH_SELF_REPO, "ref": "refs/heads/main", "merged": True}]}))
        self.assertEqual(spawned, [])

    def test_gh_wake_can_be_turned_off_and_spawn_errors_are_contained(self):
        push = {"id": "g1", "event": "push", "repo": R.GH_SELF_REPO, "ref": "refs/heads/main"}
        spawned = []
        rl = R.Relay(self.root, "h1", lambda m: None, environ={"FOURAI_GH_WAKE": "0"}, threaded=False,
                     spawn=spawned.append)
        rl.handle(json.dumps({"type": "gh", "items": [push]}))
        self.assertEqual(spawned, [])

        def boom(cmd):
            raise OSError("no sh")
        sent = []
        rl2 = R.Relay(self.root, "h1", sent.append, environ={}, clock=lambda: T + 9999, threaded=False, spawn=boom)
        rl2.handle(json.dumps({"type": "gh", "items": [{**push, "id": "g2"}]}))
        self.assertEqual(sent[0]["ids"], ["g2"])     # 깨우기가 실패해도 ack 는 간다
        self.assertIn('"error": "OSError"', (self.root / R.LOG).read_text(encoding="utf-8"))

    def test_gh_caps_and_wake_command_uses_config_repo(self):
        self.assertIn("gh", R.caps({}))
        self.assertNotIn("gh", R.caps({"FOURAI_GH": "0"}))
        (self.root / "config.json").write_text(json.dumps({"repo": "/srv/repo copy"}), encoding="utf-8")
        cmd = R.wake_command(self.root, {})
        self.assertEqual(cmd[:2], ["/bin/sh", "-c"])
        self.assertIn("cd '/srv/repo copy' &&", cmd[2])  # 경로는 따옴표로 감싼다
        self.assertIn("timeout 900", cmd[2])

    def test_evt_board_items_inbox_ack_and_pickle_handoff(self):
        sent = []
        rl = R.Relay(self.root, "h1", sent.append, environ={}, threaded=False, spawn=lambda c: None)
        rl.handle(json.dumps({"type": "evt", "items": [
            {"id": "e1", "topic": "board", "data": {"board_id": "T9", "owner": "pickle", "state": "todo",
                                                     "urgent": True, "title": "  장보기   목록 정리 "}},
            {"id": "e2", "topic": "board", "data": {"board_id": "T10", "owner": "claude", "state": "todo",
                                                     "urgent": False, "title": "코드 확인"}},
            {"id": "e3", "topic": "nope", "data": {}},
            {"no": "id"}]}))
        self.assertEqual(sent, [{"type": "evt_ack", "ids": ["e1", "e2"], "node": "h1"}])
        lines = [json.loads(x) for x in (self.root / R.EVT_INBOX).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(x["board_id"], x["owner"], x["urgent"]) for x in lines],
                         [("T9", "pickle", True), ("T10", "claude", False)])
        self.assertEqual(lines[0]["title"], "장보기 목록 정리")
        items = HO.listing(self.root)["items"]
        self.assertEqual(len(items), 1)                     # claude 일은 인수인계 큐에 넣지 않는다
        self.assertEqual((items[0]["kind"], items[0]["level"]), ("board", "warn"))
        self.assertIn("[판 T9 · 즉시] 장보기 목록 정리", items[0]["text"])
        rl.handle(json.dumps({"type": "evt", "items": [{"id": "e4", "topic": "board",
                                                        "data": {"board_id": "T9", "owner": "pickle"}}]}))
        self.assertEqual(len(HO.listing(self.root)["items"]), 1)   # 같은 판 항목은 한 항목

    def test_evt_gemini_item_wakes_solo(self):
        clock = [T]
        rl = R.Relay(self.root, "h1", lambda m: None, environ={}, clock=lambda: clock[0], threaded=False,
                     spawn=lambda c: None)
        rl.handle(json.dumps({"type": "evt", "items": [{"id": "e9", "topic": "board",
                                                        "data": {"board_id": "T11", "owner": "gemini", "state": "todo"}}]}))
        from ai_hub import board as BD
        self.assertEqual(BD._read_mark(self.root).get("solo_gemini_wake"), T)
        self.assertEqual(HO.listing(self.root)["items"], [])            # gemini 일은 인수인계 큐에 넣지 않는다
        self.assertIn('"gemini_wake": 1', (self.root / R.LOG).read_text(encoding="utf-8"))

    def test_evt_chatgpt_item_wakes_solo(self):
        # T17 — owner=chatgpt 판 일도 solo.wake 로 다음 회차(gpt-oss 브리지 · chatgpt_tick)가 10분 간격을 건너뛴다
        rl = R.Relay(self.root, "h1", lambda m: None, environ={}, clock=lambda: T, threaded=False,
                     spawn=lambda c: None)
        rl.handle(json.dumps({"type": "evt", "items": [{"id": "e10", "topic": "board",
                                                        "data": {"board_id": "T12", "owner": "chatgpt", "state": "todo"}}]}))
        from ai_hub import board as BD
        self.assertEqual(BD._read_mark(self.root).get("solo_chatgpt_wake"), T)
        self.assertIsNone(BD._read_mark(self.root).get("solo_gemini_wake"))
        self.assertEqual(HO.listing(self.root)["items"], [])            # chatgpt 일은 인수인계 큐에 넣지 않는다
        self.assertIn('"chatgpt_wake": 1', (self.root / R.LOG).read_text(encoding="utf-8"))

    def test_evt_caps_toggle(self):
        self.assertIn("evt:board", R.caps({}))
        self.assertNotIn("evt:board", R.caps({"FOURAI_EVT": "0"}))

    def test_noise_is_ignored_but_counts_as_alive(self):
        clock = [T]
        rl = R.Relay(self.root, "h1", lambda m: None, clock=lambda: clock[0], threaded=False)
        clock[0] = T + 50
        for raw in ("pong", "{bad json", json.dumps([1, 2])):
            rl.handle(raw)
        self.assertEqual(rl.last_rx, T + 50)
        clock[0] = T + 99
        rl.handle(None)  # 받기 시한은 살았다는 표시가 아니다
        self.assertEqual(rl.last_rx, T + 50)

    def test_hello_lists_caps(self):
        rl, _ = self.make()
        h = rl.hello()
        self.assertEqual((h["type"], h["node"]), ("hello", "h1"))
        self.assertIn("fetch", h["caps"])
        self.assertNotIn("render", h["caps"])  # 시험 환경은 FOURAI_BROWSER=0


class FakeWS:
    def __init__(self, script):
        self.script = list(script)
        self.sent = []
        self.closed = False

    def send_text(self, text):
        self.sent.append(text)

    def recv(self, timeout=None):
        if not self.script:
            raise WSClosed("closed 1001 going away")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self, *a):
        self.closed = True


class TestServe(Base):
    def test_no_bridge_exits(self):
        self.assertEqual(R.serve(self.root, self.code, "h1", keys={}), 2)

    def test_wss_url_from_bridge(self):
        self.assertEqual(R.bridge(KEYS), ("wss://hub.example.dev/relay/connect", "tok-123"))
        self.assertEqual(R.bridge({"FOURAI_BRIDGE_URL": "http://x", "FOURAI_ORACLE_TOKEN": "t"}), ("", ""))

    def test_not_deployed_backs_off_hard(self):
        waits = []

        def connect(url, headers=None, timeout=None):
            raise WSError("handshake: http 404", status=404)
        R.serve(self.root, self.code, "h1", keys=KEYS, connect=connect, sleep=waits.append, max_loops=2)
        self.assertEqual(sum(waits), 2 * R.BACKOFF_HARD_S)
        self.assertLessEqual(max(waits), R.NAP_S)
        st = json.loads((self.root / R.STATE).read_text())
        self.assertFalse(st["connected"])
        self.assertIn("404", st["last_error"])

    def test_long_backoff_keeps_heartbeat_so_watch_does_not_restart(self):
        clock = [T]
        verdicts = []
        (self.root / R.LOCK).write_text(str(os.getpid()))

        def connect(url, headers=None, timeout=None):
            raise WSError("handshake: http 404", status=404)

        def sleep(s):
            clock[0] += s
            with mock.patch.object(R, "lock_held", return_value=True):
                verdicts.append(R.check(self.root, self.code, now=clock[0], environ={"FOURAI_RELAY": "1"},
                                        keys=KEYS)["verdict"])
        R.serve(self.root, self.code, "h1", keys=KEYS, connect=connect, clock=lambda: clock[0], sleep=sleep,
                max_loops=1)
        self.assertEqual(clock[0] - T, R.BACKOFF_HARD_S)
        self.assertEqual(set(verdicts), {"ok"})   # 900초 쉬는 내내 'hung' 이 한 번도 없다

    def test_reloads_during_backoff_when_code_changes(self):
        calls = []

        def connect(url, headers=None, timeout=None):
            raise WSError("handshake: http 404", status=404)

        def sleep(s):
            if not calls:
                (self.code / "ai_hub" / "x.py").write_text("x = 3\n")
                old = time.time() - 2 * R.RELOAD_SETTLE_S
                for f in (self.code / "ai_hub" / "x.py", self.code / "relay_worker.py"):
                    os.utime(f, (old, old))
        out = R.serve(self.root, self.code, "h1", keys=KEYS, connect=connect, sleep=sleep, max_loops=3,
                      execv=lambda *a: calls.append(a))
        self.assertEqual(out, 0)
        self.assertEqual(len(calls), 1)
        self.assertIn('"event": "reload"', (self.root / R.LOG).read_text())

    def test_network_errors_back_off_exponentially(self):
        waits = []

        def connect(url, headers=None, timeout=None):
            raise ConnectionRefusedError()
        R.serve(self.root, self.code, "h1", keys=KEYS, connect=connect, sleep=waits.append, max_loops=4)
        self.assertEqual(sum(waits), 5 + 10 + 20 + 40)
        self.assertLessEqual(max(waits), R.NAP_S)

    def test_connect_hello_job_and_reconnect(self):
        seen = {}
        ws = FakeWS([None, json.dumps({"type": "job", "id": "j9", "job": "browse", "args": {"url": "https://e.com"}})])

        def connect(url, headers=None, timeout=None):
            seen.update(url=url, headers=headers)
            return ws
        real = R.Relay
        with mock.patch.object(R.B, "run_browse", return_value={"ok": True, "text": "t"}), \
                mock.patch.object(R, "Relay", side_effect=lambda *a, **k: real(*a, **{**k, "threaded": False})):
            R.serve(self.root, self.code, "h2", keys=KEYS, connect=connect, sleep=lambda s: None, max_loops=1)
        self.assertEqual(seen["url"], "wss://hub.example.dev/relay/connect?node=h2")
        self.assertEqual(seen["headers"], {"Authorization": "Bearer tok-123"})
        hello = json.loads(ws.sent[0])
        self.assertEqual((hello["type"], hello["node"]), ("hello", "h2"))
        result = json.loads(ws.sent[1])
        self.assertEqual((result["type"], result["id"], result["ok"]), ("result", "j9", True))
        log = (self.root / R.LOG).read_text()
        self.assertIn('"event": "connected"', log)
        self.assertIn('"event": "disconnected"', log)
        self.assertNotIn("tok-123", log + (self.root / R.STATE).read_text())  # 토큰은 기록에 남지 않는다

    def test_silent_connection_is_dropped_and_pinged(self):
        clock = [T]

        class Quiet(FakeWS):
            def recv(self, timeout=None):
                clock[0] += 30
                return None
        ws = Quiet([])
        R.serve(self.root, self.code, "h1", keys=KEYS, connect=lambda *a, **k: ws, clock=lambda: clock[0],
                sleep=lambda s: None, max_loops=1)
        self.assertIn("ping", ws.sent)
        self.assertIn("silent", (self.root / R.LOG).read_text())

    def test_reloads_itself_when_code_changes_and_settles(self):
        clock = [T]
        calls = []

        class Idle(FakeWS):
            def recv(inner, timeout=None):
                clock[0] += 31
                if clock[0] > T + 100 and not calls and "changed" not in inner.sent:
                    (self.code / "ai_hub" / "x.py").write_text("x = 2\n")
                    inner.sent.append("changed")
                return "pong"
        ws = Idle([])
        out = R.serve(self.root, self.code, "h1", keys=KEYS, connect=lambda *a, **k: ws, clock=lambda: clock[0],
                      sleep=lambda s: None, max_loops=1, execv=lambda *a: calls.append(a))
        self.assertEqual(out, 0)
        self.assertTrue(ws.closed)
        self.assertEqual(calls[0][1][-2:], ["--node", "h1"])
        self.assertIn("relay_worker.py", calls[0][1][2])


class TestCapsRefresh(Base):
    def test_new_kaggle_keys_are_announced_without_reconnect(self):
        clock = [T]
        state = {"caps": ["fetch", "memory"]}

        class Idle(FakeWS):
            def recv(inner, timeout=None):
                clock[0] += 31
                if clock[0] > T + 100:
                    state["caps"] = ["fetch", "memory", "kaggle"]  # 키 파일에 캐글 토큰이 들어왔다
                if clock[0] > T + 400:
                    raise WSClosed("done")
                return "pong"
        ws = Idle([])
        with mock.patch.object(R, "caps", side_effect=lambda env=None: list(state["caps"])):
            R.serve(self.root, self.code, "h1", keys=KEYS, connect=lambda *a, **k: ws, clock=lambda: clock[0],
                    sleep=lambda s: None, max_loops=1)
        hellos = [json.loads(m) for m in ws.sent if m.startswith("{") and '"hello"' in m]
        self.assertEqual([h["caps"] for h in hellos], [["fetch", "memory"], ["fetch", "memory", "kaggle"]])
        self.assertIn('"event": "caps"', (self.root / R.LOG).read_text())


class TestSelftest(Base):
    env = {"FOURAI_RELAY": "1", "FOURAI_RELAY_SELFTEST": "1", "FOURAI_BROWSER_PYTHON": sys.executable,
           "FOURAI_LIGHTPANDA": "0"}

    def run_once(self, now, slow=False, browse=None, kstatus=None, krun=None, ready=True):
        return R.selftest(self.root, now=now, environ=self.env, slow=slow,
                          browse=browse or (lambda a, environ=None: {"ok": True, "via": "chromium",
                                                                     "title": "Example Domain", "text": "x"}),
                          kaggle_run=krun or (lambda root, a, environ=None: {"ok": True, "slug": "pickle-run-1"}),
                          kaggle_status=kstatus or (lambda root, a, environ=None: {"ok": True, "status": "running"}),
                          kaggle_ready=ready)

    def test_render_and_kaggle_run_when_due_then_publish(self):
        seen = {}

        def krun(root, a, environ=None):
            seen["args"] = a
            return {"ok": True, "slug": "pickle-run-20261209-000000"}
        self.assertEqual(self.run_once(T, krun=krun), {"render": "ok", "kaggle": "started"})
        self.assertEqual(seen["args"], {"code": R.SELFTEST_CODE, "internet": False})  # 전화 인증 없이 도는 커널
        pub = R.selftest_public(self.root)
        self.assertTrue(pub["render"]["ok"])
        self.assertTrue(pub["kaggle"]["pending"])
        # 아직 도는 중 — 다음 회차에 상태만 본다
        self.assertEqual(self.run_once(T + 600), {"kaggle": "pending"})
        done = lambda root, a, environ=None: {"ok": True, "status": "complete", "output_tail": "42\n"}  # noqa: E731
        self.assertEqual(self.run_once(T + 1200, kstatus=done), {"kaggle": "ok"})
        pub = R.selftest_public(self.root)
        self.assertEqual((pub["kaggle"]["ok"], pub["kaggle"]["secs"]), (True, 1200))
        self.assertNotIn("pending", pub["kaggle"])
        # 때가 아니면 아무것도 하지 않는다(6시간 · 24시간)
        self.assertEqual(self.run_once(T + 3600), {"action": "none"})
        self.assertEqual(self.run_once(T + R.SELFTEST_RENDER_EVERY_S + 1), {"render": "ok"})

    def test_slow_mode_stretches_render_to_daily_but_kaggle_still_runs(self):
        # 처음(기록 없음)은 느림 모드여도 한다 — 게시하는 1호기가 늘 느려도 결과가 보이게
        self.assertEqual(self.run_once(T, slow=True), {"render": "ok", "kaggle": "started"})
        done = lambda root, a, environ=None: {"ok": True, "status": "complete", "output_tail": "42"}  # noqa: E731
        self.assertEqual(self.run_once(T + 1800, slow=True, kstatus=done), {"kaggle": "ok"})
        self.assertEqual(self.run_once(T + R.SELFTEST_RENDER_EVERY_S + 1, slow=True), {"render": "deferred_slow"})
        self.assertEqual(self.run_once(T + R.SELFTEST_RENDER_SLOW_EVERY_S + 1, slow=True)["render"], "ok")

    def test_failures_are_recorded(self):
        bad = lambda a, environ=None: {"ok": False, "error": "chromium:Page.goto: Timeout 15000ms exceeded."}  # noqa: E731
        fail = lambda root, a, environ=None: {"ok": False, "error": "kaggle_not_configured"}  # noqa: E731
        self.assertEqual(self.run_once(T, browse=bad, krun=fail), {"render": "fail", "kaggle": "fail"})
        pub = R.selftest_public(self.root)
        self.assertFalse(pub["render"]["ok"])
        self.assertIn("Timeout", pub["render"]["error"])
        self.assertEqual(pub["kaggle"]["error"], "kaggle_not_configured")

    def test_kaggle_without_keys_and_stuck_kernel(self):
        self.assertEqual(self.run_once(T, ready=False)["kaggle"], "not_configured")
        # 피클이 키를 넣으면 다음 회차에 바로 시작한다(기다리지 않음)
        self.assertEqual(self.run_once(T + 600)["kaggle"], "started")
        self.assertEqual(self.run_once(T + 1200)["kaggle"], "pending")
        self.assertEqual(self.run_once(T + 600 + R.SELFTEST_KAGGLE_WAIT_S + 1)["kaggle"], "fail")
        self.assertEqual(R.selftest_public(self.root)["kaggle"]["error"], "timeout")

    def test_disabled_in_tests_and_published_through_public(self):
        self.assertEqual(R.selftest(self.root, environ={"FOURAI_RELAY": "1", "FOURAI_RELAY_SELFTEST": "0"}),
                         {"action": "disabled"})
        self.run_once(T)
        R._write(self.root / R.STATE, {"node": "h2", "connected": True})
        self.assertTrue(R.public(self.root)["selftest"]["render"]["ok"])

    def test_new_lightpanda_is_tested_at_once_even_in_slow_mode_then_on_schedule(self):
        venv = self.root / "venv"
        (venv / "bin").mkdir(parents=True)
        lp = venv / "bin" / "lightpanda"
        lp.write_text("#!/bin/sh\n")
        lp.chmod(0o755)
        self.env = {**self.env, "FOURAI_LIGHTPANDA": "1", "FOURAI_BROWSER_VENV": str(venv)}
        old = {"render": {"at": R._now_iso(T - 600), "ok": True, "ms": 9000}, "kaggle": {"at": R._now_iso(T - 600)}}
        R._write(self.root / R.SELFTEST, old)
        lp_res = lambda a, environ=None: {"ok": True, "via": "lightpanda", "title": "Example Domain",  # noqa: E731
                                          "text": "x", "peak_mb": 26}
        self.assertEqual(self.run_once(T, slow=True, browse=lp_res), {"render": "ok"})
        pub = R.selftest_public(self.root)["render"]
        self.assertEqual((pub["ok"], pub["via"], pub["peak_mb"]), (True, "lightpanda", 26))
        self.assertNotIn("lp", pub)
        # 한 번 시험했으면 원래 주기(느림 모드 24시간)로
        self.assertEqual(self.run_once(T + 7 * 3600, slow=True, browse=lp_res), {"render": "deferred_slow"})

    def test_chromium_fallback_is_still_ok_and_noted(self):
        res = lambda a, environ=None: {"ok": True, "via": "chromium", "title": "Example Domain", "text": "x",  # noqa: E731
                                       "fallback": "lightpanda:error:lightpanda_start:1:"}
        self.assertEqual(self.run_once(T, browse=res)["render"], "ok")
        self.assertEqual(R.selftest_public(self.root)["render"]["fallback"], "lightpanda:error:lightpanda_start:1:")


class TestWatch(Base):
    env = {"FOURAI_RELAY": "1", "FOURAI_BROWSER_INSTALL": "0", "FOURAI_BROWSER": "0"}

    def test_disabled_and_no_bridge(self):
        self.assertEqual(R.check(self.root, self.code, environ={"FOURAI_RELAY": "0"}, keys=KEYS)["verdict"],
                         "disabled")
        self.assertEqual(R.check(self.root, self.code, environ=self.env, keys={})["verdict"], "no_bridge")

    def test_dead_worker_is_started_detached_with_cooldown(self):
        spawned = []

        def spawn(cmd, **kw):
            spawned.append((cmd, kw))
        out = R.ensure(self.root, self.code, node="h2", now=T, environ=self.env, keys=KEYS, spawn=spawn)
        self.assertEqual((out["action"], out["verdict"]), ("restarted", "dead"))
        cmd, kw = spawned[0]
        self.assertEqual(cmd[-2:], ["--node", "h2"])
        self.assertTrue(kw["start_new_session"])
        self.assertEqual(kw["env"]["FOURAI_NODE"], "h2")
        again = R.ensure(self.root, self.code, node="h2", now=T + 60, environ=self.env, keys=KEYS, spawn=spawn)
        self.assertEqual(again["action"], "cooldown")
        self.assertEqual(len(spawned), 1)

    def test_live_worker_ok_then_hung_then_stale(self):
        import fcntl
        fh = open(self.root / R.LOCK, "w")
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.addCleanup(fh.close)
        code = R.code_fingerprint(self.code)
        R._write(self.root / R.STATE, {"last_heartbeat": R._now_iso(T), "code": code, "connected": True})
        self.assertEqual(R.check(self.root, self.code, now=T + 30, environ=self.env, keys=KEYS),
                         {"verdict": "ok", "connected": True})
        self.assertEqual(R.check(self.root, self.code, now=T + R.HUNG_S + 1, environ=self.env, keys=KEYS)["verdict"],
                         "hung")
        R._write(self.root / R.STATE, {"last_heartbeat": R._now_iso(time.time()), "code": "old"})
        future = time.time() + R.STALE_GRACE_S + 5
        R._write(self.root / R.STATE, {"last_heartbeat": R._now_iso(future), "code": "old"})
        self.assertEqual(R.check(self.root, self.code, now=future, environ=self.env, keys=KEYS)["verdict"], "stale")

    def test_watch_never_raises(self):
        with mock.patch.object(R, "check", side_effect=RuntimeError("x")):
            self.assertEqual(R.ensure(self.root, self.code, environ=self.env, keys=KEYS),
                             {"action": "error", "error": "RuntimeError"})


class TestBrowserInstall(Base):
    env = {"FOURAI_BROWSER": "0", "FOURAI_BROWSER_INSTALL": "1"}

    def test_install_spawns_once_a_day(self):
        (self.code / "browser_install.sh").write_text("#!/bin/bash\n")
        spawned = []
        out = R.ensure_browser(self.root, self.code, now=T, environ=self.env, spawn=lambda c, **k: spawned.append(c),
                               disk_free_mb=lambda: 5000)
        self.assertEqual(out, "install_started")
        self.assertIn("flock", spawned[0])
        self.assertEqual(spawned[0][-1], str(self.code / "browser_install.sh"))
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T + 3600, environ=self.env,
                                          spawn=lambda c, **k: spawned.append(c), disk_free_mb=lambda: 5000),
                         "cooldown")
        self.assertEqual(len(spawned), 1)

    def test_install_guards(self):
        self.assertEqual(R.ensure_browser(self.root, self.code, environ={"FOURAI_BROWSER": "0",
                                                                         "FOURAI_BROWSER_INSTALL": "0"}), "missing")
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T, environ=self.env), "no_script")
        (self.code / "browser_install.sh").write_text("#!/bin/bash\n")
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T, environ=self.env, disk_free_mb=lambda: 300),
                         "low_disk:300MB")
        py = self.code / "py"
        py.write_text("")
        self.assertEqual(R.ensure_browser(self.root, self.code, environ={"FOURAI_BROWSER_PYTHON": str(py),
                                                                         "FOURAI_LIGHTPANDA": "0"}), "ready")

    def md_env(self):
        venv = self.code / "venv"
        (venv / "bin").mkdir(parents=True, exist_ok=True)
        return {"FOURAI_BROWSER_VENV": str(venv), "FOURAI_BROWSER_INSTALL": "1"}, venv

    def test_markitdown_install_once_a_day_then_ready(self):
        env, venv = self.md_env()
        spawned = []
        sp = lambda c, **k: spawned.append(c)  # noqa: E731
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T, environ=env, spawn=sp), "no_venv")
        (venv / "bin" / "python").write_text("")
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T, environ=env, spawn=sp), "no_script")
        (self.code / "browser_install.sh").write_text("#!/bin/bash\n")
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T, environ=env, spawn=sp,
                                             disk_free_mb=lambda: 500), "low_disk:500MB")
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T, environ=env, spawn=sp,
                                             disk_free_mb=lambda: 5000), "install_started")
        self.assertEqual(spawned[0][-2:], [str(self.code / "browser_install.sh"), "markitdown"])
        self.assertIn(str(self.root / R.INSTALL_LOCK), spawned[0])   # 브라우저 설치와 같은 잠금
        # 하루 안에는 다시 띄우지 않는다
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T + 3600, environ=env, spawn=sp,
                                             disk_free_mb=lambda: 5000), "cooldown:missing")
        # 실패 까닭은 남고, 하루 뒤 다시 해 본다
        (venv / "md").mkdir()
        (venv / "md" / "markitdown.status").write_text("pip_failed\n")
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T + 3700, environ=env, spawn=sp,
                                             disk_free_mb=lambda: 5000), "cooldown:pip_failed")
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T + 86400 + 1, environ=env, spawn=sp,
                                             disk_free_mb=lambda: 5000), "install_started")
        self.assertEqual(len(spawned), 2)
        # 깔렸으면 ready — 더 띄우지 않는다
        (venv / "md" / "bin").mkdir()
        (venv / "md" / "bin" / "python").write_text("")
        (venv / "md" / "markitdown.status").write_text("ok 0.1.10\n")
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T + 3 * 86400, environ=env, spawn=sp),
                         "ready")
        self.assertEqual(len(spawned), 2)

    def test_markitdown_switches(self):
        env, venv = self.md_env()
        (venv / "bin" / "python").write_text("")
        (self.code / "browser_install.sh").write_text("#!/bin/bash\n")
        boom = lambda c, **k: self.fail("띄우면 안 된다")  # noqa: E731
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T, environ={**env, "FOURAI_MARKITDOWN": "0"},
                                             spawn=boom, disk_free_mb=lambda: 5000), "off")
        self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T,
                                             environ={**env, "FOURAI_BROWSER_INSTALL": "0"}, spawn=boom,
                                             disk_free_mb=lambda: 5000), "missing")
        (self.root / R.INSTALL_LOCK).write_text("")
        with mock.patch.object(R, "lock_held", return_value=True):
            self.assertEqual(R.ensure_markitdown(self.root, self.code, now=T, environ=env, spawn=boom,
                                                 disk_free_mb=lambda: 5000), "installing")

    def test_ensure_runs_markitdown_only_when_browser_ready(self):
        env, venv = self.md_env()
        (venv / "bin" / "python").write_text("")
        (self.code / "browser_install.sh").write_text("#!/bin/bash\n")
        with mock.patch.object(R, "ensure_browser", return_value="installing"), \
                mock.patch.object(R, "ensure_markitdown") as em, mock.patch.object(R, "check",
                                                                                   return_value={"verdict": "ok"}):
            out = R.ensure(self.root, self.code, now=T, environ={**env, "FOURAI_RELAY": "1"}, keys=KEYS)
        em.assert_not_called()
        self.assertNotIn("markitdown", out)
        with mock.patch.object(R, "ensure_browser", return_value="ready"), \
                mock.patch.object(R, "ensure_markitdown", return_value="install_started") as em, \
                mock.patch.object(R, "check", return_value={"verdict": "ok"}):
            out = R.ensure(self.root, self.code, now=T, environ={**env, "FOURAI_RELAY": "1"}, keys=KEYS)
        em.assert_called_once()
        self.assertEqual(out["markitdown"], "install_started")

    def lp_env(self):
        py = self.code / "py"
        py.write_text("")
        venv = self.code / "venv"
        (venv / "bin").mkdir(parents=True, exist_ok=True)
        return {"FOURAI_BROWSER_PYTHON": str(py), "FOURAI_BROWSER_VENV": str(venv)}, venv

    def test_lightpanda_only_install_once_a_day_when_chromium_ready(self):
        (self.code / "browser_install.sh").write_text("#!/bin/bash\n")
        env, venv = self.lp_env()
        spawned = []
        out = R.ensure_browser(self.root, self.code, now=T, environ=env, spawn=lambda c, **k: spawned.append(c),
                               disk_free_mb=lambda: 600)
        self.assertEqual(out, "lightpanda_install_started")
        self.assertEqual(spawned[0][-2:], [str(self.code / "browser_install.sh"), "lightpanda"])
        # 하루 안에는 다시 띄우지 않는다 — Chromium 은 그대로 쓸 수 있다
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T + 3600, environ=env,
                                          spawn=lambda c, **k: spawned.append(c), disk_free_mb=lambda: 600), "ready")
        self.assertEqual(len(spawned), 1)
        # 못 쓰는 호기(glibc)는 까닭만 남고 다시 받지 않는다
        (venv / "lightpanda.status").write_text("unsupported:glibc_2.31<2.35\n")
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T + 2 * 86400, environ=env,
                                          spawn=lambda c, **k: spawned.append(c), disk_free_mb=lambda: 600), "ready")
        self.assertEqual(len(spawned), 1)
        self.assertEqual(R.B.lightpanda_state(env), "unsupported:glibc_2.31<2.35")
        # 깔렸으면 ready
        lp = venv / "bin" / "lightpanda"
        lp.write_text("#!/bin/sh\n")
        lp.chmod(0o755)
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T + 3 * 86400, environ=env,
                                          spawn=lambda c, **k: spawned.append(c), disk_free_mb=lambda: 600), "ready")
        self.assertEqual(len(spawned), 1)

    def test_lightpanda_install_respects_switches_and_disk(self):
        (self.code / "browser_install.sh").write_text("#!/bin/bash\n")
        env, _ = self.lp_env()
        boom = lambda c, **k: self.fail("spawned")  # noqa: E731
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T, environ={**env, "FOURAI_LIGHTPANDA": "0"},
                                          spawn=boom), "ready")
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T,
                                          environ={**env, "FOURAI_BROWSER_INSTALL": "0"}, spawn=boom), "ready")
        self.assertEqual(R.ensure_browser(self.root, self.code, now=T, environ=env, spawn=boom,
                                          disk_free_mb=lambda: 100), "low_disk:100MB")


class TestPublic(Base):
    def test_public_is_small_and_none_without_state(self):
        self.assertIsNone(R.public(self.root))
        R._write(self.root / R.STATE, {"node": "h1", "connected": True, "jobs": 3,
                                       "last_job": {"type": "browse", "ok": True, "ms": 900, "at": "x",
                                                    "host": "e.com", "error": None, "via": "fetch"}})
        pub = R.public(self.root)
        self.assertEqual((pub["browser"], pub["lightpanda"]), ("missing", "off"))
        self.assertNotIn("host", pub["last_job"])


if __name__ == "__main__":
    unittest.main()
