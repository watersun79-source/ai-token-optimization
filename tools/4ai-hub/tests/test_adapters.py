# -*- coding: utf-8 -*-
import sys
import tempfile
import unittest
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))

from adapters import anthropic_adapter, base, gemini_adapter, openai_adapter, pickle_adapter  # noqa: E402
from four_ai_hub import schema  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401 — 실제 키 파일을 읽지 않게 격리
from helpers import recent  # noqa: E402

SNIPPETS = [{"src": "HOT.md:4", "text": "HOT 은 2048바이트 이하", "doc": "HOT.md"}]


def keyfile(tmp: str, **kv) -> Path:
    p = Path(tmp) / "keys.env"
    p.write_text("\n".join(f"{k}={v}" for k, v in kv.items()) + "\n", encoding="utf-8")
    return p


class TestBase(unittest.TestCase):
    def test_load_and_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = keyfile(tmp, FOURAI_LIVE="1", GEMINI_API_KEY="x", EMPTY="")
            self.assertTrue(base.live_enabled(p))
            self.assertTrue(base.key_configured("GEMINI_API_KEY", p))
            self.assertFalse(base.key_configured("EMPTY", p))
            self.assertFalse(base.key_configured("NOPE", p))

    def http_error(self, code, body):
        import io
        import urllib.error
        orig = base.urllib.request.urlopen

        def boom(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(body))
        base.urllib.request.urlopen = boom
        self.addCleanup(setattr, base.urllib.request, "urlopen", orig)

    def test_error_kind_is_read_only_when_asked_and_only_as_a_word(self):
        self.http_error(502, b'{"error":"empty_response","detail":"secret text"}')
        self.assertEqual(base.post_json("https://x.invalid", {}, {})[2], "http_502")
        self.assertEqual(base.post_json("https://x.invalid", {}, {}, error_kind=True)[2], "http_502:empty_response")
        self.http_error(502, b'{"error":"Bad Thing: secret"}')
        self.assertEqual(base.post_json("https://x.invalid", {}, {}, error_kind=True)[2], "http_502")
        self.http_error(502, b"not json")
        self.assertEqual(base.post_json("https://x.invalid", {}, {}, error_kind=True)[2], "http_502")

    def test_live_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = keyfile(tmp, GEMINI_API_KEY="x")
            self.assertFalse(base.live_enabled(p))

    def test_extract_json_fenced(self):
        obj = base.extract_json('앞말 ```json\n{"claims":[{"text":"a"}]}\n``` 뒤말')
        self.assertEqual(obj["claims"][0]["text"], "a")

    def test_extract_json_bad(self):
        self.assertIsNone(base.extract_json("JSON 없음"))
        self.assertIsNone(base.extract_json('{"a": 1'))

    def test_instruction_has_contract(self):
        text = base.instruction("질문", "a" * 64, SNIPPETS, "gemini")
        self.assertIn("canonical_sha", text)
        self.assertIn('"claims"', text)
        self.assertIn("개인정보", text)

    def test_instruction_carries_taste_rules(self):
        """TASTE.md(Greg 7단계) — 교차 PASS/FAIL 4문항·브리프 5항목·1페이지 handoff."""
        text = base.instruction("질문", "a" * 64, SNIPPETS, "gemini")
        self.assertIn("PASS/FAIL 4문항", text)
        self.assertIn("Done looks like", text)
        self.assertIn("1페이지 handoff", text)
        self.assertIn(base.SHARED_TURN_RULES, text)
        self.assertLess(len(text), 3000)  # 토큰 절약: 프롬프트가 길어지지 않았는지


