# -*- coding: utf-8 -*-
"""chatgpt_pick.py — ChatGPT 내보내기에서 4-AI 관련 사용자 문장만, 개인정보는 가려서 뽑는다."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

PICK = Path(__file__).resolve().parents[1] / "tools" / "long-memory" / "chatgpt_pick.py"
KST = timezone(timedelta(hours=9))


def _mod():
    spec = importlib.util.spec_from_file_location("chatgpt_pick_mod", PICK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


P = _mod()


def ts(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=KST).timestamp()


def msg(role, text, t, content_type="text"):
    parts = text if isinstance(text, list) else [text]
    return {"message": {"author": {"role": role}, "create_time": t,
                        "content": {"content_type": content_type, "parts": parts}}}


def conv(title, t, *messages):
    return {"title": title, "create_time": t, "mapping": {f"n{i}": m for i, m in enumerate(messages)}}


MAIL = "someone" + "@" + "example.com"
CONVS = [
    conv("4-AI 허브 규칙", ts(30, 21),
         msg("user", "허브는   오라클 1·2호기에서 돈다", ts(30, 21, 1)),
         msg("assistant", "알겠어. 오라클 허브 규칙 기억할게", ts(30, 21, 2)),
         msg("user", "결제는 사람 허락이 먼저다", ts(30, 21, 3)),
         msg("user", f"알림은 {MAIL} 로 보내 줘", ts(30, 21, 4)),
         msg("user", "", ts(30, 21, 5)),
         msg("user", ["이미지 설명", {"content_type": "image_asset_pointer"}], ts(30, 21, 6), "multimodal_text"),
         msg("user", "항상 반말로 답해", ts(30, 21, 7), "user_editable_context")),
    conv("저녁 메뉴", ts(29, 18),
         msg("user", "오늘 저녁 뭐 먹지", ts(29, 18, 1)),
         msg("user", "피클 슬롯은 마지막 차례다", ts(29, 18, 2))),
    conv("여행", ts(28, 9), msg("user", "부산 가는 기차 시간", ts(28, 9, 1))),
]


class TestPick(unittest.TestCase):
    def test_only_user_lines_of_4ai_conversations(self):
        rows = P.pick(CONVS)
        texts = [r["text"] for r in rows]
        self.assertIn("허브는 오라클 1·2호기에서 돈다", texts)  # 공백은 하나로
        self.assertIn("결제는 사람 허락이 먼저다", texts)  # 제목이 걸리면 그 대화의 사용자 문장 모두
        self.assertIn("피클 슬롯은 마지막 차례다", texts)  # 제목이 안 걸려도 문장이 걸리면
        self.assertIn("이미지 설명", texts)
        self.assertNotIn("오늘 저녁 뭐 먹지", texts)
        self.assertFalse(any("기차" in t for t in texts))
        self.assertFalse(any("기억할게" in t for t in texts))  # assistant 는 빼고
        self.assertFalse(any("반말" in t for t in texts))  # 사용자 지침도 빼고
        self.assertEqual(rows[0]["ts"], "2026-11-29T18:02:00+09:00")  # 오래된 대화부터, KST

    def test_pii_is_masked_and_flagged(self):
        rows = P.pick(CONVS)
        mail = next(r for r in rows if "알림은" in r["text"])
        self.assertNotIn(MAIL, mail["text"])
        self.assertIn("[PII:email]", mail["text"])
        self.assertEqual(mail["pii"], ["email"])
        phone = "010" + "-1234-" + "5678"
        token = "github" + "_pat_" + "ABCDEFGH12345678"
        rows = P.pick([conv("허브", ts(1, 1), msg("user", f"전화 {phone} 토큰 {token}", ts(1, 1)))])
        self.assertNotIn(phone, rows[0]["text"])
        self.assertNotIn(token, rows[0]["text"])
        self.assertEqual(rows[0]["pii"], ["phone", "secret"])

    def test_limits_and_dedupe(self):
        many = [msg("user", f"허브 규칙 {i} " + "가" * 300, ts(2, 1, i)) for i in range(20)]
        many.append(msg("user", "허브 규칙 0 " + "가" * 300, ts(2, 2)))  # 같은 문장 다시
        rows = P.pick([conv("허브", ts(2, 1), *many)])
        self.assertEqual(len(rows), P.PER_CONVERSATION)
        self.assertTrue(all(len(r["text"]) <= P.LINE_MAX for r in rows))

    def test_already_in_warm_is_marked_by_the_shown_text(self):
        rows = P.pick(CONVS)
        shown = next(r for r in rows if r["text"].startswith("결제는"))
        self.assertEqual(shown["fp"], P.fingerprint(shown["text"]))
        warm = f"- W-0001 [rule] 결제는 사람 허락이 먼저다 #{shown['fp']}\n"
        again = {r["text"]: r["in_warm"] for r in P.pick(CONVS, warm)}
        self.assertTrue(again["결제는 사람 허락이 먼저다"])
        self.assertFalse(again["허브는 오라클 1·2호기에서 돈다"])

    def test_reads_zip_without_extracting_and_split_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            z = Path(tmp) / "export.zip"
            with zipfile.ZipFile(z, "w") as zf:
                zf.writestr("conversations-000.json", json.dumps(CONVS[:1], ensure_ascii=False))
                zf.writestr("conversations-001.json", json.dumps(CONVS[1:], ensure_ascii=False))
                zf.writestr("user.json", json.dumps({"email": MAIL}))
                zf.writestr("chat.html", "<html></html>")
            convs = P.load_conversations(z)
            self.assertEqual(len(convs), 3)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["export.zip"])
            j = Path(tmp) / "conversations.json"
            j.write_text(json.dumps(CONVS, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(len(P.load_conversations(j)), 3)

    def test_cli_text_and_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = Path(tmp) / "conversations.json"
            j.write_text(json.dumps(CONVS, ensure_ascii=False), encoding="utf-8")
            warm = Path(tmp) / "WARM.md"
            warm.write_text("", encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(P.main(["x", str(j), "--warm", str(warm)]), 0)
            out = buf.getvalue()
            self.assertIn("KST · 4-AI 허브 규칙", out)
            self.assertIn("(개인정보:email)", out)
            self.assertNotIn(MAIL, out)
            self.assertIn("새 후보 4줄", out)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                P.main(["x", str(j), "--jsonl", "--warm", str(warm), "--since", "2026-11-30"])
            rows = [json.loads(line) for line in buf.getvalue().splitlines()]
            self.assertTrue(rows)
            self.assertTrue(all(r["ts"] >= "2026-11-30" for r in rows))
            self.assertEqual(set(rows[0]), {"ts", "title", "text", "fp", "in_warm", "pii"})


if __name__ == "__main__":
    unittest.main()
