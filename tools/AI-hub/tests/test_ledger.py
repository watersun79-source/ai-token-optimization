# -*- coding: utf-8 -*-
"""한도 장부 연결(ai_hub/ledger.py) — 429 를 받은 무료 모델은 쉬게 하고, 모두 쉬면 부르지 않는다.

2026-12-07 실측: Gemini 무료 한도가 바닥나도 gemini_worker 는 실패 뒤 60초마다 모델 두 개를 다시 불렀고
gemini 차례는 30분 시한까지 서 있었다. 장부(저장소 tools/resilience)가 없으면 예전처럼 돈다(fail-open).
"""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import timedelta, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
if "gemini_worker" not in sys.modules:
    os.environ["FOURAI_ROOT"] = tempfile.mkdtemp(prefix="ledger-gw-root-")
import gemini_worker as GW  # noqa: E402
from adapters import base as adapter_base  # noqa: E402
from ai_hub import ledger as L  # noqa: E402
from ai_hub import memory, pipeline, schema, service  # noqa: E402
from ai_hub import selfupdate as SU  # noqa: E402
from helpers import NOW, make_store  # noqa: E402


def _last_kst_2100() -> str:
    """지금(NOW, 분 단위 내림)을 넘지 않는 가장 최근 21:00 KST — 하루 몫 계산이 21시 기준이라 시각은 고정, 날짜는 실행일에 맞춘다.

    2026-12-08 21:00 KST: T0 를 2026-12-07T21:00 으로 박아 둔 탓에 제출이 허브 큐 유효시간(24시간)을 넘겨 빠지며
    claude 차례 시험 2건이 저절로 깨졌다(main 포함). 날짜를 실행 시각에서 재면 늘 24시간 안이다.
    """
    t = NOW.replace(hour=21, minute=0, second=0, microsecond=0)
    if t > NOW:
        t -= timedelta(days=1)
    return t.isoformat(timespec="seconds")

DAY_429 = json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                "message": "You exceeded your current quota. " + "x" * 300,
                                "details": [{"violations": [{"quotaId":
                                             "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
                                            {"retryDelay": "41s"}]}})
MINUTE_429 = ('{"error":{"code":429,"message":"Quota exceeded. Please retry in 41.6s.",'
              '"details":[{"quotaId":"GenerateRequestsPerMinutePerProjectPerModel-FreeTier"}]}}')


def _find_resilience() -> Path | None:
    env = [Path(os.environ["FOURAI_REPO"])] if os.environ.get("FOURAI_REPO") else []
    for repo in [*HUB.parents, *env, Path.home() / "pickle-memory" / "repo"]:
        res = repo / "tools" / "resilience"
        if (res / "quota.py").is_file() and (res / "quotas.json").is_file():
            return res
    return None


RES = _find_resilience()
needs_res = unittest.skipUnless(RES, "tools/resilience 없음(설치본 임시 트리)")


def store_with_ledger(tmp: Path):
    store = make_store(tmp)
    (store.repo() / "tools").mkdir()
    os.symlink(RES, store.repo() / "tools" / "resilience")
    return store


class TestClassify429(unittest.TestCase):
    def test_daily_and_minute_limits_are_told_apart(self):
        self.assertEqual(L.classify_429(DAY_429), ("day", 41.0))
        self.assertEqual(L.classify_429(MINUTE_429), ("minute", 41.6))
        self.assertEqual(L.classify_429("http_429:"), ("", None))

    def test_tag_survives_truncated_log_text(self):
        tag = L.tag_429(DAY_429)
        self.assertEqual(tag, "quota=day;retry=41;")
        err = f"http_429:{tag}{DAY_429[:180]}"  # 본문 앞 180자에는 quotaId 가 없다
        self.assertNotIn("PerDay", DAY_429[:180])
        self.assertEqual(L.classify_429(err)[0], "day")
        self.assertEqual(L.tag_429("{}"), "")

    def test_model_to_resource(self):
        self.assertEqual(L.resource_for_model("gemini-3.5-flash-lite"), "gemini_flash_lite")
        self.assertEqual(L.resource_for_model("models/gemini-2.5-flash"), "gemini_flash")
        self.assertIsNone(L.resource_for_model("gemini-3-pro"))
        self.assertIsNone(L.resource_for_model(None))
        self.assertEqual(L.gemini_models({"FOURAI_GEMINI_MODELS": " a , b ,"}), ["a", "b"])
        self.assertEqual(L.gemini_models({}), ["gemini-3.5-flash-lite", "gemini-3.5-flash"])


class TestOpenLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = os.environ.pop("FOURAI_LEDGER", None)

    def tearDown(self):
        os.environ.pop("FOURAI_LEDGER", None)
        if self.saved is not None:
            os.environ["FOURAI_LEDGER"] = self.saved
        self.tmp.cleanup()

    def test_repo_without_ledger_code_is_none(self):
        store = make_store(Path(self.tmp.name))
        self.assertIsNone(L.open_ledger(store.root, store.repo()))
        self.assertIsNone(L.open_ledger(store.root, None))

    @needs_res
    def test_opens_once_and_can_be_turned_off(self):
        store = store_with_ledger(Path(self.tmp.name))
        led = L.open_ledger(store.root, store.repo())
        self.assertIsNotNone(led)
        self.assertEqual(led.path, store.root.resolve() / "ledger.db")
        self.assertIs(L.open_ledger(store.root, store.repo()), led)
        os.environ["FOURAI_LEDGER"] = "0"
        self.assertIsNone(L.open_ledger(store.root, store.repo()))

    def test_broken_ledger_never_blocks(self):
        class Boom:
            def __getattr__(self, _name):
                def fail(*_a, **_k):
                    raise RuntimeError("db gone")
                return fail
        led = L.Ledger(None, {"gemini_flash_lite": {"limit": 1, "window": "day_pt"}}, Boom(), Path("x"))
        self.assertEqual(led.blocked_s("gemini_flash_lite"), 0)
        self.assertEqual(led.usable(["gemini-3.5-flash-lite"]), ["gemini-3.5-flash-lite"])
        self.assertIsNone(led.note("gemini_flash_lite", 429, DAY_429))
        self.assertEqual(led.view(), {})


