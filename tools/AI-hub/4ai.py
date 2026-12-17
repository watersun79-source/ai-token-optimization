#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""호환 래퍼 — 옛 진입점 이름(`4ai.py`)으로 들어오는 크론·스크립트를 `ai_hub_cli.py` 로 넘긴다.

새 이름은 `tools/AI-hub/ai_hub_cli.py` 이다. 오라클 크론이 아직
`$HOME/4ai-hub/4ai.py …` 로 부르기 때문에 이 파일은 그 줄을 바꿀 때까지 남긴다
(2026-12-17 `4ai` → `AI-hub` 전환). 동작은 완전히 같다.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = HERE / "ai_hub_cli.py"
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
sys.argv[0] = str(CLI)
runpy.run_path(str(CLI), run_name="__main__")
