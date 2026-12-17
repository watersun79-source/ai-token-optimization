# -*- coding: utf-8 -*-
"""ai_hub_cli.py cmd_browse 의 사람용 출력에 via · peak_mb · fallback 이 실린다."""
import contextlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))
from ai_hub import browse as BR  # noqa: E402


class TestCmdBrowse(unittest.TestCase):
    def test_plain_output_shows_engine_fields(self):
        spec = importlib.util.spec_from_file_location("fourai_cli_browse", HUB / "ai_hub_cli.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        res = {"ok": True, "via": "lightpanda", "peak_mb": 30, "fallback": "x", "text": "본문"}
        args = mock.Mock(url="https://example.com", mode="auto", json=False, chars=100)
        buf = io.StringIO()
        with mock.patch.object(BR, "run_browse", return_value=res), contextlib.redirect_stdout(buf):
            rc = cli.cmd_browse(args)
        self.assertEqual(rc, 0)
        lines = buf.getvalue().splitlines()
        head = json.loads(lines[0])
        self.assertEqual((head["via"], head["peak_mb"], head["fallback"]), ("lightpanda", 30, "x"))
        self.assertEqual(lines[1], "본문")

    def _cli(self):
        spec = importlib.util.spec_from_file_location("fourai_cli_browse2", HUB / "ai_hub_cli.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        return cli

    def test_find_keeps_matching_lines_and_neighbours(self):
        text, n, terms = BR.find_lines("a\nb CPU\nc\nd\ne\nf Memory\ng", "cpu | memory")
        self.assertEqual((n, terms), (2, ["cpu", "memory"]))
        self.assertEqual(text, "a\nb CPU\nc\n…\ne\nf Memory\ng")
        self.assertEqual(BR.find_lines("x", "")[1], None)

    def test_find_and_chars_on_cli(self):
        # 2026-12-10 사용자: Claude 도 원격 브라우저처럼 글만 · 필요한 줄만 읽는다
        cli = self._cli()
        res = {"ok": True, "via": "fetch", "text": "머리\n가격 1000원\n꼬리\n" + "x" * 50, "links": [["가격표", "https://e/p"], ["기타", "https://e/o"]]}
        args = mock.Mock(url="https://example.com", mode="auto", json=False, chars=200, find="가격", links=True, remote=False)
        buf = io.StringIO()
        with mock.patch.object(BR, "run_browse", return_value=res), contextlib.redirect_stdout(buf):
            self.assertEqual(cli.cmd_browse(args), 0)
        lines = buf.getvalue().splitlines()
        self.assertEqual(json.loads(lines[0])["find"], 1)
        self.assertEqual(lines[1:4], ["머리", "가격 1000원", "꼬리"])
        self.assertEqual(lines[4:], ["- 가격표 → https://e/p"])

    def test_js_page_without_local_render_goes_remote_when_token(self):
        cli = self._cli()
        from ai_hub import board as BD
        res = {"ok": True, "via": "fetch", "text": "", "note": "render 실패(browser_missing) — 가벼운 받기 결과"}
        args = mock.Mock(url="https://spa.example", mode="auto", json=False, chars=800, find="", links=False, remote=False)
        buf = io.StringIO()
        with mock.patch.object(BR, "run_browse", return_value=res), \
                mock.patch.object(BD, "cli_target", return_value=("https://hub", "slot-x", "slot")), \
                mock.patch.object(BR, "remote_browse", return_value=(True, "# 앱\n본문")) as rb, contextlib.redirect_stdout(buf):
            self.assertEqual(cli.cmd_browse(args), 0)
        self.assertEqual(rb.call_args[0][0:2], ("https://hub", "slot-x"))
        self.assertEqual(json.loads(buf.getvalue().splitlines()[0])["via"], "remote")
        self.assertNotIn("slot-x", buf.getvalue())
        # 토큰이 없으면 로컬 결과 그대로
        buf = io.StringIO()
        with mock.patch.object(BR, "run_browse", return_value=res), \
                mock.patch.object(BD, "cli_target", return_value=("https://hub", "", "")), contextlib.redirect_stdout(buf):
            cli.cmd_browse(args)
        self.assertEqual(json.loads(buf.getvalue().splitlines()[0])["via"], "fetch")

    def test_remote_browse_parses_mcp_and_sends_header(self):
        seen = {}

        class R(io.BytesIO):
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False

        def opener(req, timeout):
            seen["auth"] = req.get_header("Authorization")
            seen["body"] = json.loads(req.data)
            return R(json.dumps({"result": {"content": [{"type": "text", "text": "# t\n글"}], "isError": False}}).encode())

        ok, text = BR.remote_browse("https://hub/", "tok", {"url": "https://e", "find": "", "max_chars": 900}, opener=opener)
        self.assertEqual((ok, text), (True, "# t\n글"))
        self.assertEqual(seen["auth"], "Bearer tok")
        self.assertEqual(seen["body"]["params"]["arguments"], {"url": "https://e", "max_chars": 900})


if __name__ == "__main__":
    unittest.main()
