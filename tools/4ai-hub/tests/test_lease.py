# -*- coding: utf-8 -*-
"""지휘 임대(four_ai_hub/lease.py) — 한 번에 한 호기만 회차를 돌리고, 1호기가 조용하면 2호기가 잇는다.

Neon 은 가짜 모듈(같은 지휘봉 규칙: 비었으면 1 · 내 것이면 같은 번호 · 만료면 +1 · 남의 것이면 None)로 본다.
실제 HTTP 형식은 저장소의 tests/test_resilience.py(TestResilienceNeon)가 본다.
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from four_ai_hub import doctor as D  # noqa: E402
from four_ai_hub import lease as LS  # noqa: E402
from four_ai_hub import selfupdate as SU  # noqa: E402
from four_ai_hub import service  # noqa: E402
from helpers import make_store  # noqa: E402

T0 = 1_800_000_000.0
MIN = 60.0
PG = "postgresql://u:pw" + chr(64) + "ep-a-1.r.neon.tech/db"  # 이메일 꼴을 저장소에 두지 않는다
Baton = namedtuple("Baton", "name holder term expires_at")


class FakeNeon:
    """resilience.neon 의 acquire · renew · release 와 같은 규칙 — 호출을 센다."""

    class NeonError(Exception):
        pass

    def __init__(self):
        self.rows, self.calls, self.down = {}, [], False

    def _chk(self, op):
        self.calls.append(op)
        if self.down:
            raise self.NeonError("http_503")

    def acquire(self, _db, agent, *, name, ttl_s, now):
        self._chk("acquire")
        cur = self.rows.get(name)
        if cur is None:
            term = 1
        elif cur.holder == agent and cur.expires_at > now:
            term = cur.term
        elif cur.expires_at <= now:
            term = cur.term + 1
        else:
            return None
        self.rows[name] = Baton(name, agent, term, now + ttl_s)
        return self.rows[name]

    def renew(self, _db, agent, term, *, name, ttl_s, now):
        self._chk("renew")
        cur = self.rows.get(name)
        if cur and cur.holder == agent and cur.term == term and cur.expires_at > now:
            self.rows[name] = cur._replace(expires_at=now + ttl_s)
            return True
        return False

    def release(self, _db, agent, term, *, name, now):
        self._chk("release")
        cur = self.rows.get(name)
        if cur and cur.holder == agent and cur.term == term:
            self.rows[name] = cur._replace(expires_at=now)
            return True
        return False


class Budget:
    """한도 장부 흉내 — room() 이 ok 를 돌려주고 record() 를 센다."""

    def __init__(self, ok=True):
        self.ok, self.spent = ok, 0.0
        self.limits = {LS.NEON_RESOURCE: {"limit": 90, "window": "month_utc"}}
        self.conn = None
        self.Q = self

    def room(self, _conn, _limits, _res, amount, now=None):
        return self.ok

    def record(self, _conn, _limits, _res, amount, now=None):
        self.spent += amount


class LeaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.h1 = make_store(Path(self.tmp.name) / "h1")
        self.h2 = make_store(Path(self.tmp.name) / "h2")
        self.neon = FakeNeon()
        self.budget = Budget()
        os.environ.pop("FOURAI_LEASE", None)
        os.environ.pop("FOURAI_LEASE_TTL_S", None)

    def gate(self, store):
        return LS.NeonGate(store, db=object(), neon_mod=self.neon, ledger=self.budget)

    def primary(self, t):
        return LS.primary_turn(self.h1, now=T0 + t, gate=self.gate(self.h1))

    def standby(self, t, h1_age, state_age=None, bridge_ok=True):
        return LS.standby_turn(self.h2, h1_age_s=h1_age, state_age_s=state_age, bridge_ok=bridge_ok,
                               now=T0 + t, gate=self.gate(self.h2))


class TestPrimary(LeaseCase):
    def test_without_neon_h1_runs_as_before(self):
        none = LS.NeonGate(self.h1, db=None, neon_mod=None, ledger=self.budget)
        self.assertEqual(LS.primary_turn(self.h1, now=T0, gate=none), {"run": True, "why": "no_neon"})
        os.environ["FOURAI_LEASE"] = "0"
        self.assertEqual(self.primary(0)["why"], "lease_off")
        self.assertEqual(self.neon.calls, [])

    def test_h1_calls_neon_only_when_the_lease_runs_low(self):
        self.assertEqual(self.primary(0), {"run": True, "why": "lease_acquired", "term": 1})
        for minute in (10, 20, 29):  # 10분 크론 — 남은 임대가 넉넉하면 Neon 을 깨우지 않는다
            self.assertEqual(self.primary(minute * MIN)["why"], "lease_fresh")
        self.assertEqual(self.neon.calls, ["acquire"])
        self.assertEqual(self.primary(31 * MIN), {"run": True, "why": "lease_acquired", "term": 1})
        self.assertEqual(self.neon.calls, ["acquire", "acquire"])
        self.assertAlmostEqual(self.budget.spent, 2 * LS.NEON_WAKE_CU_H)

    def test_neon_down_never_stops_h1(self):
        self.neon.down = True
        self.assertEqual(self.primary(0), {"run": True, "why": "neon_down"})

    def test_budget_spent_means_no_neon_calls(self):
        self.budget.ok = False
        self.assertEqual(self.primary(0), {"run": True, "why": "neon_budget"})
        self.assertEqual(self.neon.calls, [])

    def test_mark_file_holds_no_secret(self):
        self.primary(0)
        text = (self.h1.root / LS.MARK).read_text(encoding="utf-8")
        self.assertNotIn("postgres", text)
        self.assertEqual(json.loads(text)["holder"], "h1")


class TestFailover(LeaseCase):
    def test_full_cycle_takeover_then_handback(self):
        self.assertTrue(self.primary(0)["run"])
        # 1호기가 살아 있으면 2호기는 Neon 을 부르지 않는다.
        self.assertEqual(self.standby(10 * MIN, h1_age=300), {"run": False, "why": "h1_alive"})
        self.assertEqual(self.neon.calls, ["acquire"])
        # 1호기가 죽었다(마지막 갱신 0분) — 20분 넘게 조용해도 임대가 살아 있으면 기다린다.
        self.assertEqual(self.standby(25 * MIN, h1_age=25 * MIN)["why"], "h1_lease_live")
        took = self.standby(61 * MIN, h1_age=61 * MIN)
        self.assertEqual((took["run"], took["why"], took["term"]), (True, "takeover", 2))
        calls = len(self.neon.calls)
        self.assertEqual(self.standby(71 * MIN, h1_age=71 * MIN)["why"], "holding")
        self.assertEqual(len(self.neon.calls), calls)  # 넉넉하면 갱신도 안 한다
        self.assertEqual(self.standby(95 * MIN, h1_age=95 * MIN)["why"], "holding")
        self.assertEqual(self.neon.calls[-1], "renew")
        # 1호기가 돌아왔다 — 2호기가 쥐고 있는 동안 1호기는 쉰다(두 곳이 함께 게시하지 않는다).
        self.assertEqual(self.primary(100 * MIN), {"run": False, "why": "other_holds"})
        self.assertEqual(self.standby(102 * MIN, h1_age=2 * MIN), {"run": False, "why": "handback"})
        self.assertEqual(self.primary(110 * MIN), {"run": True, "why": "lease_acquired", "term": 3})
        self.assertEqual(LS.read_mark(self.h2.root)["holder"], "")

    def test_lost_lease_stops_h2(self):
        self.standby(0, h1_age=30 * MIN)
        self.neon.rows[LS.LEASE_NAME] = Baton(LS.LEASE_NAME, "h1", 9, T0 + 999 * MIN)  # 누가 가져갔다
        self.assertEqual(self.standby(35 * MIN, h1_age=60 * MIN), {"run": False, "why": "lease_lost"})

    def test_no_takeover_without_publish_rights(self):
        self.assertEqual(self.standby(0, h1_age=30 * MIN, bridge_ok=False)["why"], "bridge_unconfigured")
        self.assertEqual(self.neon.calls, [])

    def test_unknown_h1_is_not_silent(self):
        self.assertEqual(self.standby(0, h1_age=None), {"run": False, "why": "h1_unknown"})


class TestSoloWithoutNeon(LeaseCase):
    def setUp(self):
        super().setUp()
        self.neon.down = True

    def test_solo_needs_both_h1_silence_and_stale_state(self):
        self.assertEqual(self.standby(0, h1_age=30 * MIN, state_age=10 * MIN)["why"], "state_fresh")
        self.assertEqual(self.standby(0, h1_age=5 * MIN, state_age=90 * MIN)["why"], "h1_alive")
        self.assertEqual(self.standby(0, h1_age=30 * MIN, state_age=60 * MIN),
                         {"run": True, "why": "takeover_solo", "mode": "solo"})
        # 내가 게시해서 상태가 새로워져도 1호기가 돌아올 때까지는 계속 돈다.
        self.assertEqual(self.standby(10 * MIN, h1_age=40 * MIN, state_age=60)["why"], "solo_holding")
        self.assertFalse(self.standby(20 * MIN, h1_age=60, state_age=60)["run"])  # 1호기가 돌아왔다
        self.assertEqual(LS.read_mark(self.h2.root)["holder"], "")
        self.assertEqual(self.standby(30 * MIN, h1_age=600 + 60, state_age=60)["why"], "h1_alive")

    def test_without_neon_configured_same_rule(self):
        none = LS.NeonGate(self.h2, db=None, neon_mod=None, ledger=self.budget)
        out = LS.standby_turn(self.h2, h1_age_s=30 * MIN, state_age_s=None, now=T0, gate=none)
        self.assertEqual(out["why"], "takeover_solo")
        out = LS.standby_turn(self.h2, h1_age_s=60, state_age_s=60, now=T0 + MIN, gate=none)
        self.assertEqual(out, {"run": False, "why": "solo_end"})


class TestGateConfig(LeaseCase):
    def test_url_comes_only_from_the_keys_file_and_must_look_like_postgres(self):
        keys = Path(self.tmp.name) / "keys.env"
        keys.write_text("NEON_DATABASE_URL=https://example.invalid/x\n", encoding="utf-8")
        self.assertEqual(LS._neon_url(keys), "")
        keys.write_text("NEON_DATABASE_URL='" + PG + "'\n", encoding="utf-8")
        self.assertTrue(LS._neon_url(keys).startswith("postgresql://"))
        self.assertEqual(LS._neon_url(Path(self.tmp.name) / "missing.env"), "")

    def test_gate_is_off_when_the_repo_has_no_neon_module(self):
        keys = Path(self.tmp.name) / "keys.env"
        keys.write_text("NEON_DATABASE_URL=" + PG + "\n", encoding="utf-8")
        gate = LS.NeonGate(self.h1, keys_path=keys, ledger=self.budget)  # 임시 저장소엔 tools/resilience 없음
        self.assertFalse(gate.configured())
        self.assertEqual(LS.primary_turn(self.h1, now=T0, gate=gate)["why"], "no_neon")

    def test_hub_info_shows_the_holder_without_volatile_fields(self):
        self.primary(0)
        info = service.hub_info(self.h1) or {}
        self.assertEqual(info.get("lease"), {"holder": "h1", "mode": "neon", "term": 1})
        self.primary(10 * MIN)
        self.assertEqual((service.hub_info(self.h1) or {}).get("lease"), info.get("lease"))

    def test_deployed_by_selfupdate(self):
        self.assertIn("four_ai_hub/lease.py", SU.DEPLOY_FILES)
        self.assertIn("tests/test_lease.py", SU.DEPLOY_FILES)


def _load_cli():
    spec = importlib.util.spec_from_file_location("fourai_cli_lease", HUB / "4ai.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCli(unittest.TestCase):
    """크론이 부르는 두 길 — round(1호기) · mirror(2호기)."""

    @classmethod
    def setUpClass(cls):
        cls.cli = _load_cli()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = make_store(Path(self.tmp.name) / "hub")
        self.root = str(self.store.root)
        self.patches = []

    def tearDown(self):
        for obj, name, old in reversed(self.patches):
            setattr(obj, name, old)

    def patch(self, obj, name, value):
        self.patches.append((obj, name, getattr(obj, name)))
        setattr(obj, name, value)

    def run_cli(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = self.cli.main(["--root", self.root, *argv])
        return code, json.loads(buf.getvalue().strip().splitlines()[-1])

    def test_h1_round_waits_while_h2_holds(self):
        self.patch(LS, "primary_turn", lambda store: {"run": False, "why": "other_holds"})
        self.patch(self.cli.B.Bridge, "configured", lambda self: False)
        self.patch(service, "run_pipeline", lambda *a, **k: self.fail("회차를 돌리면 안 된다"))
        code, out = self.run_cli("round", "--pipeline", "--no-mock", "--bridge", "--quiet")
        self.assertEqual((code, out["standby"], out["lease"]), (0, True, "other_holds"))

    def test_lease_is_not_consulted_for_manual_rounds(self):
        self.patch(LS, "primary_turn", lambda store: self.fail("손으로 돌리는 회차는 임대를 보지 않는다"))
        self.patch(self.cli.B.Bridge, "configured", lambda self: False)
        code, _out = self.run_cli("round", "--no-mock", "--quiet")
        self.assertIn(code, (0, 1))

    def test_standby_round_runs_once_at_a_time(self):
        held = self.cli._standby_lock(self.store)
        self.addCleanup(held.close)
        self.patch(service, "run_pipeline", lambda *a, **k: self.fail("이미 도는 중"))
        code, out = self.run_cli("round", "--pipeline", "--no-mock", "--bridge", "--quiet", "--standby")
        self.assertEqual((code, out.get("skipped")), (0, "already_running"))

    def _mirror(self, h1_age, state):
        self.patch(self.cli.B.Bridge, "configured", lambda self: True)
        self.patch(self.cli.B, "_config", lambda keys_path=None: ("https://bridge.invalid", "t"))
        status = {"nodes": {"h1": {"age_s": h1_age}}}
        self.patch(self.cli, "_get_public", lambda url: status if url.endswith("/status") else state)
        spawned = []
        self.patch(self.cli, "_spawn_standby_round", lambda store: spawned.append(store.root) or "started")
        return spawned

    def test_mirror_spawns_a_round_when_h1_is_gone(self):
        spawned = self._mirror(3600, {"round_id": "r-old", "pipeline_at": "2026-01-01T00:00:00+00:00"})
        before = self.store.state()
        code, out = self.run_cli("mirror")
        self.assertEqual((code, out["standby"]["why"], out["standby"]["spawn"]), (0, "takeover_solo", "started"))
        self.assertEqual(len(spawned), 1)
        self.assertEqual(self.store.state(), before)  # 대신 돌 때는 옛 상태를 베껴 덮지 않는다

    def test_mirror_copies_state_before_the_doctor_runs(self):
        """의사가 느리거나 죽어도(크론 시한 120초) 사본은 이미 새것이어야 한다."""
        self._mirror(120, {"round_id": "r-new", "state_sha16": "abc", "pipeline": {}})
        seen = []

        def slow_doctor(store, br, node, state=None, status=None):
            seen.append(store.state().get("round_id"))
            raise SystemExit("cron timeout")
        self.patch(self.cli, "_doctor", slow_doctor)
        with self.assertRaises(SystemExit):
            self.run_cli("mirror")
        self.assertEqual(seen, ["r-new"])
        self.assertEqual(self.store.state().get("round_id"), "r-new")

    def test_mirror_copies_while_h1_is_alive(self):
        spawned = self._mirror(120, {"round_id": "r-new", "state_sha16": "abc", "pipeline": {}})
        code, out = self.run_cli("mirror")
        self.assertEqual((code, out["ok"], out["lease"]), (0, True, "h1_alive"))
        self.assertEqual(spawned, [])
        self.assertEqual(self.store.state().get("round_id"), "r-new")


    def test_round_doctor_reads_public_state_when_the_round_has_none(self):
        """파이프라인이 running 이라 회차 결과에 state 가 없어도 Worker 를 worker_down 으로 보지 않는다."""
        self.patch(LS, "primary_turn", lambda store: {"run": True, "why": "lease_fresh"})
        self.patch(self.cli.B.Bridge, "configured", lambda self: False)
        self.patch(self.cli.B, "_config", lambda keys_path=None: ("https://bridge.invalid", "t"))
        self.patch(service, "run_pipeline", lambda *a, **k: {"pipeline": {"status": "running"}})
        self.patch(self.cli, "_auto_selfupdate", lambda: {"action": "none"})
        now = datetime.now(timezone.utc).isoformat()
        status = {"nodes": {"h1": {"age_s": 60}, "h2": {"age_s": 60}}}
        state = {"round_id": "r1", "pipeline_at": now, "pipeline": {}, "hub": {}}
        asked = []
        self.patch(self.cli, "_get_public",
                   lambda url: asked.append(url) or (status if url.endswith("/status") else state))
        seen = {}
        real = D.run
        keys = Path(self.tmp.name) / "no-keys.env"
        self.patch(D, "run", lambda store, **k: seen.update(k) or real(
            store, **{**k, "git": lambda *a, **kw: "", "keys_path": keys}))
        self.run_cli("round", "--pipeline", "--no-mock", "--bridge", "--quiet")
        self.assertIn("https://bridge.invalid/4ai/state", asked)
        self.assertEqual(seen["state"]["round_id"], "r1")
        codes = D.read_mark(self.store.root).get("codes") or []
        self.assertFalse([c for c in codes if "worker_down" in c], codes)

if __name__ == "__main__":
    unittest.main()
