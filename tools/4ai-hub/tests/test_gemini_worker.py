# -*- coding: utf-8 -*-
"""gemini_worker — 상주 워커가 바뀐 코드로 스스로 다시 뜨는지(자기 재시작) 시험.

2026-12-07 08:44 KST 실측: PR #40 이 설치본에 들어간 뒤에도 상주 gemini_worker 가 옛 service 로
파이프라인 마감 회차를 계산해 `inbox_used 38` · `quorum 4/4` 가 찍혔다. selfupdate 는 serve 만
다시 띄우기 때문이다. 워커가 코드 지문을 보고 자리 잡은 새 코드로 exec 하는지 본다.
"""
import fcntl
import json
import os
import sys
import time
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
_ROOT = tempfile.mkdtemp(prefix="gw-root-")
os.environ["FOURAI_ROOT"] = _ROOT  # import 때 정해지는 로그 · 상태 경로를 임시 폴더로
sys.path.insert(0, str(HUB))
import gemini_worker as GW  # noqa: E402
from four_ai_hub import selfupdate as SU  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _tree(root: Path) -> Path:
    (root / "four_ai_hub").mkdir(parents=True)
    (root / "adapters").mkdir()
    (root / "gemini_worker.py").write_text("print('w')\n")
    (root / "pickle_turn.py").write_text("print('p')\n")
    (root / "four_ai_hub" / "service.py").write_text("V = 1\n")
    (root / "adapters" / "base.py").write_text("B = 1\n")
    (root / "notes.txt").write_text("x\n")
    return root