@needs_res
class TestLedgerNotes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store = store_with_ledger(Path(self.tmp.name))
        self.led = L.open_ledger(store.root, store.repo())

    def tearDown(self):
        self.tmp.cleanup()

    def test_daily_429_rests_the_model_until_reset_and_success_clears(self):
        self.led.note("gemini_flash_lite", 429, "http_429:" + L.tag_429(DAY_429))
        self.assertGreater(self.led.blocked_s("gemini_flash_lite"), 60)
        models = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
        self.assertEqual(self.led.usable(models), ["gemini-3.5-flash"])
        self.assertEqual(self.led.blocked_all(["gemini_flash_lite", "gemini_flash"]), 0)
        self.led.note("gemini_flash_lite", 200)
        self.assertEqual(self.led.blocked_s("gemini_flash_lite"), 0)
        self.assertEqual(self.led.view(["gemini_flash_lite"])["gemini_flash_lite"]["used"], 1)

    def test_minute_429_waits_only_the_hinted_seconds(self):
        out = self.led.note("gemini_flash", 429, MINUTE_429, now=1_796_600_000.0)
        self.assertEqual(out["cooling_s"], 41)
        self.assertLess(self.led.blocked_s("gemini_flash", now=1_796_600_000.0), L.SKIP_AFTER_S)

    def test_unknown_resources_and_other_statuses_are_not_written(self):
        self.assertIsNone(self.led.note(None, 429))
        self.assertIsNone(self.led.note("no_such", 200))
        self.assertIsNone(self.led.note("gemini_flash", 500))
        self.assertEqual(self.led.view(["gemini_flash"])["gemini_flash"]["used"], 0)


@needs_res
class TestWorkerUsesLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.store = store_with_ledger(tmp)
        self.led = L.open_ledger(self.store.root, self.store.repo())
        self.saved = (GW.LOG_PATH, GW.STATE_PATH, GW.post)
        GW.LOG_PATH = tmp / "gw.log"
        GW.STATE_PATH = tmp / "gw-state.json"
        GW._QUOTA["waiting"] = False
        self.urls = []
        p = pipeline.new_pipeline("한도 시험", memory.canonical_sha(self.store.repo()), schema.now_iso())
        for agent in ("chatgpt", "claude"):
            pipeline.skip_turn(p, agent, schema.now_iso(), reason="test")
        pipeline.PipelineStore(self.store.root).save(p)

    def tearDown(self):
        GW.LOG_PATH, GW.STATE_PATH, GW.post = self.saved
        GW._QUOTA["waiting"] = False
        self.tmp.cleanup()

    def events(self):
        if not GW.LOG_PATH.exists():
            return []
        return [json.loads(x) for x in GW.LOG_PATH.read_text(encoding="utf-8").splitlines()]

    def test_429_day_rests_first_model_and_falls_through(self):
        ok = {"candidates": [{"content": {"parts": [{"text": '{"claims":[]}'}]}}],
              "usageMetadata": {"totalTokenCount": 5}}

        def fake(url, body):
            self.urls.append(url.split(":generateContent")[0].rsplit("/", 1)[-1])
            if "flash-lite" in url:
                return 429, None, "http_429:" + L.tag_429(DAY_429)
            return 200, ok, ""
        GW.post = fake
        models = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]
        model, _text, _usage, _att = GW.call_gemini("k", "p", models, self.led)
        self.assertEqual(model, "gemini-3.5-flash")
        self.assertEqual(self.led.usable(models), ["gemini-3.5-flash"])
        view = self.led.view(["gemini_flash", "gemini_flash_lite"])
        self.assertEqual(view["gemini_flash"]["used"], 1)
        self.assertEqual(view["gemini_flash_lite"]["state"], "red")

    def test_all_models_resting_means_no_api_call_and_one_log_line(self):
        for r in GW.gemini_resources():
            self.led.exhaust(r, reason="test")
        GW.post = lambda *a, **k: self.fail("쉬는 모델을 불렀다")
        for _ in range(3):
            out = GW.handle_turn(self.store, "k")
            self.assertEqual((out["action"], out["why"]), ("idle", "quota_cooldown"))
            self.assertGreater(out["retry_in_s"], 0)
        waits = [e for e in self.events() if e["event"] == "quota_wait"]
        self.assertEqual(len(waits), 1)  # 폴링마다 쌓이지 않는다
        self.assertEqual(waits[0]["quota"][GW.gemini_resources()[0]]["state"], "red")

    def test_only_resting_model_is_skipped(self):
        first, rest = GW.MODELS[0], GW.MODELS[1:]
        if not rest or not L.resource_for_model(first):
            self.skipTest("모델이 하나뿐")
        self.led.exhaust(L.resource_for_model(first), reason="test")

        def fake(url, body):
            self.urls.append(url.split(":generateContent")[0].rsplit("/", 1)[-1])
            return 500, None, "http_500"
        GW.post = fake
        out = GW.handle_turn(self.store, "k")
        self.assertEqual(out["action"], "failed")
        self.assertNotIn(first, self.urls)
        self.assertEqual(self.urls, rest)

    def test_post_tags_429_with_quota_kind(self):
        GW.post = self.saved[2]
        saved = GW.urllib.request.urlopen

        def raise_429(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {},
                                         io.BytesIO(DAY_429.encode()))
        GW.urllib.request.urlopen = raise_429
        try:
            status, data, err = GW.post("https://example.invalid/m:generateContent?key=k", {})
        finally:
            GW.urllib.request.urlopen = saved
        self.assertEqual((status, data), (429, None))
        self.assertTrue(err.startswith("http_429:quota=day;retry=41;"), err)
        self.assertNotIn("key=k", err)


