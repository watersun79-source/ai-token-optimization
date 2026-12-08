# -*- coding: utf-8 -*-
"""허브 의사(four_ai_hub/doctor.py) — 공개 상태만 보고 문제를 찾고, 바뀔 때만 한 번 알린다."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HUB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HUB))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from four_ai_hub import doctor as D  # noqa: E402
from four_ai_hub import memory, service  # noqa: E402
from four_ai_hub import selfupdate as SU  # noqa: E402
from helpers import make_store  # noqa: E402

T0 = 1_800_000_000.0
HOOK = "https://hooks.slack.com/services/T000/B000/xxxxxxxx"


def iso(seconds_ago: float, at: float = T0) -> str:
    return datetime.fromtimestamp(at - seconds_ago, timezone.utc).isoformat(timespec="seconds")


def healthy_status():
    node = {"age_s": 120, "tests_ok": True, "disk_pct": 17.0, "head": "abc"}
    return {"nodes": {"h1": dict(node), "h2": dict(node)}}


def healthy_state(at: float = T0):
    return {"pipeline_at": iso(300, at), "canonical_sha": "x",
            "pipeline": {"status": "running", "current": "gemini", "id": "p-" + iso(600, at),
                         "turns": [{"agent": "chatgpt", "completed_at": iso(400, at)}, {"agent": "gemini"}]},
            "hub": {"in_sync": True, "last_selfupdate": {"at": iso(3600, at), "action": "updated"}}}


def codes(findings):
    return sorted(f"{f['level']}:{f['code']}:{f['target']}" for f in findings)


class TestDiagnose(unittest.TestCase):
    def test_healthy_hub_has_no_findings(self):
        self.assertEqual(D.diagnose(state=healthy_state(), status=healthy_status(), now=T0), [])
        self.assertEqual(D.level([]), "ok")

    def test_each_problem_is_named(self):
        st, ss = healthy_state(), healthy_status()
        ss["nodes"]["h1"]["age_s"] = 1500
        ss["nodes"]["h2"]["tests_ok"] = False
        ss["nodes"]["h2"]["disk_pct"] = 91.0
        st["pipeline_at"] = iso(4000)
        st["pipeline"]["turns"][0]["completed_at"] = iso(3600)
        st["hub"].update(in_sync=False, last_selfupdate={"at": iso(9000), "action": "busy"},
                         quota={"gemini_flash": {"state": "resting", "rest_until": "2026-12-08T08:00+00:00"}},
                         lease={"holder": "h2", "mode": "neon"})
        local = {"node": "h2", "behind_s": 9000, "mismatch_s": 8000, "dirty": ["WARM.md"]}
        got = codes(D.diagnose(state=st, status=ss, now=T0, local=local))
        self.assertEqual(got, sorted([
            "critical:node_silent:h1", "warn:tests_failing:h2", "warn:disk_high:h2",
            "critical:state_stale:hub", "warn:turn_stuck:gemini", "warn:deploy_stuck:hub",
            "info:quota_resting:gemini_flash", "warn:failover_active:h2",
            "warn:copy_behind:h2", "warn:memory_copy_mismatch:h2", "warn:memory_local_edit:h2"]))

    def test_fresh_deploy_gap_is_not_a_problem(self):
        st = healthy_state()
        st["hub"].update(in_sync=False, last_selfupdate={"at": iso(1200), "action": "updated"})
        self.assertEqual(D.diagnose(state=st, status=healthy_status(), now=T0), [])
        st["hub"]["last_selfupdate"] = {"at": iso(60), "action": "rejected"}
        self.assertEqual(codes(D.diagnose(state=st, status=healthy_status(), now=T0)),
                         ["warn:deploy_stuck:hub"])

    def test_deploy_wait_counts_from_new_code_not_last_install(self):
        st = healthy_state()  # 조용한 7시간 뒤 첫 병합: 마지막 설치는 오래됐지만 새 코드는 방금 들어왔다
        st["hub"].update(in_sync=False, source_at=iso(300), last_selfupdate={"at": iso(7 * 3600), "action": "updated"})
        self.assertEqual(D.diagnose(state=st, status=healthy_status(), now=T0), [])
        st["hub"]["source_at"] = iso(3 * 3600)
        self.assertEqual(codes(D.diagnose(state=st, status=healthy_status(), now=T0)), ["warn:deploy_stuck:hub"])

    def test_render_sleeping_between_pings_is_normal(self):
        ss = healthy_status()
        ss["render"] = {"url": "https://view.example", "last_ok_age_s": 1295}  # 30분 간격 · 15분 잠
        self.assertEqual(D.diagnose(state=healthy_state(), status=ss, now=T0), [])
        ss["render"]["last_ok_age_s"] = 4 * 3600
        self.assertEqual(codes(D.diagnose(state=healthy_state(), status=ss, now=T0)), ["warn:render_stale:render"])
        ss["render"] = None  # RENDER_URL 이 없으면 보지 않는다
        self.assertEqual(D.diagnose(state=healthy_state(), status=ss, now=T0), [])

    def test_worker_unreachable(self):
        self.assertEqual(codes(D.diagnose(state=None, status=None, now=T0)), ["critical:worker_down:worker"])

    def test_gemini_worker_health(self):
        st = healthy_state()
        st["hub"]["gemini_worker"] = {"state": "silent"}
        self.assertIn("critical:gemini_worker_down:gemini", codes(D.diagnose(state=st, status=healthy_status(), now=T0)))
        st["hub"]["gemini_worker"] = {"state": "failing", "error": "http_404"}
        found = D.diagnose(state=st, status=healthy_status(), now=T0)
        self.assertIn("warn:gemini_failing:gemini", codes(found))
        self.assertIn("http_404", [f["detail"] for f in found if f["code"] == "gemini_failing"][0])
        st["hub"]["gemini_worker"] = {"state": "ok"}
        self.assertEqual(codes(D.diagnose(state=st, status=healthy_status(), now=T0)), [])

    def test_bridge_calls_outside_the_ledger(self):
        from datetime import datetime, timezone
        day = datetime.fromtimestamp(T0, timezone.utc).date().isoformat()
        st = healthy_state()
        st["hub"].setdefault("quota", {})["workers_ai_gpt_oss"] = {"used": 0, "limit": 30, "state": "resting"}
        found = D.diagnose(state=st, status=healthy_status(), now=T0, llm={"day": day, "used": 30, "cap": 30})
        self.assertIn("warn:bridge_unaccounted:worker", codes(found))
        st["hub"]["quota"]["workers_ai_gpt_oss"]["used"] = 27
        self.assertNotIn("warn:bridge_unaccounted:worker",
                         codes(D.diagnose(state=st, status=healthy_status(), now=T0,
                                          llm={"day": day, "used": 30, "cap": 30})))
        self.assertNotIn("warn:bridge_unaccounted:worker",  # 날이 다르면(UTC 자정 직후) 대조하지 않는다
                         codes(D.diagnose(state=st, status=healthy_status(), now=T0,
                                          llm={"day": "2000-01-01", "used": 30})))

    def test_kv_write_errors_from_worker_health(self):
        """Worker /health 의 kv_last_error — KV 무료 쓰기 1,000/일 소진은 위급, 그 밖의 쓰기 오류는 경고(2026-12-08)."""
        ok = dict(state=healthy_state(), status=healthy_status(), now=T0)
        quota = {"ts": T0 - 120, "op": "put", "key": "4ai", "detail": "KV put() limit exceeded for the day.", "quota": True}
        found = D.diagnose(**ok, kv=quota)
        self.assertIn("critical:kv_quota:worker", codes(found))
        self.assertNotIn("limit exceeded", json.dumps(found))  # 원문은 싣지 않는다
        self.assertIn("warn:kv_write_failing:worker",
                      codes(D.diagnose(**ok, kv={**quota, "quota": False})))
        self.assertEqual(D.diagnose(**ok, kv={**quota, "ts": T0 - 7200}), [])  # 1시간 지난 오류는 끝난 일
        self.assertEqual(D.diagnose(**ok, kv=None), [])
        odd = D.diagnose(**ok, kv={**quota, "key": "https://x.example/?token=abc"})
        self.assertIn("key=other", odd[0]["detail"])
        self.assertIn("kv_quota", D.FIX)

    def test_turn_age_falls_back_to_pipeline_start(self):
        pl = {"id": "p-" + iso(4000), "turns": [{"agent": "chatgpt"}]}
        self.assertAlmostEqual(D._turn_age(pl, T0), 4000, delta=1)


class TestFireWatcherSilent(unittest.TestCase):
    """2026-12-08 10:04~16:40 KST: 감시가 Fire 를 6시간 반 안 보냈는데 아무도 몰랐다 — 연속 no_fire 를 경고로."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def rows(self, reasons):
        """reasons: 오래된 것부터, 20분 간격으로 끝난 파이프라인의 claude 차례 이유("done" = 제출)."""
        from four_ai_hub import digest as DG
        out = []
        for i, why in enumerate(reasons):
            end = datetime.fromtimestamp(T0 - (len(reasons) - i) * 1200, timezone.utc).isoformat()
            turn = ({"agent": "claude", "status": "handed_off", "reason": ""} if why == "done"
                    else {"agent": "claude", "status": "skipped", "reason": why})
            out.append(json.dumps({"id": f"p{i}", "completed_at": end, "turns": [turn]}))
        (self.root / DG.PIPELINES).write_text("\n".join(out) + "\n", encoding="utf-8")

    def test_three_no_fire_in_a_row_warn(self):
        self.rows(["done", "no_fire;skip_now", "quota_paced;skip_now", "no_fire;skip_now", "no_fire;skip_now"])
        self.assertEqual(D.no_fire_streak(self.root, T0), 3)  # 고르게 쓰기로 닫힌 차례는 끊지 않는다
        found = D.diagnose(state=healthy_state(), status=healthy_status(), now=T0, no_fire=3)
        self.assertEqual(codes(found), ["warn:fire_watcher_silent:claude"])
        self.assertIn("claude_fire_watcher", found[0]["fix"])

    def test_a_submitted_turn_breaks_the_streak(self):
        self.rows(["no_fire;skip_now", "no_fire;skip_now", "done", "no_fire;skip_now"])
        self.assertEqual(D.no_fire_streak(self.root, T0), 1)
        self.assertEqual(D.diagnose(state=healthy_state(), status=healthy_status(), now=T0, no_fire=1), [])

    def test_old_pipelines_do_not_count(self):
        self.rows(["no_fire;skip_now"] * 4)
        self.assertEqual(D.no_fire_streak(self.root, T0 + 4 * 3600), 0)
        self.assertEqual(D.no_fire_streak(Path(self.tmp.name) / "missing", T0), 0)


