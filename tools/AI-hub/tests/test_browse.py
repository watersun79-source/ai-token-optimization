# -*- coding: utf-8 -*-
"""원격 브라우저 작업(ai_hub/browse.py) — 밖으로 나가지 않는다(가짜 DNS · 가짜 opener · 가짜 Chromium)."""
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from ai_hub import browse as B  # noqa: E402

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


class TestDocToMarkdown(unittest.TestCase):
    """2026-12-24: PDF · docx · xlsx · pptx 는 MarkItDown(하위 프로세스)으로 글이 된다 — 없으면 예전 그대로."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.venv = Path(tmp.name) / "venv"
        (self.venv / "md" / "bin").mkdir(parents=True)
        self.env = {"FOURAI_BROWSER_VENV": str(self.venv)}

    def ready(self):
        (self.venv / "md" / "bin" / "python").write_text("")
        (self.venv / "md" / "markitdown.status").write_text(f"ok {B.MARKITDOWN_VERSION}\n")
        return self.env

    def test_state_and_python(self):
        self.assertEqual(B.markitdown_state(self.env), "missing")
        (self.venv / "md" / "markitdown.status").write_text("pip_failed\n")
        self.assertEqual(B.markitdown_state(self.env), "pip_failed")
        (self.venv / "md" / "markitdown.status").write_text("ok 0.1.10\n")  # 됐다더니 파이썬이 없다
        self.assertEqual(B.markitdown_state(self.env), "missing")
        env = self.ready()
        self.assertEqual(B.markitdown_state(env), "ready")
        self.assertEqual(B.markitdown_python(env), str(self.venv / "md" / "bin" / "python"))
        self.assertEqual(B.markitdown_state({**env, "FOURAI_MARKITDOWN": "0"}), "off")
        self.assertIsNone(B.markitdown_python({**env, "FOURAI_MARKITDOWN": "off"}))

    def test_doc_kind(self):
        self.assertEqual(B.doc_kind("application/pdf; qs=1", "https://e.com/a"), ("application/pdf", ".pdf"))
        self.assertEqual(B.doc_kind("application/octet-stream", "https://e.com/r/Report.DOCX?x=1"),
                         (B.DOC_EXT_TYPES[".docx"], ".docx"))
        self.assertIsNone(B.doc_kind("text/html", "https://e.com/a.pdf"))   # 형식이 말하면 형식대로
        self.assertIsNone(B.doc_kind("application/zip", "https://e.com/a.pdf"))

    def test_pdf_becomes_markdown_and_never_goes_to_render(self):
        env, seen = self.ready(), []

        def convert(body, mime, ext, environ=None):
            seen.append((body, mime, ext))
            return {"ok": True, "title": "제목", "text": "# 보고서\n\n\n\n본문"}

        op = _Opener(_Resp(b"%PDF-1.4 ...", ctype="application/pdf", url="https://e.com/r.pdf"))
        out = B.fetch_page("https://e.com/r.pdf", check=OK, opener=op, environ=env, convert=convert)
        self.assertEqual(seen, [(b"%PDF-1.4 ...", "application/pdf", ".pdf")])
        self.assertEqual((out["ok"], out["via"], out["doc"], out["title"]), (True, "fetch+markitdown", "pdf", "제목"))
        self.assertEqual(out["text"], "# 보고서\n\n본문")
        self.assertFalse(B.needs_render(out))
        self.assertFalse(B.needs_render({**out, "text": ""}))   # 빈 문서라도 Chromium 을 띄우지 않는다

    def test_openxml_is_not_decoded_as_text(self):
        # 형식 이름의 'openxmlformats' 에 'xml' 이 들어 있다 — 예전에는 zip 바이트를 글로 풀었다
        ctype = B.DOC_EXT_TYPES[".xlsx"]
        out = B.fetch_page("https://e.com/a.xlsx", check=OK, opener=_Opener(_Resp(b"PK\x03\x04zip", ctype=ctype)),
                           environ=self.env)
        self.assertEqual(out["error"], f"unsupported_type:{ctype[:60]}")
        out = B.fetch_page("https://e.com/a.xlsx", check=OK, opener=_Opener(_Resp(b"PK\x03\x04zip", ctype=ctype)),
                           environ=self.ready(), convert=lambda *a, **k: {"ok": True, "text": "| a |"})
        self.assertEqual((out["doc"], out["text"]), ("xlsx", "| a |"))

    def test_missing_off_failed_and_too_large(self):
        pdf = _Resp(b"%PDF", ctype="application/pdf")
        boom = lambda *a, **k: self.fail("바꾸면 안 된다")  # noqa: E731
        self.assertEqual(B.fetch_page("https://e.com/a.pdf", check=OK, opener=_Opener(pdf), environ=self.env,
                                      convert=boom)["error"], "unsupported_type:application/pdf")
        env = self.ready()
        off = {**env, "FOURAI_MARKITDOWN": "0"}
        self.assertEqual(B.fetch_page("https://e.com/a.pdf", check=OK, opener=_Opener(_Resp(b"%PDF", "application/pdf")),
                                      environ=off, convert=boom)["error"], "unsupported_type:application/pdf")
        out = B.fetch_page("https://e.com/a.pdf", check=OK, opener=_Opener(_Resp(b"%PDF", "application/pdf")),
                           environ=env, convert=lambda *a, **k: {"ok": False, "error": "doc_timeout"})
        self.assertEqual((out["ok"], out["error"], out["status"]), (False, "doc_timeout", 200))
        with mock.patch.object(B, "DOC_BYTES", 10):
            out = B.fetch_page("https://e.com/a.pdf", check=OK, opener=_Opener(_Resp(b"%PDF" + b"x" * 50,
                               "application/pdf")), environ=env, max_bytes=10, convert=boom)
        self.assertTrue(out["error"].startswith("doc_too_large"))

    def test_convert_doc_guards(self):
        self.assertEqual(B.convert_doc(b"x", "application/pdf", ".pdf", environ=self.env)["error"],
                         "markitdown_missing")
        env = self.ready()
        with mock.patch.object(B, "mem_available_mb", return_value=100):
            self.assertEqual(B.convert_doc(b"x", "application/pdf", ".pdf", environ=env)["error"], "low_memory:100MB")

    def test_convert_doc_child_env_has_no_secrets(self):
        env = {**self.ready(), "FOURAI_MARKITDOWN_PYTHON": sys.executable}
        fake = mock.Mock()
        fake.communicate.return_value = (b'{"ok": true, "title": "", "text": "hi"}', b"")
        fake.pid, fake.returncode = 999999, 0
        with mock.patch.dict(os.environ, {"FOURAI_ORACLE_TOKEN": "tok-secret"}), \
                mock.patch.object(B.subprocess, "Popen", return_value=fake) as po, \
                mock.patch.object(B, "_killpg"):
            out = B.convert_doc(b"%PDF", "application/pdf", ".pdf", environ=env)
        self.assertEqual((out["ok"], out["text"]), (True, "hi"))
        kw = po.call_args.kwargs
        self.assertNotIn("FOURAI_ORACLE_TOKEN", kw["env"])
        self.assertEqual(set(kw["env"]), {"PATH", "HOME", "LANG"})
        self.assertTrue(kw["start_new_session"])
        self.assertEqual(po.call_args.args[0][:3], [sys.executable, "-I", "-c"])

    def test_convert_doc_timeout_and_bad_output(self):
        env = {**self.ready(), "FOURAI_MARKITDOWN_PYTHON": sys.executable}
        fake = mock.Mock(pid=999999, returncode=1)
        fake.communicate.side_effect = [subprocess.TimeoutExpired("py", 1), (b"", b"")]
        with mock.patch.object(B.subprocess, "Popen", return_value=fake), mock.patch.object(B, "_killpg") as kp:
            self.assertEqual(B.convert_doc(b"%PDF", "application/pdf", ".pdf", environ=env)["error"], "doc_timeout")
        kp.assert_called_once_with(999999)
        fake = mock.Mock(pid=999999, returncode=1)
        fake.communicate.return_value = (b"", b"Traceback\nValueError: nope")
        with mock.patch.object(B.subprocess, "Popen", return_value=fake), mock.patch.object(B, "_killpg"):
            self.assertEqual(B.convert_doc(b"%PDF", "application/pdf", ".pdf", environ=env)["error"],
                             "doc_failed:1:ValueError: nope")

    def test_install_script_pins_markitdown(self):
        sh = (Path(B.__file__).resolve().parents[1] / "browser_install.sh").read_text(encoding="utf-8")
        self.assertIn(f'MD_VERSION="{B.MARKITDOWN_VERSION}"', sh)
        self.assertIn('"markitdown[pdf,docx,xlsx,pptx]==$MD_VERSION"', sh)

    @unittest.skipUnless(os.environ.get("FOURAI_TEST_MARKITDOWN_PYTHON"), "실제 MarkItDown venv 가 있을 때만(수동)")
    def test_real_markitdown_docx(self):
        import zipfile
        buf = io.BytesIO()
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
                       'package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxml'
                       'formats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                       '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                       'officedocument.wordprocessingml.document.main+xml"/></Types>')
            z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                       'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                       'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
            z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document xmlns:w="{ns}"><w:body><w:p><w:r>'
                       '<w:t>안녕 문서</w:t></w:r></w:p></w:body></w:document>')
        env = {"FOURAI_MARKITDOWN_PYTHON": os.environ["FOURAI_TEST_MARKITDOWN_PYTHON"]}
        out = B.convert_doc(buf.getvalue(), B.DOC_EXT_TYPES[".docx"], ".docx", environ=env)
        self.assertTrue(out["ok"], out)
        self.assertIn("안녕 문서", out["text"])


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


class FakeErr(Exception):
    pass


class FakeFrame:
    pass


class FakePage:
    """Playwright 없이 _browse · _snapshot · _settle 을 본다 — 엔터가 페이지를 늦게 넘기는 경우를 흉내 낸다."""

    def __init__(self, snaps, nav_after_press=False, url="https://a.example/", screenshot_bytes=b"\x89PNG\r\n\x1a\nfake",
                 fail_on=None):
        self.main_frame = FakeFrame()
        self.url = url
        self.handlers = {}
        self.snaps = list(snaps)          # evaluate 가 차례로 돌려줄 것(예외면 던진다)
        self.calls = []
        self.nav_after_press = nav_after_press
        self.keyboard = self
        self.mouse = self
        self.screenshot_bytes = screenshot_bytes
        self.fail_on = set(fail_on or [])

    # 이벤트
    def on(self, ev, fn):
        self.handlers.setdefault(ev, []).append(fn)

    def fire(self, ev, arg):
        for fn in self.handlers.get(ev, []):
            fn(arg)

    # Playwright 흉내
    def set_default_timeout(self, ms):
        pass

    def goto(self, url, wait_until=None, timeout=None):
        self.calls.append(("goto", url))
        return type("R", (), {"status": 200})()

    def wait_for_load_state(self, state, timeout=None):
        self.calls.append(("load", state))

    def wait_for_event(self, ev, predicate=None, timeout=None):
        self.calls.append(("event", ev))
        self.url = "https://a.example/result"
        self.fire("framenavigated", self.main_frame)

    def fill(self, sel, text):
        self.calls.append(("fill", sel))

    def click(self, sel):
        self.calls.append(("click", sel))
        if "click" in self.fail_on:
            raise FakeErr("Timeout 8000ms exceeded waiting for selector")

    def type(self, text):
        self.calls.append(("type", text))

    def select_option(self, sel, val):
        self.calls.append(("select", sel, val))

    def wheel(self, dx, dy):
        self.calls.append(("wheel", dy))

    def screenshot(self, type=None, full_page=False, timeout=None):
        self.calls.append(("screenshot", type))
        return self.screenshot_bytes

    def press(self, key):
        self.calls.append(("press", key))
        if self.nav_after_press:
            req = type("Q", (), {"is_navigation_request": lambda s: True})()
            req.frame = self.main_frame
            self.fire("request", req)    # 요청만 떠났다 — 새 문서는 아직

    def wait_for_timeout(self, ms):
        pass

    def evaluate(self, js, arg=None):
        x = self.snaps.pop(0)
        if isinstance(x, Exception):
            raise x
        return x


class TestRenderNavigation(unittest.TestCase):
    """2026-12-13: 입력 → 엔터 → 1.5초면 Lightpanda 는 옛 페이지 글, Chromium 은 'context destroyed' 로 통째 실패."""

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.R = importlib.import_module("browser_render")

    def job(self):
        return {"url": "https://a.example/", "actions": [{"fill": ["input", "x"]}, {"press": "Enter"}, {"wait": 300}]}

    def test_waits_for_new_document_when_enter_navigates(self):
        page = FakePage([["https://a.example/result", "Result", "RESULT TEXT", []]], nav_after_press=True)
        out = self.R._browse(page, self.job(), time.time() + 30, {"acted": False}, FakeErr)
        self.assertEqual(out["text"], "RESULT TEXT")
        self.assertEqual(out["final_url"], "https://a.example/result")
        self.assertEqual(out["navigated"], 1)
        self.assertIn(("event", "framenavigated"), page.calls)
        self.assertIn(("load", "domcontentloaded"), page.calls[page.calls.index(("event", "framenavigated")):])

    def test_rereads_when_page_moved_while_reading(self):
        # 요청 이벤트를 안 주는 엔진: 읽은 글은 옛 문서(주소 /) 인데 그 사이 page.url 이 바뀌었다 → 한 번 더 읽는다
        page = FakePage([["https://a.example/", "Main", "MAIN TEXT", []],
                         ["https://a.example/result", "Result", "RESULT TEXT", []]])
        orig = page.evaluate

        def evaluate(js, arg=None):
            r = orig(js, arg)
            page.url = "https://a.example/result"
            return r
        page.evaluate = evaluate
        out = self.R._browse(page, self.job(), time.time() + 30, {"acted": False}, FakeErr)
        self.assertEqual(out["text"], "RESULT TEXT")
        self.assertEqual(out["title"], "Result")

    def test_snapshot_retries_after_context_destroyed(self):
        page = FakePage([FakeErr("Execution context was destroyed"), ["https://a.example/r", "R", "OK", [["t", "h"]]]])
        snap = self.R._snapshot(page, 10, time.time() + 30, FakeErr)
        self.assertEqual((snap["href"], snap["text"], snap["links"]), ("https://a.example/r", "OK", [["t", "h"]]))
        page = FakePage([FakeErr("x"), FakeErr("y"), FakeErr("z")])
        with self.assertRaises(FakeErr):
            self.R._snapshot(page, 10, time.time() + 30, FakeErr)

    def test_no_actions_no_extra_waits(self):
        page = FakePage([["https://a.example/", "A", "TEXT", []]])
        out = self.R._browse(page, {"url": "https://a.example/"}, time.time() + 30, {"acted": False}, FakeErr)
        self.assertEqual(out["text"], "TEXT")
        self.assertNotIn("navigated", out)
        self.assertNotIn(("event", "framenavigated"), page.calls)


class TestRenderActions(unittest.TestCase):
    """T16 browse_act — type · click · screenshot · 구조화 실패 · 동작 시한 · 정리."""

    @classmethod
    def setUpClass(cls):
        import importlib
        cls.R = importlib.import_module("browser_render")

    def test_type_click_and_screenshot_return_structured_result(self):
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 40
        page = FakePage([["https://a.example/after", "After", "AFTER TEXT", []]],
                        url="https://a.example/after", screenshot_bytes=png)
        job = {"url": "https://a.example/",
               "actions": [{"type": ["#email", "a@b.c"]}, {"click": "#next"}, {"screenshot": True}]}
        state = {"acted": False}
        out = self.R._browse(page, job, time.time() + 30, state, FakeErr)
        self.assertEqual(out["text"], "AFTER TEXT")
        self.assertTrue(state["acted"])
        self.assertEqual([r["action"] for r in out["actions_result"]], ["type", "click", "screenshot"])
        self.assertTrue(all(r["ok"] for r in out["actions_result"]))
        self.assertEqual(out["screenshot"]["mime"], "image/png")
        self.assertEqual(out["screenshot"]["bytes"], len(png))
        self.assertEqual(base64.b64decode(out["screenshot"]["b64"]), png)
        self.assertIn(("click", "#email"), page.calls)
        self.assertIn(("type", "a@b.c"), page.calls)
        self.assertNotIn("action_error", out)

    def test_failed_action_stops_and_reports_structured_error(self):
        page = FakePage([["https://a.example/", "A", "TEXT", []]], fail_on={"click"})
        job = {"url": "https://a.example/", "actions": [{"click": "#missing"}, {"type": ["#q", "x"]}]}
        state = {"acted": False}
        out = self.R._browse(page, job, time.time() + 30, state, FakeErr)
        self.assertEqual(out["actions_stopped"], "action_failed")
        self.assertEqual(out["action_error"]["index"], 0)
        self.assertEqual(out["action_error"]["action"], "click")
        self.assertIn("Timeout", out["action_error"]["error"])
        self.assertEqual(len(out["actions_result"]), 1)
        self.assertFalse(out["actions_result"][0]["ok"])
        self.assertEqual([c for c in page.calls if c[0] == "type"], [])   # 실패 뒤 단계는 실행하지 않는다
        self.assertTrue(state["acted"])   # 시도했으니 다른 엔진으로 다시 하지 않는다
        self.assertTrue(out["actions_done"][0].startswith("click:fail:"))

    def test_action_budget_stops_before_touching_page(self):
        page = FakePage([["https://a.example/", "A", "TEXT", []]])
        job = {"url": "https://a.example/", "actions": [{"click": "#go"}]}
        out = self.R._browse(page, job, time.time() + 3.5, {"acted": False}, FakeErr)
        self.assertEqual(out["actions_stopped"], "action_budget")
        self.assertEqual(out["actions_done"], [])
        self.assertEqual([c for c in page.calls if c[0] in ("click", "type")], [])

    def test_context_and_browser_are_closed_on_error(self):
        class Ctx:
            def __init__(self):
                self.closed = False

            def route(self, *a):
                pass

            def new_page(self):
                return object()

            def close(self):
                self.closed = True

        class Browser:
            def __init__(self, ctx):
                self.ctx, self.closed = ctx, False

            def new_context(self, **kw):
                return self.ctx

            def close(self):
                self.closed = True

        ctx, br = Ctx(), None
        br = Browser(ctx)
        p = types.SimpleNamespace(chromium=types.SimpleNamespace(launch=lambda **kw: br))
        orig = self.R._browse
        self.R._browse = mock.Mock(side_effect=FakeErr("boom"))
        try:
            out = self.R._chromium(p, {"url": "https://a.example/"}, lambda r: None, time.time() + 30,
                                   {"acted": False}, FakeErr)
        finally:
            self.R._browse = orig
        self.assertFalse(out["ok"])
        self.assertIn("chromium:boom", out["error"])
        self.assertTrue(ctx.closed)
        self.assertTrue(br.closed)


class TestActionValidation(unittest.TestCase):
    """T16 — MCP 경계의 엄격한 actions 검사(허용 목록 · 최대 단계 · 시한 상한 · SSRF 유지)."""

    def test_valid_actions_all_kinds(self):
        acts = [{"click": "#go"}, {"fill": ["#q", "질문"]}, {"type": ["#p", "secret"]},
                {"press": "Enter"}, {"wait": 500}, {"scroll": 2}, {"select": ["#s", "v"]}]
        out, err = B.validate_actions(acts)
        self.assertEqual(err, "")
        self.assertEqual(out, acts)
        self.assertEqual(B.validate_actions([{"screenshot": True}]), ([{"screenshot": True}], ""))

    def test_too_many_actions_rejected(self):
        out, err = B.validate_actions([{"click": "#a"}] * (B.MAX_ACTIONS + 1))
        self.assertEqual(out, [])
        self.assertTrue(err.startswith("too_many_actions"), err)

    def test_unknown_and_malformed_actions_rejected(self):
        cases = {
            "bad_actions:0:unknown": [{"eval": "document.cookie"}],
            "bad_actions:0:shape": [{"click": "#a", "fill": ["#b", "x"]}],
            "bad_actions:0:click": [{"click": ""}],
            "bad_actions:0:fill": [{"fill": ["#only-selector"]}],
            "bad_actions:0:type": [{"type": ["#q", 123]}],
            "bad_actions:0:press": [{"press": ""}],
            "bad_actions:0:scroll": [{"scroll": 0}],
            "bad_actions:0:select": [{"select": ["#s"]}],
            "bad_actions:0:screenshot": [{"screenshot": "yes"}],
            "bad_actions:not_list": "nope",
        }
        for want, acts in cases.items():
            self.assertEqual(B.validate_actions(acts)[1], want, acts)
        self.assertEqual(B.validate_actions([{"wait": True}])[1], "bad_actions:0:wait")
        self.assertEqual(B.validate_actions([{"wait": B.MAX_ACTION_WAIT_MS + 1}])[1], "bad_actions:0:wait")

    def test_limits_on_total_wait_and_screenshots(self):
        self.assertTrue(B.validate_actions([{"wait": 3000}, {"wait": 3000}, {"wait": 5000}])[1]
                        .startswith("actions_too_slow"))
        self.assertTrue(B.validate_actions([{"screenshot": True}, {"screenshot": True}])[1]
                        .startswith("too_many_screenshots"))

    def test_run_browse_rejects_bad_actions_before_touching_network(self):
        for acts, want in [([{"eval": "x"}], "bad_actions:0:unknown"),
                           ([{"click": "a"}] * (B.MAX_ACTIONS + 1), "too_many_actions")]:
            fetch, render = mock.Mock(), mock.Mock()
            out = B.run_browse({"url": "https://e.com", "actions": acts}, fetch=fetch, render=render)
            self.assertEqual(out["ok"], False)
            self.assertTrue(out["error"].startswith(want), out)
            fetch.assert_not_called()
            render.assert_not_called()

    def test_run_browse_passes_valid_actions_to_render(self):
        render = mock.Mock(return_value={"ok": True, "text": "t", "via": "chromium"})
        out = B.run_browse({"url": "https://e.com", "actions": [{"type": ["#q", "hi"]}, {"press": "Enter"}]},
                           fetch=mock.Mock(), render=render)
        self.assertTrue(out["ok"])
        render.assert_called_once()
        self.assertEqual(render.call_args[0][1], [{"type": ["#q", "hi"]}, {"press": "Enter"}])

    def test_render_page_keeps_ssrf_guard_with_actions(self):
        for url, want in [("http://169.254.169.254/latest/meta-data", "blocked:private_ip"),
                          ("http://127.0.0.1:8080/", "blocked:private_ip"),
                          ("http://10.0.0.5/", "blocked:private_ip"),
                          ("file:///etc/passwd", "blocked:scheme")]:
            out = B.render_page(url, [{"click": "#go"}], environ={"FOURAI_BROWSER": "0"})
            self.assertEqual(out["error"], want, url)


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

    def test_ad_hosts_blocked(self):
        for h in ("doubleclick.net", "securepubads.g.doubleclick.net", "www.googletagmanager.com:443", "connect.facebook.net"):
            self.assertTrue(self.R.ad_host(h), h)
        for h in ("www.youtube.com", "news.naver.com", "example.com", "notdoubleclick.net", ""):
            self.assertFalse(self.R.ad_host(h), h)

    def test_watchdog_cuts_browsers_not_the_driver(self):
        procs = {10: {"pid": 10, "ppid": 1, "cmd": "python -I browser_render.py"},
                 11: {"pid": 11, "ppid": 10, "cmd": "/v/playwright/driver/node /v/playwright/driver/package/cli.js run-driver"},
                 12: {"pid": 12, "ppid": 11, "cmd": "/c/ms-playwright/chromium_headless_shell-1148/chrome-linux/headless_shell --headless"},
                 13: {"pid": 13, "ppid": 12, "cmd": "/c/ms-playwright/chromium_headless_shell-1148/chrome-linux/headless_shell --type=renderer"},
                 14: {"pid": 14, "ppid": 10, "cmd": "timeout -k 2 30 /h/.4ai-browser/bin/lightpanda serve"},
                 15: {"pid": 15, "ppid": 14, "cmd": "/h/.4ai-browser/bin/lightpanda serve --port 9"},
                 20: {"pid": 20, "ppid": 1, "cmd": "/c/ms-playwright/chromium/chrome-linux/chrome"}}  # 남의 것
        self.assertEqual(sorted(self.R.browser_pids(procs, 10)), [12, 13, 14, 15])

    def test_deadline_leaves_room_for_light_fetch(self):
        # 시한 안에 결과를 내고(바깥 subprocess 시한보다 먼저), 남은 시간으로 가벼운 받기를 대신할 수 있어야 한다
        self.assertLess(self.R.DEADLINE_S + self.R.HARD_S, B.RENDER_TIMEOUT_S)
        self.assertGreaterEqual(B.JOB_BUDGET_S - (self.R.DEADLINE_S + self.R.HARD_S), B.FALLBACK_MIN_S)
        self.assertLess(self.R.CUT_S, self.R.HARD_S)

    def test_lightpanda_cmd(self):
        cmd = self.R.lightpanda_cmd("/x/lightpanda", 9333, 30, environ={}, which=lambda n: "/usr/bin/timeout")
        self.assertEqual(cmd[:4], ["timeout", "-k", "2", "30"])  # 이 프로세스가 죽어도 고아로 남지 않는다
        for flag in ("--block-private-networks", "--host", "127.0.0.1", "--port", "9333", "serve"):
            self.assertIn(flag, cmd)
        bare = self.R.lightpanda_cmd("/x/lightpanda", 9333, 1, environ={"FOURAI_LIGHTPANDA_ARGS": "--http-proxy p"},
                                     which=lambda n: None)
        self.assertEqual(bare[0], "/x/lightpanda")
        self.assertEqual(bare[-2:], ["--http-proxy", "p"])