@needs_res
class TestPipelineSkipsOnQuota(unittest.TestCase):
    T0 = _last_kst_2100()  # 21:00 KST(날짜는 실행일 기준)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.store = store_with_ledger(tmp)
        self.led = L.open_ledger(self.store.root, self.store.repo())
        self.keys = tmp / "keys.env"
        self.keys.write_text("", encoding="utf-8")
        self.saved_env = os.environ.pop("FOURAI_TURN_TIMEOUT_MIN", None)
        self.orig_post = adapter_base.post_json
        self.calls = 0

    def tearDown(self):
        adapter_base.post_json = self.orig_post
        os.environ.pop("FOURAI_TURN_TIMEOUT_MIN", None)
        if self.saved_env is not None:
            os.environ["FOURAI_TURN_TIMEOUT_MIN"] = self.saved_env
        self.tmp.cleanup()

    def at(self, minutes):
        return schema.parse_iso(self.T0) + timedelta(minutes=minutes)

    def fresh_pipeline(self, skip=()):
        p = pipeline.new_pipeline("한도 시험", memory.canonical_sha(self.store.repo()), self.T0)
        for agent in skip:
            pipeline.skip_turn(p, agent, self.T0, reason="test")
        pipeline.PipelineStore(self.store.root).save(p)

    def run_at(self, minutes):
        return service.run_pipeline(self.store, allow_mock=False, keys_path=self.keys, now=self.at(minutes))

    def test_gemini_resting_all_day_is_skipped_at_once(self):
        self.fresh_pipeline(skip=("chatgpt", "claude"))
        for r in ("gemini_flash_lite", "gemini_flash"):
            self.led.exhaust(r, reason="test", now=self.at(1).timestamp())
        result = self.run_at(1)
        self.assertEqual(result["log"][0], {"agent": "gemini", "status": "skipped", "mode": "timeout",
                                            "reason": "quota_exhausted;skip_now"})

    def test_short_rest_still_waits_for_the_worker(self):
        self.fresh_pipeline(skip=("chatgpt", "claude"))
        for r in ("gemini_flash_lite", "gemini_flash"):
            self.led.note(r, 429, MINUTE_429, now=self.at(1).timestamp())
        result = self.run_at(1)
        self.assertEqual(result["log"][0]["agent"], "gemini")
        self.assertEqual(result["log"][0]["status"], "waiting")

    def bridge(self, status, content=None, extra=None, err=None):
        self.keys.write_text("FOURAI_BRIDGE_URL=https://hub.example\nFOURAI_ORACLE_TOKEN=oracle-tok\n",
                             encoding="utf-8")

        def fake(*a, **k):
            self.calls += 1
            self.kwargs = k
            if status == 200:
                return 200, {"choices": [{"message": {"content": content}}], **(extra or {})}, ""
            return status, None, err or f"http_{status}"
        adapter_base.post_json = fake

    def test_daily_cap_is_remembered_so_next_pipeline_does_not_call(self):
        self.bridge(429)
        self.fresh_pipeline()
        self.assertEqual(self.run_at(1)["log"][0]["reason"], "daily_cap;skip_now")
        self.assertEqual(self.calls, 1)
        self.assertGreater(self.led.blocked_s(L.CHATGPT_BRIDGE, now=self.at(2).timestamp()), L.SKIP_AFTER_S)
        self.fresh_pipeline()
        self.assertEqual(self.run_at(2)["log"][0]["reason"], "quota_exhausted;skip_now")
        self.assertEqual(self.calls, 1)  # 두 번째 파이프라인은 Worker 를 부르지 않았다

    def test_bridge_success_is_counted(self):
        self.bridge(200, '{"claims":[],"next_actions":[]}')
        self.fresh_pipeline()
        self.run_at(1)
        used = self.led.view([L.CHATGPT_BRIDGE], now=self.at(1).timestamp())[L.CHATGPT_BRIDGE]["used"]
        self.assertEqual(used, 1)

    def test_failed_bridge_call_is_counted_and_skipped_at_once(self):
        """2026-12-08: Worker 는 실패도 세는데 허브 장부는 성공만 세어 0/30 · Worker 30/30 으로 어긋났다."""
        self.bridge(200, "JSON 없음")
        self.fresh_pipeline()
        log = self.run_at(1)["log"][0]
        self.assertEqual((log["status"], log["reason"]), ("skipped", "bridge_error:no_json;skip_now"))
        used = self.led.view([L.CHATGPT_BRIDGE], now=self.at(1).timestamp())[L.CHATGPT_BRIDGE]["used"]
        self.assertEqual((used, self.calls), (1, 1))
        self.run_at(11)  # 다음 크론 — 같은 차례를 다시 부르지 않는다
        self.assertEqual(self.calls, 1)

    def test_worker_errors_after_counting_are_counted(self):
        self.bridge(502)
        self.fresh_pipeline()
        self.assertEqual(self.run_at(1)["log"][0]["reason"], "bridge_error:http_502;skip_now")
        self.assertEqual(self.led.view([L.CHATGPT_BRIDGE], now=self.at(1).timestamp())[L.CHATGPT_BRIDGE]["used"], 1)

    def utc_day(self, minutes):
        return self.at(minutes).astimezone(timezone.utc).date().isoformat()

    def used(self, minutes):
        return self.led.view([L.CHATGPT_BRIDGE], now=self.at(minutes).timestamp())[L.CHATGPT_BRIDGE]["used"]

    def test_ledger_follows_the_workers_own_count(self):
        """Worker 가 센 오늘 수(2호기 · 다른 호출자 포함)로 장부를 맞춘다 — 고르게 쓰기가 실제 몫을 본다."""
        self.bridge(200, '{"claims":[],"next_actions":[]}',
                    extra={"quota": {"day": self.utc_day(1), "used": 12, "cap": 30}})
        self.fresh_pipeline()
        self.run_at(1)
        self.assertEqual(self.used(1), 12)
        self.assertTrue(self.kwargs.get("error_kind"))  # 브리지 호출만 오류 종류를 읽는다
        saved = "".join(f.read_text(encoding="utf-8", errors="replace")
                        for f in Path(self.store.root).rglob("*.json*") if f.is_file())
        self.assertIn('"chatgpt"', saved)
        self.assertNotIn("_bridge_used", saved)  # 내부 표시는 제출 · 상태에 남지 않는다

    def test_worker_count_from_another_utc_day_is_ignored(self):
        self.bridge(200, '{"claims":[],"next_actions":[]}', extra={"quota": {"day": "2000-01-01", "used": 29}})
        self.fresh_pipeline()
        self.run_at(1)
        self.assertEqual(self.used(1), 1)

    def test_worker_error_kind_is_kept_in_the_reason(self):
        self.bridge(502, err="http_502:empty_response")
        self.fresh_pipeline()
        self.assertEqual(self.run_at(1)["log"][0]["reason"], "bridge_error:http_502:empty_response;skip_now")
        self.assertEqual(self.used(1), 1)

    def test_answer_cut_at_max_tokens_is_marked(self):
        self.bridge(200, "생각하다가 끝남", extra={"usage": {"completion_tokens": 2048}})
        self.fresh_pipeline()
        self.assertEqual(self.run_at(1)["log"][0]["reason"], "bridge_error:no_json:cut;skip_now")

    def test_rejected_before_counting_is_not_counted(self):
        self.bridge(401)
        self.fresh_pipeline()
        result = self.run_at(1)
        self.assertEqual(result["log"][0]["status"], "error")  # 설정 문제 — 기다리며 시한이 닫는다
        self.assertEqual(self.led.view([L.CHATGPT_BRIDGE], now=self.at(1).timestamp())[L.CHATGPT_BRIDGE]["used"], 0)

    def test_direct_openai_key_is_outside_the_ledger(self):
        self.led.exhaust(L.CHATGPT_BRIDGE, reason="test", now=self.at(1).timestamp())
        self.keys.write_text("FOURAI_LIVE=1\nOPENAI_API_KEY=sk-test\n", encoding="utf-8")
        adapters = service._adapters(self.keys, root=self.store.repo())
        self.assertEqual(service._slot_resources(adapters, "chatgpt", self.keys), [])


