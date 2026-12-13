# -*- coding: utf-8 -*-
"""oracle-webcheck — CLI(가짜 Playwright) · API 도움 함수 · 허브 설치 손질(webcheck_setup) · 호기 보고 note.

오라클 시스템 파이썬에는 fastapi · playwright 가 없다 — 그것들이 필요한 시험은 있을 때만 돈다.
"""
from __future__ import annotations

import fcntl
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import HUB  # noqa: F401 - sys.path

from four_ai_hub import webcheck_setup as WC

WEBCHECK = HUB / "webcheck"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, WEBCHECK / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CLI = _load("oracle_webcheck")
API = _load("webcheck_api")


# ------------------------------------------------------------------ 가짜 Playwright
class FakeResp:
    def __init__(self, status):
        self.status = status


class FakeReq:
    def is_navigation_request(self):
        return True


class FakeNavResponse:
    def __init__(self, status, frame):
        self.status, self.frame, self.request = status, frame, FakeReq()


class FakePage:
    def __init__(self, status=200, title="Example Domain", raise_goto=False):
        self.status, self._title, self.raise_goto = status, title, raise_goto
        self.main_frame = object()
        self.url = "https://example.com/"
        self.handlers = {}
        self.shots = []

    def on(self, ev, fn):
        self.handlers.setdefault(ev, []).append(fn)

    def goto(self, url, wait_until=None, timeout=None):
        for fn in self.handlers.get("response", []):
            fn(FakeNavResponse(self.status, self.main_frame))
        if self.raise_goto:
            raise RuntimeError("Page.goto: net::ERR_HTTP_RESPONSE_CODE_FAILURE")
        return FakeResp(self.status)

    def wait_for_load_state(self, state, timeout=None):
        return None

    def title(self):
        return self._title

    def screenshot(self, path, timeout=None):
        self.shots.append(path)


class FakeCtx:
    def __init__(self, page):
        self.page, self.routes = page, []

    def route(self, pattern, fn):
        self.routes.append(pattern)

    def new_page(self):
        return self.page


class FakeBrowser:
    def __init__(self, page):
        self.page, self.closed, self.ctx = page, False, None

    def new_context(self, **kw):
        self.ctx = FakeCtx(self.page)
        return self.ctx

    def close(self):
        self.closed = True


class FakeChromium:
    def __init__(self, page, fail=None):
        self.page, self.fail, self.launched, self.browser = page, fail, None, None

    def launch(self, **kw):
        if self.fail:
            raise self.fail
        self.launched = kw
        self.browser = FakeBrowser(self.page)
        return self.browser


class FakePW:
    def __init__(self, chromium):
        self.chromium = chromium

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_sync(page=None, fail=None):
    chromium = FakeChromium(page or FakePage(), fail)
    return (lambda: FakePW(chromium)), chromium