class TestPosting(unittest.TestCase):
    def test_post_only_when_the_problem_set_changes(self):
        bad = [D._f("node_silent", "critical", "h1", "age_s=1500")]
        self.assertEqual(D.should_post(bad, {}, T0), "changed")
        mark = {"key": D.key(bad), "post_at": T0}
        bad2 = [D._f("node_silent", "critical", "h1", "age_s=2900")]  # 숫자만 바뀜
        self.assertEqual(D.should_post(bad2, mark, T0 + 1800), "")
        self.assertEqual(D.should_post(bad2, mark, T0 + D.REMIND_S), "remind")
        self.assertEqual(D.should_post([], mark, T0), "resolved")
        info = [D._f("quota_resting", "info", "gemini_flash")]
        self.assertEqual(D.should_post(info, {}, T0), "")  # 정보는 알리지 않는다

    def test_slack_text_has_codes_and_fixes_only(self):
        text = D.slack_text([D._f("node_silent", "critical", "h1", "age_s=1500")], "h2", "changed")
        self.assertIn("node_silent", text)
        self.assertIn("lease", text)
        self.assertEqual(D.slack_text([], "h1", "resolved"), "[4-AI 허브 · h1] 모두 정상으로 돌아왔다.")

    def test_webhook_must_be_slack(self):
        with tempfile.TemporaryDirectory() as tmp:
            keys = Path(tmp) / "k.env"
            keys.write_text("SLACK_WEBHOOK_URL=https://evil.invalid/x\n", encoding="utf-8")
            self.assertEqual(D.slack_url(keys), "")
            keys.write_text(f"SLACK_WEBHOOK_URL={HOOK}\n", encoding="utf-8")
            self.assertEqual(D.slack_url(keys), HOOK)


