# -*- coding: utf-8 -*-
"""boot.py 경감(SAVER) 계약 시험 — 토큰 최소 부팅이 조용히 무너지지 않게 한다.

왜 있나 (2026-12-05 RL 3회차):
  경량 회차 부팅은 `boot.py` 한 호출로 HOT·STATE·pending·notes 를 받는다. SAVER 등급에서는
  STATE 를 색인 헤더 + 최근 확정 4줄 + 미검증 전체 + 다음 할 일 3줄로 줄이고 notes 는 12줄만 낸다.
  줄 수 계약이 바뀌면 사용량이 조용히 늘어나므로(51KB notes 사고와 같은 종류), 여기서 고정한다.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

BOOT = Path(__file__).resolve().parents[1] / "tools" / "long-memory" / "boot.py"


def _boot():
    spec = importlib.util.spec_from_file_location("boot_mod", BOOT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SAMPLE = """USER TONE: 반말.

# STATE — 시험용

- 저장소 사본: https://example.invalid/STATE.md

[확정]
- 확정 1
- 확정 2
- 확정 3
- 확정 4
- 확정 5
- 확정 6

[미검증]
- 미검증 1
- 미검증 2

[다음 할 일]
- 할 일 1
- 할 일 2
- 할 일 3
- 할 일 4
- https://example.invalid/trailing

CANONICAL: example.invalid/SHARED_MEMORY.md
"""


class BootSaverContract(unittest.TestCase):
    def test_saver_tail_is_twelve_lines(self):
        self.assertEqual(_boot().SAVER_TAIL, 12)

    def test_digest_keeps_headers_and_caps_sections(self):
        out = _boot().digest_state(SAMPLE)
        self.assertTrue(out.startswith("USER TONE: 반말."))
        self.assertIn("# STATE — 시험용", out)
        for head in ("[확정]", "[미검증]", "[다음 할 일]"):
            self.assertIn(head, out)
        # 확정은 최근 4줄만, 앞줄은 생략 표시
        self.assertIn("확정 6", out)
        self.assertIn("확정 3", out)
        self.assertNotIn("확정 1", out)
        self.assertIn("생략", out)
        # 미검증은 전문 유지
        self.assertIn("미검증 1", out)
        self.assertIn("미검증 2", out)
        # 다음 할 일은 앞 3줄만, 꼬리 URL·CANONICAL 같은 비목록 줄은 버린다
        self.assertIn("할 일 3", out)
        self.assertNotIn("할 일 4", out)
        self.assertNotIn("CANONICAL", out)

    def test_digest_is_smaller_than_source(self):
        out = _boot().digest_state(SAMPLE)
        self.assertLess(len(out.encode()), len(SAMPLE.encode()))

    def test_quota_reads_used_pct_field(self):
        mod = _boot()
        with tempfile.TemporaryDirectory() as td:
            q = Path(td) / "QUOTA_STATE.json"
            q.write_text(json.dumps({"date": "2026-12-05", "used_pct": 97,
                                     "remaining_pct": 3, "tier": "SAVER"}), encoding="utf-8")
            old = mod.QUOTA
            mod.QUOTA = q
            try:
                got = mod.quota_today()
            finally:
                mod.QUOTA = old
        self.assertEqual(got["tier"], "SAVER")
        self.assertEqual(got["pct"], 97)
        self.assertEqual(got["remaining_pct"], 3)


if __name__ == "__main__":
    unittest.main()