class TestCli(unittest.TestCase):
    def setUp(self):
        self.mem = tempfile.NamedTemporaryFile("w", suffix=".meminfo", delete=False)
        self.mem.write("MemTotal: 975000 kB\nMemAvailable: 600000 kB\n")
        self.mem.close()
        os.environ["FOURAI_MEMINFO"] = self.mem.name

    def tearDown(self):
        os.environ.pop("FOURAI_MEMINFO", None)
        os.unlink(self.mem.name)

    def test_normalize_adds_scheme_and_default(self):
        self.assertEqual(CLI.normalize(""), "https://example.com")
        self.assertEqual(CLI.normalize("example.org"), "https://example.org")
        self.assertEqual(CLI.normalize("http://a.b/c"), "http://a.b/c")

    def test_ok_page_reports_code_title_time_and_screenshot(self):
        sync, chromium = fake_sync()
        res = CLI.run("https://example.com", 10, "/tmp/x.png", engine="chromium", sync_playwright=sync)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["http_code"], 200)
        self.assertEqual(res["title"], "Example Domain")
        self.assertIsInstance(res["elapsed_sec"], float)
        self.assertEqual(res["screenshot"], "/tmp/x.png")
        self.assertIn("--no-sandbox", chromium.launched["args"])
        self.assertTrue(chromium.launched["headless"])
        self.assertTrue(chromium.browser.closed)

    def test_error_page_status_comes_from_the_document_response(self):
        # 본문 없는 404 는 goto 가 응답 대신 오류를 던진다 — 상태 코드는 메인 문서 응답에서
        sync, _ = fake_sync(FakePage(status=404, title="", raise_goto=True))
        res = CLI.run("https://example.com/x", 10, None, engine="chromium", sync_playwright=sync)
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["http_code"], 404)
        self.assertEqual(res["error"], "http_404")

    def test_http_500_with_body_is_a_failure(self):
        sync, _ = fake_sync(FakePage(status=500, title="Oops"))
        res = CLI.run("https://example.com", 10, None, engine="chromium", sync_playwright=sync)
        self.assertEqual((res["status"], res["http_code"], res["error"]), ("error", 500, "http_500"))

    def test_launch_failure_is_one_line_reason(self):
        sync, _ = fake_sync(fail=RuntimeError("Executable doesn't exist at /x\nmore lines"))
        res = CLI.run("https://example.com", 10, None, engine="chromium", sync_playwright=sync)
        self.assertEqual(res["status"], "error")
        self.assertEqual(res["error"], "RuntimeError: Executable doesn't exist at /x")

    def test_private_and_bad_scheme_blocked_before_launch(self):
        sync, chromium = fake_sync()
        self.assertEqual(CLI.run("http://127.0.0.1:8788/", 10, None, block_private=True, engine="chromium",
                                 sync_playwright=sync)["error"], "blocked:private_ip")
        self.assertEqual(CLI.run("http://169.254.169.254/latest/", 10, None, block_private=True, engine="chromium",
                                 sync_playwright=sync)["error"], "blocked:private_ip")
        self.assertEqual(CLI.run("file:///etc/passwd", 10, None, engine="chromium", sync_playwright=sync)["error"],
                         "scheme")
        self.assertEqual(CLI.run("file:///etc/passwd", 10, None, render=lambda u, t: 1 / 0)["error"], "scheme")
        self.assertIsNone(chromium.launched)

    def test_block_private_installs_a_request_guard(self):
        sync, chromium = fake_sync()
        orig = CLI.check_url
        CLI.check_url = lambda url, bp: None  # DNS 없이
        try:
            CLI.run("https://example.com", 10, None, block_private=True, engine="chromium", sync_playwright=sync)
        finally:
            CLI.check_url = orig
        self.assertEqual(chromium.browser.ctx.routes, ["**/*"])

    def test_low_memory_does_not_launch(self):
        with open(self.mem.name, "w") as fh:
            fh.write("MemAvailable: 100000 kB\n")
        sync, chromium = fake_sync()
        res = CLI.run("https://example.com", 10, None, engine="chromium", sync_playwright=sync)
        self.assertTrue(res["error"].startswith("low_memory:"))
        self.assertIsNone(chromium.launched)

    def test_human_output_lines(self):
        text = CLI.human({"status": "ok", "url": "https://example.com", "http_code": 200, "elapsed_sec": 1.2,
                          "title": "Example Domain", "screenshot": "/tmp/oracle_webcheck.png", "engine": "lightpanda",
                          "peak_mb": 29, "total_sec": 1.9})
        self.assertIn('http_code=200 elapsed_sec=1.2 title="Example Domain"', text)
        self.assertIn("engine=lightpanda peak_mb=29", text)
        self.assertIn("screenshot=/tmp/oracle_webcheck.png", text)
        self.assertTrue(text.splitlines()[-1].startswith("[oracle-webcheck] OK"))

    def test_default_screenshot_path(self):
        self.assertEqual(CLI.DEFAULT_SHOT, "/tmp/oracle_webcheck.png")
        self.assertEqual(CLI.DEFAULT_URL, "https://example.com")


