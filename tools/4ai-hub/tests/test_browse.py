# -*- coding: utf-8 -*-
"""원격 브라우저 작업(four_ai_hub/browse.py) — 밖으로 나가지 않는다(가짜 DNS · 가짜 opener · 가짜 Chromium)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from four_ai_hub import browse as B  # noqa: E402

PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731
OK = lambda url: (True, "")  # noqa: E731


class TestUrlGuard(unittest.TestCase):
    def test_public_http_https_pass(self):
        self.assertEqual(B.url_ok("https://example.com/a?b=1", resolve=PUBLIC), (True, ""))
        self.assertTrue(B.url_ok("http://8.8.8.8/", resolve=PUBLIC)[0])

    def test_private_targets_are_blocked(self):
        for url, why in [("http://169.254.169.254/latest/meta-data", "private_ip"),  # 클라우드 메타데이터
                         ("http://127.0.0.1:8080/", "private_ip"), ("http://10.0.0.5/", "private_ip"),
                         ("http://[::1]/", "private_ip"), ("http://100.64.1.1/", "private_ip"),
                         ("http://localhost/", "private_host"), ("http://x.internal/", "private_host"),
                         ("file:///etc/passwd", "scheme"), ("ftp://example.com/", "scheme"),
                         ("https://user:pw" + "@" + "example.com/", "host"), ("https://example.com:99999/", "port")]:
            self.assertEqual(B.url_ok(url, resolve=PUBLIC), (False, why), url)

    def test_dns_to_private_or_nothing_is_blocked(self):
        self.assertEqual(B.url_ok("https://evil.example/", resolve=lambda h: ["192.168.0.10"]), (False, "private_ip"))
        self.assertEqual(B.url_ok("https://evil.example/", resolve=lambda h: ["8.8.8.8", "10.1.1.1"]),
                         (False, "private_ip"))  # 하나라도 사설이면 막는다
        self.assertEqual(B.url_ok("https://nx.example/", resolve=lambda h: []), (False, "dns"))


class TestHtml(unittest.TestCase):
    def test_text_title_links_and_skipped_blocks(self):
        src = ("<html><head><title> 피클 &amp; 허브 </title><style>.x{}</style></head><body>"
               "<script>var secret=1</script><h1>제목</h1><p>첫 줄<br>둘째 줄</p>"
               "<ul><li>하나</li><li>둘</li></ul><a href='/a'>링크 A</a> <a href='#top'>위로</a>"
               "<a href='https://x.example/b'>B</a><a href='/a'>중복</a><table><tr><td>칸1</td><td>칸2</td></tr></table>"
               "<noscript>enable javascript</noscript></body></html>")
        out = B.html_to_text(src, "https://hub.example/p/")
        self.assertEqual(out["title"], "피클 & 허브")
        self.assertIn("# 제목", out["text"])
        self.assertIn("첫 줄\n둘째 줄", out["text"])
        self.assertIn("- 하나", out["text"])
        self.assertIn("칸1 칸2", out["text"])
        self.assertNotIn("secret", out["text"])
        self.assertNotIn("enable javascript", out["text"])
        self.assertEqual(out["links"], [["링크 A", "https://hub.example/a"], ["B", "https://x.example/b"]])

    def test_broken_html_still_yields_text(self):
        self.assertIn("반쯤", B.html_to_text("<div><p>반쯤 <b>닫힌", "")["text"])


class _Resp(io.BytesIO):
    def __init__(self, body, ctype="text/html; charset=utf-8", status=200, url="https://example.com/"):
        super().__init__(body)
        self.status, self._url = status, url
        self.headers = {"content-type": ctype}

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _Opener:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.seen = resp, exc, []

    def open(self, req, timeout=None):
        self.seen.append((req.full_url, dict(req.header_items())))
        if self.exc:
            raise self.exc
        return self.resp


class TestFetch(unittest.TestCase):
    def test_html_page(self):
        op = _Opener(_Resp("<title>T</title><p>본문 글</p>".encode()))
        out = B.fetch_page("https://example.com/", check=OK, opener=op)
        self.assertTrue(out["ok"])
        self.assertEqual((out["title"], out["text"], out["via"], out["status"]), ("T", "본문 글", "fetch", 200))
        self.assertIn("pickle-4ai", op.seen[0][1].get("User-agent", ""))

    def test_euc_kr_meta_charset(self):
        body = '<meta charset="euc-kr"><p>한글</p>'.encode("euc-kr")
        out = B.fetch_page("https://example.com/", check=OK, opener=_Opener(_Resp(body, ctype="text/html")))
        self.assertEqual(out["text"], "한글")

    def test_plain_text_json_and_unsupported(self):
        out = B.fetch_page("https://example.com/x.json", check=OK,
                           opener=_Opener(_Resp(b'{"a": 1}', ctype="application/json")))
        self.assertEqual(out["text"], '{"a": 1}')
        out = B.fetch_page("https://example.com/x.pdf", check=OK,
                           opener=_Opener(_Resp(b"%PDF", ctype="application/pdf")))
        self.assertEqual(out["error"], "unsupported_type:application/pdf")

    def test_blocked_and_network_errors(self):
        self.assertEqual(B.fetch_page("http://10.0.0.1/", check=lambda u: (False, "private_ip"))["error"],
                         "blocked:private_ip")
        out = B.fetch_page("https://example.com/", check=OK, opener=_Opener(exc=urllib.error.URLError("boom")))
        self.assertEqual(out, {"ok": False, "error": "fetch:boom"})

    def test_http_error_page_is_still_read(self):
        exc = urllib.error.HTTPError("https://example.com/", 404, "nf", {"content-type": "text/html"},
                                     io.BytesIO(b"<p>not here</p>"))
        out = B.fetch_page("https://example.com/", check=OK, opener=_Opener(exc=exc))
        self.assertEqual((out["ok"], out["status"], out["text"]), (True, 404, "not here"))

    def test_redirect_to_private_is_blocked(self):
        h = B._SafeRedirect(lambda u: (False, "private_ip") if "169.254" in u else (True, ""))
        req = mock.Mock()
        with self.assertRaises(urllib.error.URLError):
            h.redirect_request(req, None, 302, "Found", {}, "http://169.254.169.254/")

    def test_size_cap(self):
        op = _Opener(_Resp(b"<p>" + b"a" * 5000 + b"</p>"))
        out = B.fetch_page("https://example.com/", check=OK, opener=op, max_bytes=1000)
        self.assertTrue(out["source_truncated"])
        self.assertLessEqual(out["bytes"], 1000)


class TestRender(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.py = self.tmp / "python"
        self.py.write_text("")
        self.env = {"FOURAI_BROWSER": "1", "FOURAI_BROWSER_PYTHON": str(self.py), "FOURAI_LIGHTPANDA": "0"}
        mem = self.tmp / "meminfo"
        mem.write_text("MemTotal: 960000 kB\nMemAvailable: 600000 kB\n")
        p = mock.patch.dict(os.environ, {"FOURAI_MEMINFO": str(mem)})
        p.start()
        self.addCleanup(p.stop)

    def fake_run(self, payload, rc=0, stderr=""):
        calls = []

        def run(cmd, input=None, **kw):
            calls.append((cmd, json.loads(input), kw))
            return subprocess.CompletedProcess(cmd, rc, stdout="log line\n" + json.dumps(payload) + "\n", stderr=stderr)
        return run, calls

    def test_render_passes_clean_actions_and_tidies(self):
        run, calls = self.fake_run({"ok": True, "text": "a  \n\n\n\nb", "title": "T", "links": []})
        out = B.render_page("https://example.com/", [{"click": "#go"}, {"eval": "bad"}, {"wait": 99999}],
                            check=OK, environ=self.env, run=run)
        self.assertEqual((out["ok"], out["text"], out["via"]), (True, "a\n\nb", "chromium"))
        cmd, job, kw = calls[0]
        self.assertEqual(cmd[0], str(self.py))
        self.assertTrue(cmd[-1].endswith("browser_render.py"))
        self.assertEqual(job["actions"], [{"click": "#go"}, {"wait": 5000}])  # 모르는 동작은 버린다
        self.assertEqual(kw["timeout"], B.RENDER_TIMEOUT_S)

    def test_render_missing_low_memory_timeout_and_garbage(self):
        self.assertEqual(B.render_page("https://e.com/", check=OK, environ={"FOURAI_BROWSER": "0"})["error"],
                         "browser_missing")
        low = self.tmp / "low"
        low.write_text("MemAvailable: 100000 kB\n")
        with mock.patch.dict(os.environ, {"FOURAI_MEMINFO": str(low)}):
            self.assertEqual(B.render_page("https://e.com/", check=OK, environ=self.env)["error"], "low_memory:97MB")

        def slow(*a, **k):
            raise subprocess.TimeoutExpired("x", 1)
        self.assertEqual(B.render_page("https://e.com/", check=OK, environ=self.env, run=slow)["error"],
                         "render_timeout")
        bad = lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Traceback\nboom")  # noqa: E731
        self.assertEqual(B.render_page("https://e.com/", check=OK, environ=self.env, run=bad)["error"],
                         "render_failed:1:boom")

    def lp(self):
        exe = self.tmp / "lightpanda"
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        return {**self.env, "FOURAI_LIGHTPANDA": "1", "FOURAI_LIGHTPANDA_BIN": str(exe)}, str(exe)

    def test_lightpanda_first_then_chromium(self):
        env, exe = self.lp()
        run, calls = self.fake_run({"ok": True, "text": "본문", "via": "lightpanda", "peak_mb": 30})
        out = B.render_page("https://example.com/", check=OK, environ=env, run=run)
        self.assertEqual((out["via"], out["peak_mb"]), ("lightpanda", 30))
        job = calls[0][1]
        self.assertEqual((job["engines"], job["lightpanda"]), (["lightpanda", "chromium"], exe))
        # 꺼 두면 예전처럼 Chromium 만
        run, calls = self.fake_run({"ok": True, "text": "본문"})
        B.render_page("https://example.com/", check=OK, environ=self.env, run=run)
        self.assertEqual(calls[0][1]["engines"], ["chromium"])
        self.assertNotIn("lightpanda", calls[0][1])

    def test_low_memory_leaves_only_lightpanda(self):
        env, _ = self.lp()
        mid = self.tmp / "mid"
        mid.write_text("MemAvailable: 153600 kB\n")  # 150MB — Chromium 은 못 띄우고 Lightpanda 는 된다
        run, calls = self.fake_run({"ok": True, "text": "본문", "via": "lightpanda"})
        with mock.patch.dict(os.environ, {"FOURAI_MEMINFO": str(mid)}):
            self.assertTrue(B.render_page("https://e.com/", check=OK, environ=env, run=run)["ok"])
            self.assertEqual(calls[0][1]["engines"], ["lightpanda"])
        low = self.tmp / "low"
        low.write_text("MemAvailable: 100000 kB\n")
        with mock.patch.dict(os.environ, {"FOURAI_MEMINFO": str(low)}):
            self.assertEqual(B.render_page("https://e.com/", check=OK, environ=env, run=run)["error"],
                             "low_memory:97MB")

    def test_lightpanda_state(self):
        venv = self.tmp / "venv"
        (venv / "bin").mkdir(parents=True)
        env = {"FOURAI_BROWSER_VENV": str(venv)}
        self.assertEqual(B.lightpanda_state({**env, "FOURAI_LIGHTPANDA": "0"}), "off")
        self.assertEqual(B.lightpanda_state(env), "missing")
        (venv / "lightpanda.status").write_text("unsupported:glibc_2.31<2.35\n")
        self.assertEqual(B.lightpanda_state(env), "unsupported:glibc_2.31<2.35")
        (venv / "lightpanda.status").write_text("ok 1.0.7\n")  # 됐다더니 파일이 없다 — 다시 깔아야 한다
        self.assertEqual(B.lightpanda_state(env), "missing")
        exe = venv / "bin" / "lightpanda"
        exe.write_text("")
        self.assertEqual(B.lightpanda_state(env), "missing")  # 실행 권한이 없으면 없는 것
        exe.chmod(0o755)
        self.assertEqual(B.lightpanda_state(env), "ready")
        self.assertEqual(B.lightpanda_bin(env), str(exe))

    def test_install_script_pins_the_same_version(self):
        sh = (Path(B.__file__).resolve().parents[1] / "browser_install.sh").read_text(encoding="utf-8")
        self.assertIn(f'LP_VERSION="{B.LIGHTPANDA_VERSION}"', sh)
        self.assertEqual(sh.count("sha="), 2)  # x86_64 · aarch64 둘 다 해시로 확인

    def test_clean_actions_limits(self):
        acts = [{"click": "a"}] * 20
        self.assertEqual(len(B.clean_actions(acts)), B.MAX_ACTIONS)
        self.assertEqual(B.clean_actions("nope"), [])
        self.assertEqual(B.clean_actions([{"fill": ["#q", "x" * 5000]}])[0]["fill"][1], "x" * 2000)


class TestRunBrowse(unittest.TestCase):
    def test_auto_uses_fetch_when_page_has_text(self):
        fetch = lambda url: {"ok": True, "text": "x" * 500, "via": "fetch"}  # noqa: E731
        render = mock.Mock()
        self.assertEqual(B.run_browse({"url": "https://e.com"}, fetch=fetch, render=render)["via"], "fetch")
        render.assert_not_called()

    def test_short_static_page_stays_on_fetch_but_app_shell_renders(self):
        render = mock.Mock(return_value={"ok": True, "text": "app", "via": "chromium"})
        out = B.run_browse({"url": "https://e.com"}, fetch=lambda u: {"ok": True, "text": "짧은 글", "via": "fetch"},
                           render=render)
        self.assertEqual(out["via"], "fetch")
        render.assert_not_called()
        shell = B.fetch_page("https://e.com/", check=OK, opener=_Opener(_Resp(b"<div id=root></div><script src=a.js></script>")))
        self.assertTrue(shell["app_shell"])
        self.assertTrue(B.needs_render(shell))

    def test_auto_falls_to_chromium_for_js_pages(self):
        fetch = lambda url: {"ok": True, "text": "Loading", "js_hint": True, "via": "fetch"}  # noqa: E731
        render = lambda url, actions, environ=None: {"ok": True, "text": "real", "via": "chromium"}  # noqa: E731
        self.assertEqual(B.run_browse({"url": "https://e.com"}, fetch=fetch, render=render)["text"], "real")

    def test_auto_keeps_fetch_result_when_chromium_fails(self):
        fetch = lambda url: {"ok": True, "text": "short", "app_shell": True, "via": "fetch"}  # noqa: E731
        render = lambda url, actions, environ=None: {"ok": False, "error": "browser_missing"}  # noqa: E731
        out = B.run_browse({"url": "https://e.com"}, fetch=fetch, render=render)
        self.assertEqual(out["text"], "short")
        self.assertIn("browser_missing", out["note"])

    def test_actions_force_render_and_render_falls_back_without_actions(self):
        render = mock.Mock(return_value={"ok": True, "via": "chromium"})
        B.run_browse({"url": "https://e.com", "mode": "fetch", "actions": [{"click": "a"}]},
                     fetch=mock.Mock(), render=render)
        render.assert_called_once()
        fetch = lambda url, timeout=None: {"ok": True, "text": "t", "via": "fetch"}  # noqa: E731
        out = B.run_browse({"url": "https://e.com", "mode": "render"}, fetch=fetch,
                           render=lambda u, a, environ=None: {"ok": False, "error": "browser_missing"})
        self.assertEqual(out["via"], "fetch")

    def test_render_failure_falls_back_to_fetch_within_the_relay_budget(self):
        seen = {}

        def fetch(url, timeout=None):
            seen["timeout"] = timeout
            return {"ok": True, "text": "서버가 그린 글", "via": "fetch"}
        failed = lambda u, a, environ=None: {"ok": False, "error": "chromium:Page.goto: Timeout 15000ms exceeded."}  # noqa: E731
        t = [100.0]

        def slow(u, a, environ=None):
            t[0] += 30
            return failed(u, a)
        out = B.run_browse({"url": "https://e.com", "mode": "render"}, fetch=fetch, render=slow, clock=lambda: t[0])
        self.assertEqual(out["via"], "fetch")
        self.assertIn("render 실패", out["note"])
        self.assertLessEqual(seen["timeout"], B.JOB_BUDGET_S - 30)  # 중계가 기다리는 50초를 넘기지 않게
        # 시한을 다 쓴 실패(render_timeout 45초)면 받기를 더 붙이지 않고 그대로 실패를 돌려준다
        t[0] = 0.0

        def timed_out(u, a, environ=None):
            t[0] += 45
            return {"ok": False, "error": "render_timeout"}
        fetch2 = mock.Mock()
        out = B.run_browse({"url": "https://e.com", "mode": "render"}, fetch=fetch2, render=timed_out,
                           clock=lambda: t[0])
        self.assertEqual(out["error"], "render_timeout")
        fetch2.assert_not_called()
        # 막힌 주소 · 클릭 같은 동작이 있으면 대신 받지 않는다
        out = B.run_browse({"url": "https://e.com", "mode": "render"}, fetch=fetch2,
                           render=lambda u, a, environ=None: {"ok": False, "error": "blocked:private_ip"})
        self.assertEqual(out["error"], "blocked:private_ip")
        fetch2.assert_not_called()

    def test_partial_render_with_little_text_takes_the_longer_fetch(self):
        partial = lambda u, a, environ=None: {"ok": True, "partial": True, "text": "Skip to content", "via": "chromium"}  # noqa: E731
        fetch = lambda url, timeout=None: {"ok": True, "text": "x" * 900, "via": "fetch"}  # noqa: E731
        out = B.run_browse({"url": "https://e.com", "mode": "render"}, fetch=fetch, render=partial)
        self.assertEqual((out["via"], len(out["text"])), ("fetch", 900))
        full = lambda u, a, environ=None: {"ok": True, "partial": True, "text": "y" * 400, "via": "chromium"}  # noqa: E731
        fetch2 = mock.Mock()
        self.assertEqual(B.run_browse({"url": "https://e.com", "mode": "render"}, fetch=fetch2, render=full)["via"],
                         "chromium")
        fetch2.assert_not_called()  # 충분히 읽혔으면 다시 받지 않는다

    def test_short_static_page_with_an_analytics_script_is_not_an_app_shell(self):
        page = (b"<!doctype html><html><head><title>Example Domain</title></head><body><p>This domain is for use in "
                b"documentation examples without needing permission. This is not a service.</p>"
                b"<script src=/s.js></script></body></html>")
        res = B.fetch_page("https://e.com/", check=OK, opener=_Opener(_Resp(page)))
        self.assertFalse(res["app_shell"])
        self.assertFalse(B.needs_render(res))
        for shell in (b"<div id=\"__next\"></div><p>Loading your workspace and settings, please wait a moment.</p>"
                      b"<script src=a.js></script>", b"<body><p>Hi</p><script>boot()</script></body>"):
            self.assertTrue(B.fetch_page("https://e.com/", check=OK, opener=_Opener(_Resp(shell)))["app_shell"], shell)


if __name__ == "__main__":
    unittest.main()


class TestRenderEnginePick(unittest.TestCase):
    """browser_render.py 의 엔진 고르기 규칙 — Playwright 없이 import 된다."""

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.R = importlib.import_module("browser_render")

    def test_fallback_reason(self):
        f = self.R.fallback_reason
        self.assertEqual(f({"ok": False, "error": "lightpanda_start:1:"}, False), "error")
        self.assertEqual(f({"ok": True, "partial": True, "text": "x" * 500}, False), "partial")
        self.assertEqual(f({"ok": True, "text": "  짧다 "}, False), "empty")
        self.assertIsNone(f({"ok": True, "text": "x" * 500}, False))
        # 동작을 이미 했으면(보내기가 두 번 될 수 있다) 실패여도 다시 열지 않는다
        self.assertIsNone(f({"ok": False, "error": "x"}, True))

    def test_better(self):
        b = self.R.better
        ok_short, ok_long, bad = {"ok": True, "text": "ab"}, {"ok": True, "text": "abcd"}, {"ok": False}
        self.assertIs(b(None, bad), bad)
        self.assertIs(b(bad, ok_short), ok_short)
        self.assertIs(b(ok_short, bad), ok_short)
        self.assertIs(b(ok_long, ok_short), ok_long)
        self.assertIs(b(ok_short, ok_long), ok_long)

    def test_lightpanda_cmd(self):
        cmd = self.R.lightpanda_cmd("/x/lightpanda", 9333, 30, environ={}, which=lambda n: "/usr/bin/timeout")
        self.assertEqual(cmd[:4], ["timeout", "-k", "2", "30"])  # 이 프로세스가 죽어도 고아로 남지 않는다
        for flag in ("--block-private-networks", "--host", "127.0.0.1", "--port", "9333", "serve"):
            self.assertIn(flag, cmd)
        bare = self.R.lightpanda_cmd("/x/lightpanda", 9333, 1, environ={"FOURAI_LIGHTPANDA_ARGS": "--http-proxy p"},
                                     which=lambda n: None)
        self.assertEqual(bare[0], "/x/lightpanda")
        self.assertEqual(bare[-2:], ["--http-proxy", "p"])