class TestLiveAdapters(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keys = keyfile(self.tmp.name, FOURAI_LIVE="1", GEMINI_API_KEY="g",
                            OPENAI_API_KEY="o", ANTHROPIC_API_KEY="c")
        self.saved = base.post_json

    def tearDown(self):
        base.post_json = self.saved
        self.tmp.cleanup()

    def test_gemini_live_parse(self):
        base.post_json = lambda *a, **k: (200, {"candidates": [{"content": {"parts": [
            {"text": '{"claims":[{"key":"k","text":"주장","status":"확정","confidence":0.8,'
                    '"evidence":[{"kind":"doc","ref":"HOT.md:4"}]}],"next_actions":["x"]}'}]}}]}, "")
        out = gemini_adapter.GeminiAdapter(self.keys).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["mode"], "live")
        self.assertEqual(out["claims"][0]["key"], "k")

    def test_openai_live_parse(self):
        base.post_json = lambda *a, **k: (200, {"choices": [{"message": {"content":
            '{"claims":[{"text":"주장","status":"미검증","confidence":0.5}],"next_actions":[]}'}}]}, "")
        out = openai_adapter.OpenAIAdapter(self.keys).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["agent"], "chatgpt")
        self.assertEqual(len(out["claims"]), 1)

    def test_anthropic_live_parse(self):
        base.post_json = lambda *a, **k: (200, {"content": [{"type": "text", "text":
            '{"claims":[{"text":"주장","status":"가설","confidence":0.3}],"next_actions":[]}'}]}, "")
        out = anthropic_adapter.AnthropicAdapter(self.keys).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["agent"], "claude")
        self.assertEqual(out["claims"][0]["status"], "가설")

    def test_http_error_reported_without_secret(self):
        base.post_json = lambda *a, **k: (401, None, "http_401")
        out = gemini_adapter.GeminiAdapter(self.keys).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["error"], "http_401")
        self.assertNotIn("g", str(out.get("error")))

    def test_malformed_json_reported(self):
        base.post_json = lambda *a, **k: (200, {"candidates": [{"content": {"parts": [
            {"text": "그냥 말"}]}}]}, "")
        out = gemini_adapter.GeminiAdapter(self.keys).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["error"], "no_json")

    def test_unavailable_without_live_flag(self):
        p = keyfile(self.tmp.name, GEMINI_API_KEY="g")
        self.assertFalse(gemini_adapter.GeminiAdapter(p).available())
        self.assertIsNone(gemini_adapter.GeminiAdapter(p).propose("q", "a" * 64, SNIPPETS))