class TestCliLightpanda(unittest.TestCase):
    """엔진 auto — 허브 원격 브라우저 길(render_page: Lightpanda 먼저 · 안 되면 Chromium)."""

    def render(self, **res):
        calls = []

        def fake(url, timeout_s):
            calls.append((url, timeout_s))
            return res
        return fake, calls

    def test_lightpanda_ok_with_expected_title(self):
        fake, calls = self.render(ok=True, status=200, title="Example Domain", via="lightpanda", ms=1234, peak_mb=29,
                                  final_url="https://example.com/")
        res = CLI.run("https://example.com", 45, render=fake)
        self.assertEqual((res["status"], res["http_code"], res["title"], res["engine"]),
                         ("ok", 200, "Example Domain", "lightpanda"))
        self.assertEqual(res["elapsed_sec"], 1.23)
        self.assertEqual(res["peak_mb"], 29)
        self.assertEqual(res["expect_title"], "Example Domain")
        self.assertEqual(calls, [("https://example.com", 45)])

    def test_wrong_title_on_example_com_fails(self):
        fake, _ = self.render(ok=True, status=200, title="Captive portal", via="lightpanda", ms=900)
        res = CLI.run("https://example.com/", 45, render=fake)
        self.assertEqual(res["status"], "error")
        self.assertTrue(res["error"].startswith("title_mismatch"))

    def test_other_sites_need_no_title_unless_asked(self):
        fake, _ = self.render(ok=True, status=200, title="Wikipedia", via="lightpanda", ms=900)
        self.assertEqual(CLI.run("https://www.wikipedia.org/", 45, render=fake)["status"], "ok")
        self.assertEqual(CLI.run("https://www.wikipedia.org/", 45, expect_title="Nope", render=fake)["status"], "error")
        fake2, _ = self.render(ok=True, status=200, title="Other", via="lightpanda", ms=900)
        self.assertEqual(CLI.run("https://example.com", 45, expect_title="", render=fake2)["status"], "ok")

    def test_chromium_fallback_is_reported(self):
        fake, _ = self.render(ok=True, status=200, title="Example Domain", via="chromium", ms=4000,
                              fallback="lightpanda:empty")
        res = CLI.run("https://example.com", 45, render=fake)
        self.assertEqual((res["status"], res["engine"], res["fallback"]), ("ok", "chromium", "lightpanda:empty"))

    def test_render_errors_pass_through(self):
        fake, _ = self.render(ok=False, error="low_memory:100MB")
        res = CLI.run("https://example.com", 45, render=fake)
        self.assertEqual((res["status"], res["error"]), ("error", "low_memory:100MB"))
        fake, _ = self.render(ok=True, status=404, title="Not Found", via="lightpanda", ms=500)
        self.assertEqual(CLI.run("https://example.com/missing", 45, render=fake)["error"], "http_404")

    def test_default_expect(self):
        self.assertEqual(CLI.default_expect("https://example.com"), "Example Domain")
        self.assertEqual(CLI.default_expect("https://www.example.com/"), "Example Domain")
        self.assertIsNone(CLI.default_expect("https://example.com/other"))
        self.assertIsNone(CLI.default_expect("https://example.org"))

    def test_defaults_are_light(self):
        self.assertEqual(CLI.DEFAULT_TIMEOUT_S, 45)
        self.assertIn("--engine", API.check_cmd("https://example.com"))
        self.assertEqual(API.check_cmd("https://example.com")[API.check_cmd("https://example.com").index("--engine") + 1],
                         "auto")