@needs_res
class TestPacing(unittest.TestCase):
    """하루 상한을 하루에 고르게 — 저녁에 바닥나 밤새 차례가 비지 않게(workers_ai 외 하루 자원의 종전 기준선)."""

    OTHER = "github_models_high"  # limit 45 · day_utc — workers_ai 를 뺀 다른 하루 자원

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store = store_with_ledger(Path(self.tmp.name))
        self.led = L.open_ledger(store.root, store.repo())
        self.day = self.led.Q.reset_at("day_utc", 1_796_600_000.0)  # 어느 UTC 자정

    def tearDown(self):
        self.tmp.cleanup()

    def use(self, n, at):
        for _ in range(n):
            self.led.note(self.OTHER, 200, now=at)

    def test_burst_at_day_start_then_share_of_elapsed_time(self):
        start = self.day + 60
        self.use(3, start)
        self.assertFalse(self.led.paced(self.OTHER, now=start))      # 3 < 3 + 45 × (60/86400)
        self.use(1, start)
        self.assertTrue(self.led.paced(self.OTHER, now=start))       # 버스트를 넘었다
        noon = self.day + 43200                                      # 45 × 0.5 + 3 = 25.5
        self.use(21, noon)                                           # 25 < 25.5
        self.assertFalse(self.led.paced(self.OTHER, now=noon))
        self.use(1, noon)                                            # 26 ≥ 25.5
        self.assertTrue(self.led.paced(self.OTHER, now=noon))
        self.assertFalse(self.led.paced(self.OTHER, now=self.day + 86400 + 60))  # 다음 날

    def test_line_is_capped_at_limit_late_in_day(self):
        # 2026-12-21: 기준선 45 × 0.96 + 3 = 46.2 > 상한 45 — 상한에 닿았으면 늦은 시각에도 고르게 쓰기가 막아야 한다
        late = self.day + 83000
        self.use(44, late)
        self.assertFalse(self.led.paced(self.OTHER, now=late))       # 한 자리 남음
        self.use(1, late)
        self.assertTrue(self.led.paced(self.OTHER, now=late))        # 45/45 — 예전에는 False
        self.assertFalse(self.led.paced(self.OTHER, now=self.day + 86400 + 60))  # 다음 날 풀림

    def test_only_daily_windows_and_known_resources(self):
        self.assertFalse(self.led.paced("copilot_claude"))  # 월 창은 고르게 하지 않는다
        self.assertFalse(self.led.paced("no_such"))
        self.assertFalse(self.led.paced(None))
        self.assertTrue(L.pace_on({}))
        self.assertFalse(L.pace_on({"FOURAI_CHATGPT_PACE": "0"}))

    def test_public_view_is_stable_while_resting(self):
        t = self.day + 3600
        self.led.note("gemini_flash", 429, MINUTE_429, now=t)
        res = ["gemini_flash", "gemini_flash_lite"]
        a = self.led.public_view(res, now=t + 1)
        b = self.led.public_view(res, now=t + 30)
        self.assertEqual(a, b)  # 남은 초를 싣지 않는다 — 실행마다 Worker 로 다시 올리지 않게
        self.assertEqual(a["gemini_flash"]["state"], "resting")
        self.assertIn("rest_until", a["gemini_flash"])
        self.assertEqual(a["gemini_flash_lite"], {"used": 0, "limit": 450, "state": "green"})


