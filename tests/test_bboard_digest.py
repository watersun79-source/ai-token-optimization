# -*- coding: utf-8 -*-
"""bboard_layer.py digest 예산 계약 시험 — 요약 겹이 조용히 실패하지 않게 한다.

왜 있나 (2026-12-06 RL 4회차):
  06:29 전체 대조에서 `bboard_layer.py write` 가 `digest too long: 10158 chars`(한도 5,000)로
  실패해 있었다. 원인은 ① §0(2,223자)+§2(7,233자)를 통째로 붙이던 예산 없는 빌더
  ② 상대경로를 cwd 기준으로 열어 액션 폴더에서 실행하면 FileNotFoundError.
  수리 뒤 계약을 여기서 고정한다:
    L1 결과 ≤ 4,800자(안전 여유) 이고 5,000자를 절대 넘지 않는다
    L2 같은 권위본이면 두 번 빌드해도 바이트로 같다(결정적 — sha256 대조가 성립)
    L3 권위본 blob sha1과 sha256 이 본문에 들어 있다
    L4 잘렸으면 생략 표기가 남는다
    L5 상대경로는 /workspace 기준으로 해석된다
  액션 폴더가 없는 환경(오라클 clone 등)에서는 통째로 skip 한다 — 시험 수를 부풀리지 않는다.
"""
from __future__ import annotations

import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path

WS = Path(__file__).resolve().parents[3]                       # /workspace
LAYER = next(iter(sorted(WS.glob("scheduled-actions/*/tools/bboard_layer.py"))), None)


def _mod():
    spec = importlib.util.spec_from_file_location("bboard_layer_mod", LAYER)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BIG = """USER TONE: 반말·털털한 낮은 톤. 자기소개는 "사용자 성함 비서".

# SHARED_MEMORY — 시험용 권위본

## 0. 사용자 선언
""" + ("- 선언 항목: 병렬 처리, 기억 유지, 개인정보 비공개.\n" * 120) + """
## 1. 읽는 순서
- 이 절은 요약에 들어가지 않는다.

## 2. 현재 상태
[확정]
""" + ("- 2026-12-06 시험 항목, 최신 확정 줄이 위에서부터 잘리지 않아야 한다.\n" * 120) + """
[미검증]
- 시험용.

## 3. 근거 기록
- 시험용.

## CANONICAL ANSWERS
- 시험용.
"""


@unittest.skipUnless(LAYER is not None and LAYER.exists(), "bboard_layer.py 가 없는 환경(오라클 clone 등)")
class BboardDigestContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = _mod()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.canon = Path(cls.tmp.name) / "SHARED_MEMORY.md"
        cls.canon.write_text(BIG, encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_l1_budget(self):
        out = self.m.digest(str(self.canon))
        self.assertLessEqual(len(out), self.m.BUDGET, "예산 초과")           # L1
        self.assertLessEqual(len(out), self.m.LIMIT, "보드 한도 초과")
        self.assertGreater(len(out), 200, "요약이 비었다")

    def test_l2_deterministic(self):
        a = self.m.digest(str(self.canon))
        b = self.m.digest(str(self.canon))
        self.assertEqual(a, b, "같은 권위본인데 본문이 달라졌다(시각 등 비결정 요소)")   # L2
        self.assertEqual(hashlib.sha256(a.encode()).hexdigest(), hashlib.sha256(b.encode()).hexdigest())

    def test_l3_shas_present(self):
        out = self.m.digest(str(self.canon))
        self.assertIn(self.m.blob_sha(str(self.canon)), out)                 # L3
        self.assertIn(self.m.file_sha256(str(self.canon)), out)

    def test_l4_truncation_marked(self):
        out = self.m.digest(str(self.canon))
        self.assertIn("생략", out)                                           # L4
        self.assertIn("USER TONE:", out, "말투 1줄은 절단 뒤에도 남아야 한다")

    def test_l5_relative_path_is_workspace_anchored(self):
        rel = Path("external-memory") / "SHARED_MEMORY.md"
        self.assertEqual(self.m._resolve(str(rel)), self.m.ROOT / rel)       # L5
        abs_p = Path("/tmp/x.md")
        self.assertEqual(self.m._resolve(str(abs_p)), abs_p)

    def test_clip_keeps_line_boundary(self):
        text = "가" * 50 + "\n" + "나" * 50
        cut = self.m._clip(text, 60)
        self.assertTrue(cut.endswith("(이하 생략 · 전문은 권위본)") or cut.endswith("(이하 생략 · 전문은 권위본)"), cut[-40:])
        self.assertNotIn("나", cut.split("\n…")[0], "줄 중간에서 잘렸다")


if __name__ == "__main__":
    unittest.main()