class TestApiHelpers(unittest.TestCase):
    def test_load_key_parses_export_and_quotes(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "keys.env"
            f.write_text("OTHER=1\nexport ORACLE_WEBCHECK_API_KEY='abc123'\n", encoding="utf-8")
            self.assertEqual(API.load_key({"ORACLE_WEBCHECK_KEYS_FILE": str(f)}), "abc123")
            f.write_text("OTHER=1\n", encoding="utf-8")
            self.assertEqual(API.load_key({"ORACLE_WEBCHECK_KEYS_FILE": str(f)}), "")
        self.assertEqual(API.load_key({"ORACLE_WEBCHECK_KEYS_FILE": "/nonexistent/keys"}), "")

    def test_key_check_needs_a_configured_key(self):
        self.assertTrue(API.key_ok("k1", "k1"))
        self.assertFalse(API.key_ok("k2", "k1"))
        self.assertFalse(API.key_ok("", ""))
        self.assertFalse(API.key_ok(None, "k1"))
        self.assertFalse(API.key_ok("anything", ""))

    def test_check_command_always_blocks_private_and_skips_screenshot(self):
        cmd = API.check_cmd("https://example.com", 30)
        self.assertIn("--block-private", cmd)
        self.assertIn("--no-screenshot", cmd)
        self.assertIn("--json", cmd)
        self.assertTrue(cmd[2].endswith("oracle_webcheck.py"))

    def test_parse_result_and_status_mapping(self):
        ok = API.parse_result('noise\n{"status": "ok", "http_code": 200}\n', 0, 1.0)
        self.assertEqual(API.http_status(ok), 200)
        bad = API.parse_result("", 1, 2.5)
        self.assertEqual(bad["error"], "check_failed:rc=1")
        self.assertEqual(API.http_status(bad), 502)
        self.assertEqual(API.http_status({"status": "error", "error": "blocked:private_ip"}), 400)
        self.assertEqual(API.http_status({"status": "error", "error": "scheme"}), 400)

    def test_public_view_drops_unknown_fields(self):
        v = API.public_view({"status": "ok", "http_code": 200, "title": "t", "elapsed_sec": 1.0, "screenshot": "/tmp/x",
                             "secret": "x"})
        self.assertEqual(set(v), {"status", "http_code", "title", "elapsed_sec"})

    def test_limiter_window(self):
        t = [0.0]
        lim = API.Limiter(per_min=2, clock=lambda: t[0])
        self.assertTrue(lim.allow())
        self.assertTrue(lim.allow())
        self.assertFalse(lim.allow())
        t[0] = 61.0
        self.assertTrue(lim.allow())

    def test_defaults_listen_on_localhost(self):
        self.assertEqual(API.DEFAULT_HOST, "127.0.0.1")
        self.assertEqual(API.DEFAULT_PORT, 8790)


try:
    import fastapi  # noqa: F401
    from fastapi.testclient import TestClient
    HAVE_FASTAPI = True
except Exception:  # noqa: BLE001
    HAVE_FASTAPI = False


@unittest.skipUnless(HAVE_FASTAPI, "fastapi 없음(오라클 시스템 파이썬) — 브라우저 venv 에서만 돈다")
class TestApiApp(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        f = Path(self.d.name) / "keys.env"
        f.write_text("ORACLE_WEBCHECK_API_KEY=test-key\n", encoding="utf-8")
        self.calls = []

        async def checker(url, expect_title=None):
            self.calls.append((url, expect_title))
            if "404" in url:
                return {"status": "error", "http_code": 404, "title": None, "elapsed_sec": 0.3, "error": "http_404"}
            return {"status": "ok", "http_code": 200, "title": "Example Domain", "elapsed_sec": 1.2, "url": url}
        self.client = TestClient(API.create_app({"ORACLE_WEBCHECK_KEYS_FILE": str(f)}, checker=checker))

    def tearDown(self):
        self.d.cleanup()

    def test_ok_shape(self):
        r = self.client.get("/health/browser", params={"url": "https://example.com"}, headers={"X-API-Key": "test-key"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"status": "ok", "http_code": 200, "title": "Example Domain", "elapsed_sec": 1.2,
                                    "url": "https://example.com"})
        r = self.client.get("/health/browser", params={"url": "https://w.org", "expect_title": "W"},
                            headers={"X-API-Key": "test-key"})
        self.assertEqual(self.calls[-1], ("https://w.org", "W"))

    def test_auth_required(self):
        self.assertEqual(self.client.get("/health/browser").status_code, 401)
        self.assertEqual(self.client.get("/health/browser", headers={"X-API-Key": "nope"}).status_code, 401)
        self.assertEqual(self.client.get("/health").status_code, 401)
        self.assertEqual(self.calls, [])

    def test_site_error_is_502(self):
        r = self.client.get("/health/browser", params={"url": "https://x/404"}, headers={"X-API-Key": "test-key"})
        self.assertEqual(r.status_code, 502)
        self.assertEqual(r.json()["error"], "http_404")

    def test_docs_are_off(self):
        self.assertEqual(self.client.get("/docs").status_code, 404)
        self.assertEqual(self.client.get("/openapi.json").status_code, 404)

    def test_no_key_configured_refuses_everything(self):
        app = API.create_app({"ORACLE_WEBCHECK_KEYS_FILE": "/nonexistent"}, checker=None)
        r = TestClient(app).get("/health/browser", headers={"X-API-Key": ""})
        self.assertEqual(r.status_code, 503)


# ------------------------------------------------------------------ 허브 설치 손질
class TestSetup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.here = self.home / "4ai-hub"
        (self.here / "webcheck").mkdir(parents=True)
        for name in WC.FILES:
            (self.here / "webcheck" / name).write_text(f"# {name}\n", encoding="utf-8")
        self.root = base / "root"
        self.root.mkdir()
        self.spawned = []
        self.env = {"FOURAI_NODE": "h1"}

    def tearDown(self):
        self.tmp.cleanup()

    def spawn(self, cmd, **kw):
        self.spawned.append(cmd)

    def ensure(self, **kw):
        args = {"home": self.home, "environ": self.env, "spawn": self.spawn, "now": 1000.0}
        args.update(kw)
        return WC.ensure(self.root, self.here, **args)

    def test_off_and_not_oracle_and_dev_tree_do_nothing(self):
        self.assertEqual(self.ensure(environ={"FOURAI_WEBCHECK": "0", "FOURAI_NODE": "h1"})["action"], "off")
        self.assertEqual(self.ensure(environ={})["action"], "not_oracle")
        self.assertEqual(WC.ensure(self.root, HUB, home=self.home, environ=self.env, spawn=self.spawn)["action"],
                         "not_installed")
        self.assertEqual(self.spawned, [])

    def test_first_run_spawns_installer_with_fingerprint(self):
        out = self.ensure()
        self.assertEqual(out["action"], "started")
        cmd = self.spawned[0]
        self.assertIn("flock", cmd)
        self.assertIn(str(self.here / "webcheck" / "install.sh"), cmd)
        self.assertEqual(cmd[-1], out["fp"])

    def test_same_fingerprint_after_success_is_left_alone(self):
        fp = WC.fingerprint(self.here)
        (self.here / "webcheck" / "state.json").write_text(json.dumps({"fp": fp, "ok": True}), encoding="utf-8")
        self.assertEqual(self.ensure()["action"], "same")
        self.assertEqual(self.spawned, [])

    def test_code_change_reinstalls(self):
        fp = WC.fingerprint(self.here)
        (self.here / "webcheck" / "state.json").write_text(json.dumps({"fp": fp, "ok": True}), encoding="utf-8")
        (self.here / "webcheck" / "webcheck_api.py").write_text("# changed\n", encoding="utf-8")
        self.assertNotEqual(WC.fingerprint(self.here), fp)
        self.assertEqual(self.ensure()["action"], "started")

    def test_failure_retries_only_after_cooldown(self):
        self.assertEqual(self.ensure(now=1000.0)["action"], "started")
        self.assertEqual(self.ensure(now=1000.0 + 600)["action"], "cooldown")
        self.assertEqual(self.ensure(now=1000.0 + WC.RETRY_S + 1)["action"], "started")
        self.assertEqual(len(self.spawned), 2)

    def test_running_install_is_not_started_twice(self):
        with open(self.root / WC.LOCK, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.ensure()["action"], "installing")
        self.assertEqual(self.spawned, [])

    def test_missing_files(self):
        (self.here / "webcheck" / "install.sh").unlink()
        self.assertEqual(self.ensure()["action"], "no_files")

    def test_public_and_note_carry_no_key(self):
        st = {"at": "2026-12-13T02:00:00Z", "fp": "x", "ok": True, "arch": "x86_64", "mem_total_mb": 952,
              "swap_total_mb": 0, "sudo": True, "cli": "/usr/local/bin/oracle-webcheck", "service": "systemd",
              "listen": "127.0.0.1:8790", "key_fp": "ab12cd34", "api_nokey_http": 401,
              "cli_check": {"rc": 0, "http_code": 200, "elapsed_sec": 1.5, "title": "Example Domain"},
              "api_check": {"http": 200, "status": "ok", "http_code": 200, "elapsed_sec": 1.2, "title": "Example Domain"}}
        (self.here / "webcheck" / "state.json").write_text(json.dumps(st), encoding="utf-8")
        pub = WC.public(self.here)
        self.assertEqual(pub["api_check"]["http"], 200)
        self.assertNotIn("fp", pub)
        n = WC.note(st)
        self.assertLessEqual(len(n), 160)
        self.assertEqual(n, "webcheck ok (cli 200 · api 200 · nokey 401 · systemd)")
        bad = dict(st, ok=False, service="systemd_enabled_failed", api_nokey_http=None,
                   cli_check={"rc": 1, "http_code": 200}, api_check={"http": 502})
        self.assertEqual(WC.note(bad), "webcheck FAIL (cli fail · api 502 · nokey down · systemd_enabled_failed)")
        self.assertEqual(WC.note({}), "")
        self.assertIsNone(WC.public(self.root))


class TestFleetPushNote(unittest.TestCase):
    def test_reads_note_from_state_file(self):
        spec = importlib.util.spec_from_file_location("fleet_push_t", HUB / "fleet_push.py")
        fp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fp)
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "state.json"
            f.write_text(json.dumps({"note": "webcheck ok · cli 200"}), encoding="utf-8")
            os.environ["FOURAI_WEBCHECK_STATE"] = str(f)
            try:
                self.assertEqual(fp.read_webcheck_note(), "webcheck ok · cli 200")
                f.write_text("{bad", encoding="utf-8")
                self.assertEqual(fp.read_webcheck_note(), "")
            finally:
                os.environ.pop("FOURAI_WEBCHECK_STATE", None)
        self.assertIn("note", fp.ALLOWED)


if __name__ == "__main__":
    unittest.main()