class TestOpenAICompatible(unittest.TestCase):
    """무료 플랜 — OpenAI 호환 주소(Groq 등)로 chatgpt 슬롯을 채운다."""

    REPLY = (200, {"choices": [{"message": {"content":
             '{"claims":[{"key":"k","text":"HOT 은 2048바이트 이하를 유지한다","status":"가설","confidence":0.4}],"next_actions":[]}'}}]}, "")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = base.post_json
        self.calls = []

    def tearDown(self):
        base.post_json = self.saved
        self.tmp.cleanup()

    def capture(self, url, body, headers, timeout=None, error_kind=False):
        self.calls.append({"url": url, "body": body, "headers": headers})
        return self.REPLY

    def adapter(self, **kv):
        return openai_adapter.OpenAIAdapter(keyfile(self.tmp.name, FOURAI_LIVE="1", OPENAI_API_KEY="k", **kv))

    def test_default_is_openai(self):
        base.post_json = self.capture
        out = self.adapter().propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(self.calls[0]["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(self.calls[0]["body"]["model"], "gpt-4o-mini")
        self.assertEqual(self.calls[0]["body"]["response_format"], {"type": "json_object"})
        self.assertNotIn("reasoning_effort", self.calls[0]["body"])
        self.assertEqual(out["model"], "gpt-4o-mini")

    def test_groq_free_tier_settings(self):
        base.post_json = self.capture
        out = self.adapter(FOURAI_OPENAI_BASE_URL="https://api.groq.com/openai/v1/",
                           FOURAI_OPENAI_MODEL="openai/gpt-oss-120b",
                           FOURAI_OPENAI_REASONING_EFFORT="low", FOURAI_OPENAI_MAX_TOKENS="2000").propose(
            "q", "a" * 64, SNIPPETS)
        call = self.calls[0]
        self.assertEqual(call["url"], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual((call["body"]["model"], call["body"]["reasoning_effort"], call["body"]["max_tokens"]),
                         ("openai/gpt-oss-120b", "low", 2000))
        self.assertEqual(call["headers"]["Authorization"], "Bearer k")
        self.assertEqual(out["model"], "openai/gpt-oss-120b via api.groq.com")
        sub, errors, _ = schema.validate_submission(dict(out, created_at=recent(-1)))
        self.assertEqual(errors, [])
        self.assertEqual(sub["model"], "openai/gpt-oss-120b via api.groq.com")

    def test_json_mode_can_be_turned_off(self):
        base.post_json = self.capture
        self.adapter(FOURAI_OPENAI_JSON_MODE="0").propose("q", "a" * 64, SNIPPETS)
        self.assertNotIn("response_format", self.calls[0]["body"])

    def test_plain_http_base_url_is_refused(self):
        base.post_json = self.capture
        adapter = self.adapter(FOURAI_OPENAI_BASE_URL="http://example.com/v1")
        self.assertFalse(adapter.available())
        self.assertIsNone(adapter.propose("q", "a" * 64, SNIPPETS))
        self.assertEqual(self.calls, [])

    def test_error_never_carries_url_or_key(self):
        base.post_json = lambda *a, **k: (429, None, "http_429")
        out = self.adapter(FOURAI_OPENAI_BASE_URL="https://api.groq.com/openai/v1").propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["error"], "http_429")
        self.assertNotIn("groq", str(out))

    def test_submission_without_model_has_no_model_key(self):
        sub, errors, _ = schema.validate_submission({
            "agent": "gemini", "created_at": recent(-1), "canonical_sha": "a" * 64,
            "claims": [{"key": "k", "text": "HOT 은 2048바이트 이하를 유지한다", "status": "가설", "confidence": 0.4}]})
        self.assertEqual(errors, [])
        self.assertNotIn("model", sub)


class TestOpenAIBridgeWorkersAI(unittest.TestCase):
    """키가 없을 때 — 브리지 Worker 의 Workers AI 중계(gpt-oss)로 chatgpt 차례를 채운다."""

    BRIDGE = {"FOURAI_BRIDGE_URL": "https://hub.example/", "FOURAI_ORACLE_TOKEN": "oracle-tok"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = base.post_json
        self.calls = []

    def tearDown(self):
        base.post_json = self.saved
        self.tmp.cleanup()

    def capture(self, url, body, headers, timeout=None, error_kind=False):
        self.calls.append({"url": url, "body": body, "headers": headers})
        return TestOpenAICompatible.REPLY

    def adapter(self, **kv):
        return openai_adapter.OpenAIAdapter(keyfile(self.tmp.name, **kv))

    def test_bridge_is_default_without_openai_key(self):
        # 오라클 설치 기본값: FOURAI_LIVE=0, OPENAI_API_KEY 비어 있음, 브리지 설정만 있음.
        base.post_json = self.capture
        adapter = self.adapter(FOURAI_LIVE="0", OPENAI_API_KEY="", **self.BRIDGE)
        self.assertTrue(adapter.available())
        out = adapter.propose("q", "a" * 64, SNIPPETS)
        call = self.calls[0]
        self.assertEqual(call["url"], "https://hub.example/4ai/v1/chat/completions")
        self.assertEqual(call["headers"]["Authorization"], "Bearer oracle-tok")
        self.assertEqual(call["body"]["model"], "@cf/openai/gpt-oss-120b")
        self.assertEqual(call["body"]["response_format"], {"type": "json_object"})
        self.assertEqual(call["body"]["max_tokens"], 2048)
        self.assertEqual((out["mode"], out["model"]), ("live", "openai/gpt-oss-120b via workers-ai"))
        sub, errors, _ = schema.validate_submission(dict(out, created_at=recent(-1)))
        self.assertEqual(errors, [])
        self.assertEqual(sub["model"], "openai/gpt-oss-120b via workers-ai")

    def test_direct_key_wins_over_bridge(self):
        base.post_json = self.capture
        self.adapter(FOURAI_LIVE="1", OPENAI_API_KEY="k", **self.BRIDGE).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(self.calls[0]["url"], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(self.calls[0]["headers"]["Authorization"], "Bearer k")

    def test_key_without_live_flag_falls_back_to_bridge(self):
        base.post_json = self.capture
        self.adapter(FOURAI_LIVE="0", OPENAI_API_KEY="k", **self.BRIDGE).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(self.calls[0]["headers"]["Authorization"], "Bearer oracle-tok")

    def test_switch_off_and_unsafe_bridge(self):
        base.post_json = self.capture
        for kv in ({"FOURAI_BRIDGE_AI": "0", **self.BRIDGE},
                   {"FOURAI_BRIDGE_URL": "http://hub.example", "FOURAI_ORACLE_TOKEN": "t"},
                   {"FOURAI_BRIDGE_URL": "https://hub.example"},
                   {}):
            adapter = self.adapter(**kv)
            self.assertFalse(adapter.available(), kv)
            self.assertIsNone(adapter.propose("q", "a" * 64, SNIPPETS))
        self.assertEqual(self.calls, [])

    def test_model_allowlist(self):
        base.post_json = self.capture
        self.adapter(FOURAI_BRIDGE_AI_MODEL="@cf/openai/gpt-oss-20b", **self.BRIDGE).propose("q", "a" * 64, SNIPPETS)
        self.adapter(FOURAI_BRIDGE_AI_MODEL="@cf/paid/model", **self.BRIDGE).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual([c["body"]["model"] for c in self.calls],
                         ["@cf/openai/gpt-oss-20b", "@cf/openai/gpt-oss-120b"])

    def test_daily_cap_error_carries_no_token_or_url(self):
        # Worker 하루 상한(LLM_DAILY_CAP)은 429 — 허브가 바로 건너뛰도록 daily_cap 으로 낸다.
        base.post_json = lambda *a, **k: (429, None, "http_429")
        out = self.adapter(**self.BRIDGE).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["error"], "daily_cap")
        self.assertNotIn("oracle-tok", str(out))
        self.assertNotIn("hub.example", str(out))

    def test_other_bridge_errors_and_direct_429_keep_http_code(self):
        base.post_json = lambda *a, **k: (502, None, "http_502")
        self.assertEqual(self.adapter(**self.BRIDGE).propose("q", "a" * 64, SNIPPETS)["error"], "http_502")
        # 직접 키(FOURAI_LIVE=1)의 429 는 분당 제한일 수 있어 그대로 둔다 — 시한 안에 다시 부른다.
        base.post_json = lambda *a, **k: (429, None, "http_429")
        out = self.adapter(FOURAI_LIVE="1", OPENAI_API_KEY="k", **self.BRIDGE).propose("q", "a" * 64, SNIPPETS)
        self.assertEqual(out["error"], "http_429")


class TestMockAndPickle(unittest.TestCase):
    def test_mock_is_labeled(self):
        for mod, name in ((gemini_adapter, "gemini"), (openai_adapter, "chatgpt"),
                          (anthropic_adapter, "claude")):
            out = mod.mock_proposal("q", "a" * 64, SNIPPETS)
            self.assertEqual(out["mode"], "mock")
            self.assertEqual(out["agent"], name)
            self.assertIn("[모의]", out["claims"][0]["text"])

    def test_pickle_adapter_uses_repo_docs(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "HOT.md").write_text("# HOT\n- HOT 은 2048바이트 이하\n", encoding="utf-8")
            (repo / "WARM.md").write_text("", encoding="utf-8")
            (repo / "RESTORE.md").write_text("", encoding="utf-8")
            out = pickle_adapter.PickleAdapter(repo).propose("HOT 바이트", "a" * 64)
            self.assertEqual(out["mode"], "local")
            self.assertTrue(out["claims"])
            self.assertEqual(out["claims"][0]["status"], "확정")
            self.assertTrue(out["claims"][0]["evidence"][0]["ref"].startswith("HOT.md"))

    def test_pickle_adapter_without_evidence_stays_hypothesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            for name in ("HOT.md", "WARM.md", "RESTORE.md"):
                (repo / name).write_text("", encoding="utf-8")
            out = pickle_adapter.PickleAdapter(repo).propose("없는 주제", "a" * 64)
            self.assertEqual(out["claims"][0]["status"], "가설")


if __name__ == "__main__":
    unittest.main()