class TestCodeFingerprint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.here = _tree(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_changes_with_imported_code_only(self):
        fp = GW.code_fingerprint(self.here)
        (self.here / "notes.txt").write_text("y\n")
        self.assertEqual(GW.code_fingerprint(self.here), fp)        # 코드가 아닌 파일은 무시
        os.utime(self.here / "four_ai_hub" / "service.py", (1, 1))
        self.assertEqual(GW.code_fingerprint(self.here), fp)        # 시각만 바뀐 것도 무시(내용 지문)
        (self.here / "four_ai_hub" / "service.py").write_text("V = 2\n")
        self.assertNotEqual(GW.code_fingerprint(self.here), fp)
        (self.here / "four_ai_hub" / "service.py").write_text("V = 1\n")
        self.assertEqual(GW.code_fingerprint(self.here), fp)

    def test_new_module_and_worker_files_count(self):
        fp = GW.code_fingerprint(self.here)
        (self.here / "adapters" / "new_adapter.py").write_text("N = 1\n")
        fp2 = GW.code_fingerprint(self.here)
        self.assertNotEqual(fp2, fp)
        (self.here / "pickle_turn.py").write_text("print('p2')\n")
        self.assertNotEqual(GW.code_fingerprint(self.here), fp2)

    def test_real_hub_fingerprint_is_stable(self):
        self.assertEqual(GW.code_fingerprint(HUB), GW.code_fingerprint(HUB))
        self.assertEqual(len(GW.code_fingerprint(HUB)), 16)


class TestReloader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.here = _tree(Path(self.tmp.name))
        self.clock = Clock()
        self.r = GW.Reloader(self.here, settle=60, every=0, clock=self.clock)
        self.svc = self.here / "four_ai_hub" / "service.py"

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_change_never_due(self):
        for _ in range(5):
            self.clock.t += 100
            self.assertIsNone(self.r.check())

    def test_due_only_after_change_settles(self):
        self.svc.write_text("V = 2\n")
        self.assertIsNone(self.r.check())               # 처음 본 새 지문 — 기다린다
        self.clock.t += 30
        self.assertIsNone(self.r.check())               # 60초 전
        self.clock.t += 31
        new = self.r.check()
        self.assertEqual(new, GW.code_fingerprint(self.here))
        self.assertNotEqual(new, self.r.boot)

    def test_settle_restarts_while_files_keep_changing(self):
        self.svc.write_text("V = 2\n")
        self.r.check()
        self.clock.t += 50
        (self.here / "adapters" / "base.py").write_text("B = 2\n")   # selfupdate 가 아직 바꾸는 중
        self.assertIsNone(self.r.check())
        self.clock.t += 50
        self.assertIsNone(self.r.check())               # 마지막 변화에서 60초 전
        self.clock.t += 11
        self.assertIsNotNone(self.r.check())

    def test_waits_while_selfupdate_holds_its_lock(self):
        lock_dir = self.here / ".selfupdate"
        lock_dir.mkdir()
        with open(lock_dir / "lock", "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.svc.write_text("V = 2\n")
            self.r.check()
            self.clock.t += 120
            self.assertTrue(GW.selfupdate_busy(self.here))
            self.assertIsNone(self.r.check())           # 시험 · 되돌리기가 끝날 때까지
        self.assertFalse(GW.selfupdate_busy(self.here))
        self.clock.t += 1
        self.assertIsNotNone(self.r.check())

    def test_rolled_back_code_cancels_reload(self):
        self.svc.write_text("V = 2\n")
        self.r.check()
        self.svc.write_text("V = 1\n")                  # selfupdate 가 시험 실패로 되돌림
        self.clock.t += 120
        self.assertIsNone(self.r.check())
        self.clock.t += 120
        self.assertIsNone(self.r.check())

    def test_checks_are_throttled(self):
        r = GW.Reloader(self.here, settle=0, every=30, clock=self.clock)
        r.check()                                       # 첫 점검(변화 없음)
        self.svc.write_text("V = 2\n")
        self.clock.t += 10
        self.assertIsNone(r.check())                    # 30초 안 — 파일을 읽지도 않는다
        self.assertIsNone(r.pending)
        self.clock.t += 25
        self.assertIsNone(r.check())                    # 새 지문을 처음 봄
        self.clock.t += 31
        self.assertIsNotNone(r.check())


class TestMaybeReload(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.here = _tree(Path(self.tmp.name))
        self.clock = Clock()
        self.r = GW.Reloader(self.here, settle=0, every=0, clock=self.clock)
        self.saved = (GW.LOG_PATH, GW.STATE_PATH)
        GW.LOG_PATH = Path(self.tmp.name) / "gw.log"
        GW.STATE_PATH = Path(self.tmp.name) / "gw-state.json"

    def tearDown(self):
        GW.LOG_PATH, GW.STATE_PATH = self.saved
        self.tmp.cleanup()

    def _due(self):
        (self.here / "four_ai_hub" / "service.py").write_text("V = 2\n")
        self.r.check()
        self.clock.t += 1

    def test_execs_itself_with_same_args_once_due(self):
        calls = []
        state = {"pid": 1}
        self.assertFalse(GW.maybe_reload(self.r, state, execv=lambda *a: calls.append(a)))
        self._due()
        argv0 = sys.argv[1:]
        self.assertTrue(GW.maybe_reload(self.r, state, execv=lambda *a: calls.append(a)))
        exe, args = calls[0]
        self.assertEqual(exe, sys.executable)
        self.assertEqual(args[1], str(Path(GW.__file__).resolve()))
        self.assertEqual(args[2:], argv0)
        saved = json.loads(GW.STATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(saved["reload_to"], GW.code_fingerprint(self.here))
        events = [json.loads(x)["event"] for x in GW.LOG_PATH.read_text(encoding="utf-8").splitlines()]
        self.assertIn("reload", events)

    def test_exec_failure_keeps_running_and_does_not_retry_same_code(self):
        def boom(*_a):
            raise OSError("exec failed")
        self._due()
        self.assertFalse(GW.maybe_reload(self.r, {}, execv=boom))
        self.clock.t += 100
        self.assertIsNone(self.r.check())               # 같은 지문으로 매 점검마다 다시 하지 않는다
        events = [json.loads(x)["event"] for x in GW.LOG_PATH.read_text(encoding="utf-8").splitlines()]
        self.assertIn("reload_failed", events)

    def test_disabled_reloader_is_noop(self):
        self.assertFalse(GW.maybe_reload(None, {}, execv=lambda *a: self.fail("exec")))


class TestShippedBySelfupdate(unittest.TestCase):
    def test_workers_are_deploy_files(self):
        for f in ("gemini_worker.py", "pickle_turn.py", "tests/test_pickle_turn.py", "tests/test_gemini_worker.py"):
            self.assertIn(f, SU.DEPLOY_FILES)
            self.assertTrue((HUB / f).exists(), f)


class TestWebTools(unittest.TestCase):
    """무료 API 웹 도구 — url_context 상시 · google_search 는 429 면 쉼 · 도구 때문에 턴을 잃지 않는다.

    2026-12-13 실측: 무료 등급 프로젝트에서 google_search 는 모든 모델이 즉시 429, url_context 는 200.
    """

    def setUp(self):
        self._web = {k: v for k, v in GW._WEB.items()}
        GW._WEB.clear()
        GW._WEB.update({"search": {}, "url": {}, "last": {}})

    def tearDown(self):
        GW._WEB.clear()
        GW._WEB.update(self._web)

    def test_plan_has_url_and_search_until_search_cools(self):
        tools, names, state = GW.web_tools_plan(now=1000.0)
        self.assertEqual(names, ["google_search", "url_context"])
        self.assertEqual(state, "on")
        self.assertIn({"url_context": {}}, tools)
        GW._set_cooldown("search", "http_429", 600, now=1000.0)
        tools, names, state = GW.web_tools_plan(now=1100.0)
        self.assertEqual(names, ["url_context"])          # 검색만 쉰다
        self.assertEqual(state, "cooldown")
        tools, names, state = GW.web_tools_plan(now=1700.0)  # 쉼이 지나면 스스로 다시 붙는다
        self.assertEqual(names, ["google_search", "url_context"])
        self.assertEqual(state, "on")

    def test_plan_off_switch(self):
        old = GW.WEB_TOOLS_ON
        GW.WEB_TOOLS_ON = False
        try:
            self.assertEqual(GW.web_tools_plan(now=1000.0), ([], [], "off"))
        finally:
            GW.WEB_TOOLS_ON = old

    def test_tool_429_retries_without_search_and_keeps_url(self):
        """2026-12-13 실측 그대로 — 검색만 429, URL 읽기는 200."""
        bodies = []
        notes = []

        def fake_post(url, body):
            bodies.append(json.loads(json.dumps(body)))
            tools = [json.dumps(t) for t in (body.get("tools") or [])]
            if any("google_search" in t for t in tools):
                return 429, None, "http_429:resource_exhausted"
            data = {"candidates": [{"content": {"parts": [{"text": "{\"claims\":[]}"}]}}],
                    "usageMetadata": {"totalTokenCount": 7}}
            if tools:
                data["candidates"][0]["urlContextMetadata"] = {"urlMetadata": [
                    {"retrievedUrl": "https://en.wikipedia.org/wiki/Seoul",
                     "urlRetrievalStatus": "URL_RETRIEVAL_STATUS_SUCCESS"}]}
            return 200, data, ""

        class Ledger:
            def note(self, resource, status, err):
                notes.append((resource, status))

        old = GW.post
        GW.post = fake_post
        try:
            tools, names, _ = GW.web_tools_plan(now=time.time())
            model, text, usage, attempts = GW.call_gemini("k", "p", ["gemini-3.5-flash-lite"],
                                                          Ledger(), tools, names)
        finally:
            GW.post = old
        self.assertEqual(model, "gemini-3.5-flash-lite")
        self.assertIn("claims", text)
        self.assertEqual(len(bodies), 2)
        self.assertIn("tools", bodies[0])
        self.assertEqual(bodies[1]["tools"], [{"url_context": {}}])   # 검색만 떼고 URL 읽기는 살린다
        self.assertEqual([s for _r, s in notes], [200])                # 429 를 모델 장부에 적지 않는다
        self.assertEqual(GW._WEB["search"]["state"], "cooldown")
        self.assertEqual(GW._WEB["url"]["state"], "ok")
        self.assertEqual(attempts[-1]["tools"], ["url_context"])
        self.assertEqual(attempts[-1]["dropped"], ["google_search"])

    def test_ladder_drops_url_too_when_every_tool_fails(self):
        bodies = []

        def fake_post(url, body):
            bodies.append(json.loads(json.dumps(body)))
            if body.get("tools"):
                return 429, None, "http_429:resource_exhausted"
            return 200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}, ""

        old = GW.post
        GW.post = fake_post
        try:
            tools, names, _ = GW.web_tools_plan(now=time.time())
            model, _text, _usage, _attempts = GW.call_gemini("k", "p", ["gemini-3.5-flash-lite"],
                                                             None, tools, names)
        finally:
            GW.post = old
        self.assertEqual(model, "gemini-3.5-flash-lite")
        self.assertEqual([bool(b.get("tools")) for b in bodies], [True, True, False])  # 전체 → URL만 → 없이
        self.assertEqual(GW._WEB["search"]["state"], "cooldown")
        self.assertEqual(GW._WEB["url"]["state"], "cooldown")

    def test_success_records_grounding_and_url_status(self):
        data = {"candidates": [{"content": {"parts": [{"text": "ok"}]},
                               "urlContextMetadata": {"urlMetadata": [
                                   {"retrievedUrl": "https://en.wikipedia.org/wiki/Seoul",
                                    "urlRetrievalStatus": "URL_RETRIEVAL_STATUS_SUCCESS"},
                                   {"retrievedUrl": "https://example.com",
                                    "urlRetrievalStatus": "URL_RETRIEVAL_STATUS_ERROR"}]},
                               "groundingMetadata": {"webSearchQueries": ["q1", "q2"],
                                                    "groundingChunks": [{"web": {"uri": "u"}}]}}],
                "usageMetadata": {"totalTokenCount": 9}}
        web = GW.web_usage_of(data)
        self.assertEqual((web["search_queries"], web["search_sources"], web["url_ok"]), (2, 1, 1))
        GW.note_web_result(["google_search", "url_context"], web)
        self.assertEqual(GW._WEB["url"]["ok"], 1)
        self.assertEqual(GW._WEB["search"]["sources"], 1)
        self.assertEqual(GW._WEB["last"]["url_ok"], 1)
        self.assertNotIn("body", GW._WEB["last"])          # 본문은 남기지 않는다

    def test_prompt_mentions_tools_only_when_attached(self):
        args = ("q", "sha", [{"src": "HOT.md", "text": "x"}],
                {"from": "claude", "question": "q", "confirmed": []})
        self.assertNotIn("웹 도구", GW.build_prompt(*args))
        self.assertIn("url_context", GW.build_prompt(*args, ["url_context"]))
        self.assertIn("kind='url'", GW.build_prompt(*args, ["google_search"]))

    def test_load_web_state_keeps_cooldown_after_restart(self):
        state = {"web_tools": {"search": {"state": "cooldown", "why": "http_429",
                                          "until_ts": time.time() + 3600}}}
        state_path = Path(tempfile.mkdtemp(prefix="gw-state-")) / "state.json"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        GW.load_web_state(state_path)
        self.assertTrue(GW._cooling("search"))
        _tools, names, state_name = GW.web_tools_plan(now=time.time())
        self.assertEqual(names, ["url_context"])
        self.assertEqual(state_name, "cooldown")


if __name__ == "__main__":
    unittest.main()
