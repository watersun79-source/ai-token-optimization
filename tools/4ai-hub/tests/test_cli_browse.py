# -*- coding: utf-8 -*-
"""4ai.py cmd_browse 의 사람용 출력에 via · peak_mb · fallback 이 실린다."""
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
from four_ai_hub import browse as BR  # noqa: E402


class TestCmdBrowse(unittest.TestCase):
    def test_plain_output_shows_engine_fields(self):
        spec = importlib.util.spec_from_file_location("fourai_cli_browse", HUB / "4ai.py")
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


if __name__ == "__main__":
    unittest.main()
