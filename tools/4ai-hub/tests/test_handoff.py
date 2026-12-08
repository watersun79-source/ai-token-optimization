# -*- coding: utf-8 -*-
"""피클 인수인계 큐(four_ai_hub/handoff.py) — 피클 한도가 0% 여도 오라클이 본 일을 잃지 않고 쌓고, /4ai/brief 한 번으로 넘긴다.

무손실: 피클이 받았다고(ack) 할 때까지 지우지 않는다 · 공개 묶음은 순번이 이어진 가장 오래된 것들이라 ack_upto 까지
받아도 보지 못한 항목은 남는다 · 같은 일은 횟수만 올린다 · 상한을 넘으면 info 만 덜고 센다.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from four_ai_hub import handoff as HO  # noqa: E402

T = 1_800_000_000.0


def cli():
    spec = importlib.util.spec_from_file_location("fourai_cli_handoff", HUB / "4ai.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.root = self.tmp / "hub"
        self.root.mkdir()

    def items(self):
        return HO.listing(self.root)["items"]


class TestPath(Base):
    def test_root_marker_keeps_tests_in_the_hub_root(self):
        self.assertEqual(HO.path_for(self.root, {"FOURAI_PICKLE_INBOX": HO.ROOT}), self.root / HO.FILE)

    def test_explicit_path(self):
        p = self.tmp / "x" / "inbox.json"
        self.assertEqual(HO.path_for(self.root, {"FOURAI_PICKLE_INBOX": str(p)}), p)

    def test_pickle_memory_folder_when_present(self):
        home = self.tmp / "home"
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            self.assertEqual(HO.path_for(self.root, {}), self.root / HO.FILE)  # 폴더가 없으면 허브 루트
            (home / "pickle-memory").mkdir(parents=True)
            self.assertEqual(HO.path_for(self.root, {}), home / "pickle-memory" / HO.FILE)


class TestQueue(Base):
    def test_push_assigns_sequence_and_dedupes_by_key(self):
        a = HO.push(self.root, "doctor", "doctor:kv_quota:worker", "kv", level="warn", node="h1", now=T)
        b = HO.push(self.root, "heal", "heal:x", "y", now=T + 1)
        self.assertEqual((a["seq"], b["seq"]), (1, 2))
        again = HO.push(self.root, "doctor", "doctor:kv_quota:worker", "kv again", level="critical", now=T + 2)
        self.assertEqual((again["seq"], again["n"], again["level"]), (1, 2, "critical"))  # 수준은 올라가기만
        HO.push(self.root, "doctor", "doctor:kv_quota:worker", "kv 3", level="info", now=T + 3)
        self.assertEqual(self.items()[0]["level"], "critical")
        self.assertEqual(len(self.items()), 2)
        self.assertEqual(HO.listing(self.root)["node"], "h1")

    def test_personal_data_is_scrubbed_and_text_is_short(self):
        email = "someone" + "@" + "example.com"
        HO.push(self.root, "x", "k", f"mail {email} now " + "z" * 400, now=T)
        text = self.items()[0]["text"]
        self.assertNotIn(email, text)
        self.assertLessEqual(len(text), HO.TEXT_MAX)

    def test_ack_is_lossless_and_idempotent(self):
        for i in range(10):
            HO.push(self.root, "k", f"key{i}", f"t{i}", now=T + i)
        pub = HO.public(self.root)
        self.assertEqual(pub["pending"], 10)
        self.assertEqual([it["seq"] for it in pub["items"]], list(range(1, HO.PUBLIC_ITEMS + 1)))
        self.assertEqual(pub["ack_upto"], HO.PUBLIC_ITEMS)
        self.assertEqual(HO.ack(self.root, pub["ack_upto"]), HO.PUBLIC_ITEMS)  # 본 것만 지운다
        self.assertEqual([it["seq"] for it in self.items()], list(range(HO.PUBLIC_ITEMS + 1, 11)))
        self.assertEqual(HO.ack(self.root, pub["ack_upto"]), 0)  # 같은 받기를 또 해도 그대로
        self.assertEqual(HO.public(self.root)["acked"], HO.PUBLIC_ITEMS)
        nxt = HO.push(self.root, "k", "key0", "again", now=T + 99)  # 받은 뒤 같은 일이면 새 순번
        self.assertEqual(nxt["seq"], 11)

    def test_urgent_items_are_not_buried_behind_old_info(self):
        for i in range(HO.PUBLIC_ITEMS + 2):
            HO.push(self.root, "k", f"info{i}", "info", now=T + i)
        HO.push(self.root, "doctor", "crit", "boom", level="critical", now=T + 50)
        pub = HO.public(self.root)
        self.assertEqual([u["text"] for u in pub["urgent"]], ["boom"])
        self.assertEqual(pub["by_level"], {"info": HO.PUBLIC_ITEMS + 2, "critical": 1})
        self.assertNotIn(pub["urgent"][0]["seq"], [it["seq"] for it in pub["items"]])

    def test_trim_drops_only_old_info_and_counts_it(self):
        with mock.patch.object(HO, "CAP", 5):
            HO.push(self.root, "d", "w", "warn", level="warn", now=T)
            for i in range(7):
                HO.push(self.root, "k", f"i{i}", "info", now=T + 1 + i)
        items = self.items()
        self.assertEqual(len(items), 5)
        self.assertEqual(items[0]["level"], "warn")  # 경고는 덜지 않는다
        self.assertEqual(HO.listing(self.root)["dropped"], 3)

    def test_nodeless_queue_takes_the_publishing_node(self):
        HO.push(self.root, "deploy", "d", "selfupdate updated", now=T)  # 분리된 selfupdate — 호기를 모른다
        with mock.patch.dict(os.environ, {"FOURAI_NODE": "h1"}):
            self.assertEqual(HO.public(self.root)["node"], "h1")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FOURAI_NODE", None)
            self.assertIsNone(HO.public(self.root)["node"])

    def test_public_is_none_until_something_is_queued(self):
        self.assertIsNone(HO.public(self.root))

    def test_corrupt_file_never_breaks_the_caller(self):
        (self.root / HO.FILE).write_text("{not json", encoding="utf-8")
        self.assertIsNotNone(HO.push(self.root, "k", "a", "b", now=T))
        self.assertEqual(HO.ack(self.root, "x"), 0)


class TestCli(Base):
    def run_cli(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli().main(["--root", str(self.root), *argv])
        return code, buf.getvalue()

    def test_inbox_lists_and_acks(self):
        HO.push(self.root, "doctor", "a", "first", level="warn", now=T)
        HO.push(self.root, "heal", "b", "second", now=T + 1)
        code, out = self.run_cli("inbox", "--json")
        self.assertEqual(code, 0)
        self.assertEqual([it["text"] for it in json.loads(out)["items"]], ["first", "second"])
        code, out = self.run_cli("inbox", "--ack", "1")
        self.assertEqual(json.loads(out), {"acked": 1, "upto": 1})
        code, out = self.run_cli("inbox")
        self.assertIn("#2", out)
        self.assertNotIn("#1 ", out)

    def test_round_applies_pickle_ack_from_worker_health(self):
        mod = cli()
        store = helpers.make_store(self.tmp / "s")
        for i in range(3):
            HO.push(store.root, "k", f"k{i}", "t", now=T + i)
        self.assertEqual(mod._pickle_ack(store, {"pickle_ack": {"h1": 2}}, "h1"), 2)
        self.assertEqual(mod._pickle_ack(store, {"pickle_ack": {"h2": 3}}, "h1"), None)  # 다른 호기의 받기
        self.assertEqual(mod._pickle_ack(store, None, "h1"), None)
        self.assertEqual([it["seq"] for it in HO.listing(store.root)["items"]], [3])

    def test_deploy_results_are_queued(self):
        mod = cli()
        with mock.patch.object(mod.service, "turn_timeout_s", lambda *a: 1800.0), \
                mock.patch("four_ai_hub.selfupdate.apply", lambda *a, **k: {"ok": False, "action": "rejected",
                                                                             "changed": ["4ai.py"]}), \
                mock.patch("four_ai_hub.selfupdate.build_id", lambda *a, **k: "abc123"):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                mod.main(["--root", str(self.root), "selfupdate", "--source", str(self.tmp), "--target", str(self.tmp)])
        item = self.items()[0]
        self.assertEqual((item["kind"], item["level"]), ("deploy", "warn"))
        self.assertIn("rejected build abc123 (1 files)", item["text"])


if __name__ == "__main__":
    unittest.main()