class FakeResp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = make_store(Path(self.tmp.name) / "hub")
        self.keys = Path(self.tmp.name) / "keys.env"
        self.keys.write_text(f"SLACK_WEBHOOK_URL={HOOK}\n", encoding="utf-8")
        self.sent = []
        os.environ.pop("FOURAI_DOCTOR", None)

    def opener(self, req, timeout=None):
        self.sent.append(json.loads(req.data.decode("utf-8"))["text"])
        return FakeResp()

    def run_doc(self, node, status, t, state=None, force=False):
        return D.run(self.store, node=node, state=state or healthy_state(T0 + t), status=status,
                     keys_path=self.keys, now=T0 + t, force=force, opener=self.opener,
                     git=lambda *a, **k: "")

    def test_cadence_dedup_and_resolution(self):
        bad = healthy_status()
        bad["nodes"]["h2"]["age_s"] = 5000
        out = self.run_doc("h1", bad, 0)
        self.assertEqual((out["level"], out["posted"], out["why"]), ("critical", True, "changed"))
        self.assertEqual(self.run_doc("h1", bad, 600)["action"], "recent")  # 30분에 한 번
        self.assertIsNone(self.run_doc("h1", bad, 1800)["posted"])  # 같은 문제 — 다시 알리지 않는다
        out = self.run_doc("h1", healthy_status(), 3600)
        self.assertEqual((out["level"], out["why"]), ("ok", "resolved"))
        self.assertEqual(len(self.sent), 2)
        self.assertNotIn(HOOK, json.dumps(D.read_mark(self.store.root)))

    def test_h2_speaks_only_when_h1_cannot(self):
        bad = healthy_status()
        bad["nodes"]["h2"]["tests_ok"] = False
        self.assertIsNone(self.run_doc("h2", bad, 0)["posted"])  # 1호기가 살아 있으면 1호기가 알린다
        bad["nodes"]["h1"]["age_s"] = 3000
        self.assertTrue(self.run_doc("h2", bad, 1800)["posted"])
        self.assertIn("node_silent", self.sent[-1])

    def test_failed_post_retries_next_time(self):
        bad = healthy_status()
        bad["nodes"]["h2"]["age_s"] = 5000
        self.opener = lambda req, timeout=None: (_ for _ in ()).throw(OSError("down"))
        self.assertFalse(self.run_doc("h1", bad, 0)["posted"])
        self.sent = []
        self.opener = TestRun.opener.__get__(self)
        self.assertTrue(self.run_doc("h1", bad, 1800)["posted"])

    def test_without_webhook_it_only_records(self):
        self.keys.write_text("", encoding="utf-8")
        bad = healthy_status()
        bad["nodes"]["h2"]["age_s"] = 5000
        out = self.run_doc("h1", bad, 0)
        self.assertEqual((out["level"], out["posted"]), ("critical", None))
        self.assertEqual(D.public(self.store), {"level": "critical", "codes": ["critical:node_silent:h2"]})
        self.assertEqual((service.hub_info(self.store) or {}).get("doctor"), D.public(self.store))

    def test_off_switch(self):
        os.environ["FOURAI_DOCTOR"] = "0"
        self.addCleanup(os.environ.pop, "FOURAI_DOCTOR", None)
        self.assertEqual(self.run_doc("h1", healthy_status(), 0), {"action": "disabled"})