@needs_res
class TestWorkersAiEvenPacing(unittest.TestCase):
    """T461(2026-12-24) → 2026-12-26: workers_ai_gpt_oss 는 '1.0 × 경과 시간(h) + 1' 기준선, 최대 25 (상한 30 으로도 자름).

    12-24 의 '1.2 × h + 1' 은 12-26 08:24 KST 에 30/30(100% 빨강)에 닿았다. 상한 30 은 그대로 두고 기준선만 낮춰
    0h 1 · 12h 13 · 24h 25 — 리셋(09:00 KST) 직전에도 25/30(83%, 노랑)에서 멈춘다.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store = store_with_ledger(Path(self.tmp.name))
        self.led = L.open_ledger(store.root, store.repo())
        self.day = self.led.Q.reset_at("day_utc", 1_796_600_000.0)  # 어느 UTC 자정

    def tearDown(self):
        self.tmp.cleanup()

    def use(self, n, at):
        for _ in range(n):
            self.led.note(L.CHATGPT_BRIDGE, 200, now=at)

    def test_line_is_1_per_hour_plus_one_capped_at_25_and_limit(self):
        for hours, want in ((0.0, 1.0), (1.0, 2.0), (10.0, 11.0), (21.3, 22.3), (23.999, 24.999), (24.0, 25.0)):
            with self.subTest(hours=hours):
                self.assertAlmostEqual(L.pace_line(L.CHATGPT_BRIDGE, hours / 24.0, 30.0), want, places=6)
        self.assertEqual(L.pace_line(L.CHATGPT_BRIDGE, 1.0, 10.0), 10.0)  # 상한이 더 작으면 상한을 넘지 않는다

    def test_end_of_day_stays_below_the_red_cap(self):
        # 리셋(24h) 직전 기준선 24.999 → 막히기 전 마지막 한 회로 25/30(83%). 30/30(100% 빨강)에는 닿지 않는다
        line = L.pace_line(L.CHATGPT_BRIDGE, 86399.0 / 86400.0, 30.0)
        self.assertLessEqual(line, 25.0)
        peak = int(line) + 1                      # 24회까지는 열리고(next allowed) 25회에서 막힌다
        self.assertEqual(peak, 25)
        self.assertTrue(24 <= peak <= 26)          # 80~87%(24~26/30) 여유
        self.assertLess(peak / 30.0, 1.0)          # 100%(빨강)에는 닿지 않는다

    def test_other_resources_keep_the_old_line(self):
        # claude_routine_runs 는 2026-12-25 부터 따로(TestClaudeRoutineEvenPacing) — 나머지는 종전 기준선 그대로
        self.assertAlmostEqual(L.pace_line("github_models_high", 0.5, 45.0), 25.5, places=6)
        self.assertEqual(L.pace_line("github_models_high", 1.0, 45.0), 45.0)

    def paced_at(self, hours, used):
        """그 시각에 used 만큼 쓴 새 장부로 paced() — 경계값마다 독립적으로 잰다."""
        self.tmp.cleanup()
        self.tmp = tempfile.TemporaryDirectory()
        store = store_with_ledger(Path(self.tmp.name))
        self.led = L.open_ledger(store.root, store.repo())
        at = self.day + hours * 3600.0
        if used:
            self.use(used, at)
        return self.led.paced(L.CHATGPT_BRIDGE, now=at), at

    def test_boundaries_through_the_day(self):
        # 0h 1 · 1h 2 · 10h 11 · 21.3h 22.3 · 24h 직전 24.999 — 기준선 미만은 열고, 이상은 막는다
        for hours, used, want in ((0.0, 0, False), (0.0, 1, True),
                                  (1.0, 1, False), (1.0, 2, True),
                                  (10.0, 10, False), (10.0, 11, True),
                                  (21.3, 22, False), (21.3, 23, True),
                                  (23.999, 24, False), (23.999, 25, True)):
            with self.subTest(hours=hours, used=used):
                paced, _at = self.paced_at(hours, used)
                self.assertEqual(paced, want, f"{hours}h · {used}회")

    def test_new_day_opens_again(self):
        late = self.day + 86399.0
        self.use(25, late)
        self.assertTrue(self.led.paced(L.CHATGPT_BRIDGE, now=late))
        self.assertFalse(self.led.paced(L.CHATGPT_BRIDGE, now=self.day + 86400 + 60))


@needs_res
class TestClaudeRoutineEvenPacing(unittest.TestCase):
    """2026-12-25: claude_routine_runs 도 '상한/24 × 경과 시간(h) + 1' 기준선(상한 22 로 자름).

    12-24 실측: 옛 기준선(상한 × 경과율 + 3)은 20:00 KST 에 22/22 로 조기 소진 → 20:00~24:00 4시간 claude 차례
    전부 quota_paced(done 0). 22/24 = 0.917/h + 1 → 0h 1 · 12h 12 · 20h 19.33 · 22.91h 상한 22.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        store = store_with_ledger(Path(self.tmp.name))
        self.led = L.open_ledger(store.root, store.repo())
        self.day = self.led.Q.reset_at("day_kst", 1_796_600_000.0)  # 어느 KST 자정

    def tearDown(self):
        self.tmp.cleanup()

    def use(self, n, at):
        for _ in range(n):
            self.led.note(L.CLAUDE_ROUTINE, 200, now=at)

    def test_line_is_limit_over_24_per_hour_plus_one_and_capped_at_limit(self):
        for hours, want in ((0.0, 1.0), (12.0, 12.0), (20.0, 19.333333), (24.0, 22.0)):
            with self.subTest(hours=hours):
                self.assertAlmostEqual(L.pace_line(L.CLAUDE_ROUTINE, hours / 24.0, 22.0), want, places=5)
        self.assertEqual(L.pace_line(L.CLAUDE_ROUTINE, 1.0, 10.0), 10.0)  # 상한을 넘지 않는다

    def paced_at(self, hours, used):
        self.tmp.cleanup()
        self.tmp = tempfile.TemporaryDirectory()
        store = store_with_ledger(Path(self.tmp.name))
        self.led = L.open_ledger(store.root, store.repo())
        at = self.day + hours * 3600.0
        if used:
            self.use(used, at)
        return self.led.paced(L.CLAUDE_ROUTINE, now=at), at

    def test_boundaries_through_the_day(self):
        # 0h 1 · 12h 12 · 20h 19.33 · 24h 직전 22(상한) — 기준선 미만은 열고, 이상은 막는다
        for hours, used, want in ((0.0, 0, False), (0.0, 1, True),
                                  (12.0, 11, False), (12.0, 12, True),
                                  (20.0, 19, False), (20.0, 20, True),
                                  (23.999, 21, False), (23.999, 22, True)):
            with self.subTest(hours=hours, used=used):
                paced, _at = self.paced_at(hours, used)
                self.assertEqual(paced, want, f"{hours}h · {used}회")

    def test_new_day_opens_again(self):
        late = self.day + 86399.0
        self.use(22, late)
        self.assertTrue(self.led.paced(L.CLAUDE_ROUTINE, now=late))
        self.assertFalse(self.led.paced(L.CLAUDE_ROUTINE, now=self.day + 86400 + 60))


