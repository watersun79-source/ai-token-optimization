# -*- coding: utf-8 -*-
"""저장소 기본 시험 묶음에 4-AI 허브 시험을 포함시킨다.

`python -m unittest discover -s tests` 가 이 모듈을 만나면 tools/4ai-hub/tests 전체를 편입한다.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HUB = ROOT / "tools" / "4ai-hub"
if str(HUB) not in sys.path:
    sys.path.insert(0, str(HUB))


import unittest as _unittest


class TestHubPackage(unittest.TestCase):
    def test_agents_registered(self):
        from four_ai_hub import schema
        self.assertEqual(schema.AGENTS, ("pickle", "chatgpt", "gemini", "claude"))

    def test_reward_ceiling(self):
        from four_ai_hub import reward
        self.assertEqual(len(reward.COMPONENTS), 9)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    suite.addTests(tests)
    sub = unittest.TestLoader()
    suite.addTests(sub.discover(str(HUB / "tests"), pattern="test_*.py",
                                top_level_dir=str(HUB / "tests")))
    return suite
