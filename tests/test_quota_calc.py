# -*- coding: utf-8 -*-
"""quota_calc v2 — 04:00 초기화 · 작업 종류 · 표 다시 맞춤 · 구간 학습(2026-12-12 실측 8점 요청)."""
import contextlib
import importlib.util
import io
import json
import os
import random
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "tools" / "long-memory" / "quota_calc.py"

# 2026-12-12 피클 실측(04:00 KST 0% 초기화 기준) — 시각, 실측 %, 그때 예측(있으면)
TRAJECTORY_2026_12_12 = [("07:50", 17, 13), ("07:54", 21, None), ("08:01", 25, None), ("08:08", 26, None),
                         ("08:27", 29, None), ("08:51", 36, 32), ("09:01", 39, 37), ("09:07", 44, 42)]


def load(tmp: str):
    os.environ["QUOTA_STATE_PATH"] = str(Path(tmp) / "QUOTA_STATE.json")
    os.environ["QUOTA_NO_PUSH"] = "1"
    spec = importlib.util.spec_from_file_location("quota_calc_under_test", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(os.environ.pop, "QUOTA_STATE_PATH", None)
        self.addCleanup(os.environ.pop, "QUOTA_NO_PUSH", None)
        self.qc = load(self.tmp.name)
        self.clock = [datetime(2026, 12, 12, 4, 0, 30, tzinfo=self.qc.KST)]
        self.qc.now_dt = lambda: self.clock[0]

    def at(self, hhmm: str, day: int = 12):
        h, m = map(int, hhmm.split(":"))
        self.clock[0] = datetime(2026, 12, day, h, m, 0, tzinfo=self.qc.KST)

    def run_cli(self, *argv) -> dict:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.qc.main(list(argv))
        return json.loads(buf.getvalue())

    def state(self) -> dict:
        return json.loads(Path(os.environ["QUOTA_STATE_PATH"]).read_text(encoding="utf-8"))


class ResetAndEvents(Base):
    def test_cycle_reset_zeroes_turns(self):
        self.at("23:00", 11)
        for _ in range(70):
            self.run_cli("add", "chat")
        self.assertEqual(self.state()["turns_today"], 70)
        self.at("04:05", 12)  # 04:00 KST 초기화 뒤 첫 호출
        out = self.run_cli("add", "chat")
        st = self.state()
        self.assertEqual(st["turns_today"], 1)  # v1 은 71 이었다(ctx_factor 상한에 붙음)
        self.assertEqual(st["cycle_id"], "2026-12-12")
        self.assertAlmostEqual(out["delta"], self.qc.COSTS_20X["chat"] * self.qc.ctx_factor(1), places=3)

    def test_name_count_is_n_times_cost(self):
        self.assertEqual(self.qc.parse_events(["tool:3", "read", "browse", "read:2"]),
                         {"tool": 3, "read": 3, "rbrowse": 1})
        costs = self.qc.COSTS_20X
        self.assertAlmostEqual(self.qc.turn_cost({"tool": 3}, costs, 0, 0.0), 3 * costs["tool"])

    def test_heavy_classes_cost_more_than_light(self):
        c = self.qc.COSTS_20X
        for heavy in ("tool", "browser", "image", "subagent"):
            self.assertGreater(c[heavy], c["chat"])
        self.assertGreater(c["browser"], c["rbrowse"])  # 원격 browse(글만)가 자체 브라우저보다 싸다
        self.assertGreater(c["tool"], c["read"])

    def test_v1_state_migrates_scale_into_table(self):
        Path(os.environ["QUOTA_STATE_PATH"]).write_text(json.dumps(
            {"used_pct": 44, "exact_pct": 44.0, "scale": 1.574, "cycle_id": "2026-12-12", "turns_today": 90}))
        self.at("09:10")
        out = self.run_cli("status")
        st = self.state() if Path(os.environ["QUOTA_STATE_PATH"]).exists() else None
        self.assertEqual(out["scale"], 1.0)
        self.assertEqual(out["model"], 2)
        self.assertIsNone(st and st.get("segments"))  # status 는 저장하지 않는다

    def test_refit_table_matches_documented_factors(self):
        old20 = self.qc._OLD_20X
        for k, v in self.qc.COSTS_20X.items():
            f = 1.5 if k in self.qc._LIGHT else 2.5
            self.assertAlmostEqual(v, round(old20[k] * f, 2), places=2, msg=k)


class Trajectory20261212(Base):
    def test_replay_eight_points_keeps_state_sane(self):
        """오늘 8점을 보정으로만 넣는다(턴 기록 없음) — 구간 8개가 남고, 값 · 단가가 유한하고 범위 안이다."""
        for hhmm, pct, _pred in TRAJECTORY_2026_12_12:
            self.at(hhmm)
            out = self.run_cli("calibrate", str(pct))
            self.assertEqual(out["used_pct"], pct)
        st = self.state()
        self.assertEqual(len(st["segments"]), 8)
        self.assertEqual([s["y"] for s in st["segments"]], [17, 4, 4, 1, 3, 7, 3, 5])
        self.assertAlmostEqual(st["segments"][0]["h"], 3.833, places=2)  # 04:00 부터
        fit = self.run_cli("fit")
        idle = fit["costs"]["idle_h"][1]
        self.assertGreater(idle, self.qc.COSTS_20X["idle_h"])  # 기록 없는 시간의 소모를 키운다
        self.assertLessEqual(idle, self.qc.COSTS_20X["idle_h"] * 6.0)

    def test_old_predictions_were_low_by_documented_ratio(self):
        """표를 다시 맞춘 근거 — 예측이 있던 4점의 구간 실측/예측 비가 가벼운 구간 ≈1.3, 무거운 구간 ≈2.1."""
        light = 17 / 13
        heavy = (36 - 29 + 39 - 36 + 44 - 39) / ((32 - 29) + (37 - 36) + (42 - 39))
        self.assertAlmostEqual(light, 1.31, places=2)
        self.assertAlmostEqual(heavy, 2.14, places=2)
        self.assertAlmostEqual(self.qc.REFIT_2026_12_12["light"], round(light * 1.147, 1), places=1)
        self.assertGreaterEqual(heavy * 1.15, self.qc.REFIT_2026_12_12["heavy"] - 0.05)


class Learning(Base):
    def test_learner_reaches_one_point_mae_on_synthetic_days(self):
        """참 단가를 표와 다르게 두고(tool ×1.35 · browser ×0.7 · chat ×1.2 · 기록 없는 시간 0.6/h · ctx 0.01) 정수 실측으로
        하루 8번 보정 — 사흘째 보정 직전 예측 오차(MAE)가 1%p 안."""
        qc = self.qc
        truth = dict(qc.COSTS_20X)
        truth.update(tool=truth["tool"] * 1.35, browser=truth["browser"] * 0.7, chat=truth["chat"] * 1.2,
                     read=truth["read"] * 0.8, idle_h=0.6)
        rnd = random.Random(7)
        mixes = [["chat"], ["tool"], ["tool", "read:2"], ["browser"], ["tool", "rbrowse"], ["image", "tool"],
                 ["edit", "read"], ["hourly"]]
        maes = []
        for day in range(3):
            base = datetime(2026, 12, 12 + day, 4, 0, 30, tzinfo=qc.KST)
            true_pct, turns, last_cp = 0.0, 0, base
            cps = set(rnd.sample(range(3, 36), 8))
            errs = []
            for k in range(36):
                self.clock[0] = base + timedelta(hours=3, minutes=k * 2 + rnd.randint(0, 1))
                ev = rnd.choice(mixes)
                turns += 1
                cnt = qc.parse_events(ev)
                true_pct += sum(n * truth[c] for c, n in cnt.items()) * qc.ctx_factor(turns, 0.01)
                self.run_cli("add", *ev)
                if k in cps:
                    true_pct += truth["idle_h"] * (self.clock[0] - last_cp).total_seconds() / 3600
                    last_cp = self.clock[0]
                    actual = round(true_pct)
                    errs.append(abs(self.run_cli("status")["exact_pct"] - actual))
                    self.run_cli("calibrate", str(actual))
            maes.append(sum(errs) / len(errs))
        self.assertLess(maes[2], 1.0, maes)
        self.assertLess(maes[2], maes[0], maes)
        fit = self.run_cli("fit")
        self.assertLess(fit["eval"]["loo_mae"], 1.0)
        self.assertGreater(fit["costs"]["tool"][1], fit["costs"]["tool"][0])      # 참값 쪽으로 올라감
        self.assertLess(fit["costs"]["browser"][1], fit["costs"]["browser"][0])  # 참값 쪽으로 내려감

    def test_segments_from_other_period_are_ignored(self):
        st = {"segments": [{"period": "15x", "t": [[1, {"tool": 10}]], "h": 0, "y": 50}]}
        costs, slope, segs = self.qc.model_for(st, "20x")
        self.assertEqual(segs, [])
        self.assertEqual(costs, self.qc.COSTS_20X)

    def test_solver_is_exact_on_clean_data(self):
        segs = [{"t": [[0, {"tool": 2}]], "h": 0, "y": 4.0}, {"t": [[0, {"chat": 4}]], "h": 0, "y": 2.0},
                {"t": [[0, {"tool": 1, "chat": 2}]], "h": 0, "y": 3.0}]
        prior = {"tool": 2.0, "chat": 0.5, "idle_h": 0.2}
        costs = self.qc.fit_costs(segs, prior, 0.0, ridge=1e-9)
        self.assertAlmostEqual(costs["tool"], 2.0, places=3)
        self.assertAlmostEqual(costs["chat"], 0.5, places=3)


if __name__ == "__main__":
    unittest.main()