@needs_res
class TestPipelinePacing(TestPipelineSkipsOnQuota):
    def test_paced_chatgpt_is_skipped_without_calling_the_worker(self):
        self.bridge(200, '{"claims":[],"next_actions":[]}')
        for _ in range(30):
            self.led.note(L.CHATGPT_BRIDGE, 200, now=self.at(0).timestamp())
        self.fresh_pipeline()
        self.assertEqual(self.run_at(1)["log"][0]["reason"], "quota_paced;skip_now")
        self.assertEqual(self.calls, 0)

    def test_pacing_can_be_turned_off(self):
        self.bridge(200, '{"claims":[],"next_actions":[]}')
        for _ in range(30):
            self.led.note(L.CHATGPT_BRIDGE, 200, now=self.at(0).timestamp())
        self.fresh_pipeline()
        os.environ["FOURAI_CHATGPT_PACE"] = "0"
        try:
            self.run_at(1)
        finally:
            os.environ.pop("FOURAI_CHATGPT_PACE", None)
        self.assertEqual(self.calls, 1)


@needs_res
class TestClaudePacing(TestPipelineSkipsOnQuota):
    """claude 차례 — 오라클 감시가 Fire 로 깨우는 Claude 예약 작업(하루 상한 24, 00:00 KST)을 하루에 고르게.

    2026-12-07: 상한이 14시께 바닥나 15~23시 claude 차례가 매번 30분 시한까지 섰다. 몫을 넘으면 차례를
    열지 않고 바로 넘긴다 — 차례가 열리지 않으니 감시도 Fire 를 보내지 않는다(구독 사용량 0).
    """

    def test_over_share_skips_the_turn_at_once(self):
        t = self.at(0).timestamp()  # 21:00 KST — 오늘 몫 22 × 0.875 + 3 ≈ 22.3
        for _ in range(23):
            self.led.note(L.CLAUDE_ROUTINE, 200, now=t)
        self.fresh_pipeline(skip=("chatgpt",))
        self.assertEqual(self.run_at(1)["log"][0], {"agent": "claude", "status": "skipped", "mode": "timeout",
                                                    "reason": "quota_paced;skip_now"})

    def test_under_share_the_turn_waits_for_the_routine(self):
        self.fresh_pipeline(skip=("chatgpt",))
        log = self.run_at(1)["log"]
        self.assertEqual((log[0]["agent"], log[0]["status"]), ("claude", "waiting"))

    def test_routine_submission_counts_toward_the_share(self):
        from helpers import submission
        raw = submission("claude", created_at=self.at(0).isoformat(timespec="seconds"))
        raw["canonical_sha"] = memory.canonical_sha(self.store.repo())
        sub, errors, _ = schema.validate_submission(raw)
        self.assertEqual(errors, [])
        self.store.add_submissions([sub])
        self.fresh_pipeline(skip=("chatgpt",))
        log = self.run_at(1)["log"]
        self.assertEqual((log[0]["agent"], log[0]["status"]), ("claude", "done"))
        view = self.led.view([L.CLAUDE_ROUTINE], now=self.at(1).timestamp())
        self.assertEqual(view[L.CLAUDE_ROUTINE]["used"], 1)

    def fire_stats(self, fired, day=None, fired_turn=None):
        day = day or self.at(1).astimezone(schema.KST).date().isoformat()
        d = {"day": day, "fired": fired, "blocked": 0, "by_hour": [0] * 24}
        if fired_turn is not None:
            d["fired_turn"] = fired_turn
        (Path(self.store.root) / service.FIRE_STATS).write_text(json.dumps(d), encoding="utf-8")

    def test_fired_turn_is_preferred_over_fired(self):
        """T630: 장애·판 깨우기 Fire 가 fired 를 부풀려도 파이프라인 몫은 turn 발사(fired_turn)만 센다."""
        t = self.at(0).timestamp()
        for _ in range(23):
            self.led.note(L.CLAUDE_ROUTINE, 200, now=t)
        self.fire_stats(25, fired_turn=1)  # turn 1 + 장애 깨우기 24
        self.fresh_pipeline(skip=("chatgpt",))
        log = self.run_at(1)["log"]
        self.assertEqual((log[0]["agent"], log[0]["status"]), ("claude", "waiting"))  # fired 였다면 paced 로 막힘
        view = self.led.view([L.CLAUDE_ROUTINE], now=self.at(1).timestamp())
        self.assertEqual(view[L.CLAUDE_ROUTINE]["used"], 1)

    def test_without_fired_turn_falls_back_to_fired(self):
        """예전 fire-stats.json(종류 구분 없음)은 예전처럼 fired 전부로 센다."""
        t = self.at(0).timestamp()
        for _ in range(23):
            self.led.note(L.CLAUDE_ROUTINE, 200, now=t)
        self.fire_stats(25)
        self.fresh_pipeline(skip=("chatgpt",))
        self.assertEqual(self.run_at(1)["log"][0]["reason"], "quota_paced;skip_now")
        self.assertEqual(self.led.view([L.CLAUDE_ROUTINE], now=self.at(1).timestamp())[L.CLAUDE_ROUTINE]["used"], 25)

    def test_zero_fired_turn_is_used_not_treated_as_missing(self):
        self.fire_stats(3, fired_turn=0)
        self.assertEqual(service.follow_fire_stats(self.store.root, self.led, now=self.at(1).timestamp()), 0)
        self.assertEqual(self.led.view([L.CLAUDE_ROUTINE], now=self.at(1).timestamp())[L.CLAUDE_ROUTINE]["used"], 0)

    def test_skip_timestamp_uses_time_of_skip_not_run_start(self):
        """T630: run 시작(02:04:10) 뒤 중계 호출 18초 → 즉시 스킵은 02:04:28 로 찍혀야 한다(역전 방지)."""
        t = self.at(0).timestamp()
        for _ in range(23):
            self.led.note(L.CLAUDE_ROUTINE, 200, now=t)
        self.fresh_pipeline(skip=("chatgpt",))
        run_start = self.at(1)
        skip_time = run_start + timedelta(seconds=18)
        orig = service._now_pair
        calls = {"n": 0}

        def fake_now(now=None):
            if now is not None:
                return orig(now)
            calls["n"] += 1
            dt = run_start if calls["n"] == 1 else skip_time
            return dt, dt.isoformat(timespec="seconds")

        service._now_pair = fake_now
        try:
            result = service.run_pipeline(self.store, allow_mock=False, keys_path=self.keys)
        finally:
            service._now_pair = orig
        self.assertEqual(result["log"][0]["reason"], "quota_paced;skip_now")
        saved = pipeline.PipelineStore(self.store.root).load()
        self.assertEqual(saved["turns"][1]["completed_at"], skip_time.isoformat(timespec="seconds"))
        self.assertGreater(saved["turns"][1]["completed_at"], saved["turns"][0]["completed_at"])
        self.assertNotEqual(saved["turns"][1]["completed_at"], run_start.isoformat(timespec="seconds"))

    def test_fire_count_replaces_submission_count(self):
        """2026-12-08: 제출 수로 1→16 부풀어 claude 차례가 막혔다 — 감시가 센 Fire 수(실제 구독 사용량)를 따른다."""
        t = self.at(0).timestamp()
        for _ in range(23):
            self.led.note(L.CLAUDE_ROUTINE, 200, now=t)
        self.fire_stats(4)
        self.fresh_pipeline(skip=("chatgpt",))
        log = self.run_at(1)["log"]
        self.assertEqual((log[0]["agent"], log[0]["status"]), ("claude", "waiting"))  # 막히지 않는다
        self.assertEqual(self.led.view([L.CLAUDE_ROUTINE], now=self.at(1).timestamp())[L.CLAUDE_ROUTINE]["used"], 4)

    def test_submission_is_not_counted_again_when_fires_are_known(self):
        from helpers import submission
        raw = submission("claude", created_at=self.at(0).isoformat(timespec="seconds"))
        raw["canonical_sha"] = memory.canonical_sha(self.store.repo())
        sub, errors, _ = schema.validate_submission(raw)
        self.store.add_submissions([sub])
        self.fire_stats(3)
        self.fresh_pipeline(skip=("chatgpt",))
        self.assertEqual(self.run_at(1)["log"][0]["status"], "done")
        self.assertEqual(self.led.view([L.CLAUDE_ROUTINE], now=self.at(1).timestamp())[L.CLAUDE_ROUTINE]["used"], 3)

    def test_yesterdays_fire_stats_are_ignored(self):
        t = self.at(0).timestamp()
        for _ in range(23):
            self.led.note(L.CLAUDE_ROUTINE, 200, now=t)
        self.fire_stats(1, day="2000-01-01")
        self.fresh_pipeline(skip=("chatgpt",))
        self.assertEqual(self.run_at(1)["log"][0]["reason"], "quota_paced;skip_now")

    def test_no_fire_after_one_round_skips_without_waiting_30_minutes(self):
        """2026-12-08 10:04~12:40 KST: 장부는 몫 안이라 차례를 열었는데 감시가 Fire 를 안 보내 매번 30분을 섰다."""
        self.fire_stats(12)
        self.fresh_pipeline(skip=("chatgpt",))
        self.assertEqual(self.run_at(1)["log"][0]["status"], "waiting")
        self.assertEqual(self.run_at(5)["log"][0]["status"], "waiting")  # 한 회차는 기다린다
        self.assertEqual(self.run_at(11)["log"][0], {"agent": "claude", "status": "skipped", "mode": "timeout",
                                                     "reason": "no_fire;skip_now"})

    def test_a_fire_was_sent_so_the_turn_keeps_its_30_minutes(self):
        self.fire_stats(12)
        self.fresh_pipeline(skip=("chatgpt",))
        self.run_at(1)
        self.fire_stats(13)  # 감시가 깨웠다 — 제출이 늦을 뿐
        self.assertEqual(self.run_at(11)["log"][0]["status"], "waiting")
        self.assertTrue(self.run_at(31)["log"][0]["reason"].startswith("overdue>30m"))

    def test_without_fire_stats_the_old_timeout_applies(self):
        self.fresh_pipeline(skip=("chatgpt",))
        self.run_at(1)
        self.assertEqual(self.run_at(11)["log"][0]["status"], "waiting")

    def test_switch_is_per_agent(self):
        self.assertFalse(L.pace_on({"FOURAI_CLAUDE_PACE": "off"}, agent="claude"))
        self.assertTrue(L.pace_on({"FOURAI_CHATGPT_PACE": "0"}, agent="claude"))
        self.assertEqual(self.led.limits[L.CLAUDE_ROUTINE]["window"], "day_kst")