@unittest.skipUnless(subprocess.run(["git", "--version"], capture_output=True).returncode == 0, "git 없음")
class TestLocalCopy(unittest.TestCase):
    """백업 대조 — 이 호기 사본 ≠ GitHub main · 기억 지문 ≠ 게시본이 2시간 넘게 이어질 때만."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        for name in ("HOT.md", "WARM.md", "RESTORE.md"):
            (self.repo / name).write_text(f"# {name}\n", encoding="utf-8")
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t" + chr(64) + "t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t" + chr(64) + "t"}
        for cmd in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "init"]):
            subprocess.run(["git", "-C", str(self.repo), *cmd], check=True, env=env, capture_output=True)
        self.head = D._git(self.repo, "rev-parse", "HEAD")
        self.sha = memory.canonical_sha(self.repo)

    def git(self, remote):
        def fake(repo, *args, **kw):
            if args[0] == "ls-remote":
                return f"{remote}\trefs/heads/main"
            return D._git(repo, *args)
        return fake

    def test_same_copy_is_clean(self):
        out = D.local_copy(self.repo, self.sha, {}, T0, "h1", git=self.git(self.head))
        self.assertEqual((out["behind_s"], out["mismatch_s"], out["dirty"]), (0, 0, []))

    def test_lag_is_timed_from_first_sight(self):
        out = D.local_copy(self.repo, "other", {}, T0, "h2", git=self.git("f" * 40))
        self.assertEqual((out["behind_since"], out["mismatch_since"]), (T0, T0))
        mark = {"behind_since": out["behind_since"], "mismatch_since": out["mismatch_since"]}
        later = D.local_copy(self.repo, "other", mark, T0 + 7300, "h2", git=self.git("f" * 40))
        self.assertEqual((later["behind_s"], later["mismatch_s"]), (7300, 7300))

    def test_uncommitted_memory_edit_is_seen(self):
        (self.repo / "WARM.md").write_text("changed\n", encoding="utf-8")
        out = D.local_copy(self.repo, None, {}, T0, "h1", git=self.git(self.head))
        self.assertEqual(out["dirty"], ["WARM.md"])


class TestDeploy(unittest.TestCase):
    def test_in_selfupdate_list(self):
        self.assertIn("four_ai_hub/doctor.py", SU.DEPLOY_FILES)
        self.assertIn("tests/test_doctor.py", SU.DEPLOY_FILES)


if __name__ == "__main__":
    unittest.main()