class TestHubInfoRepoTests(unittest.TestCase):
    """1호기만 tests_ok=false — 어느 시험인지 공개 상태에서 보이게(짧게 · 개인정보 치환)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = make_store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_summary_is_short_and_scrubbed(self):
        fleet = self.store.root.parent / "pickle-memory" / "fleet-status.json"
        fleet.parent.mkdir(parents=True)
        mail = "owner" + chr(64) + "example.com"  # 저장소 개인정보 검사에 걸리지 않게 실행 때 만든다
        fleet.write_text(json.dumps({"tests": {
            "ok": False, "ran": 365, "failed": [f"test_{i} (mod.Case) {mail}" for i in range(9)],
            "tail": "x" * 1000 + " FAILED (failures=1)", "nested": {"a": 1}}}), encoding="utf-8")
        info = service.hub_info(self.store)
        rt = info["repo_tests"]
        self.assertEqual((rt["ok"], rt["ran"]), (False, 365))
        self.assertEqual(len(rt["failed"]), 5)
        self.assertNotIn(mail, json.dumps(rt))
        self.assertTrue(rt["tail"].endswith("FAILED (failures=1)"))
        self.assertLessEqual(len(rt["tail"]), 240)
        self.assertNotIn("nested", rt)

    def test_absent_file_adds_nothing(self):
        info = service.hub_info(self.store)
        self.assertNotIn("repo_tests", info or {})


class TestShippedBySelfupdate(unittest.TestCase):
    def test_ledger_is_deployed(self):
        for f in ("ai_hub/ledger.py", "tests/test_ledger.py"):
            self.assertIn(f, SU.DEPLOY_FILES)


if __name__ == "__main__":
    unittest.main()
