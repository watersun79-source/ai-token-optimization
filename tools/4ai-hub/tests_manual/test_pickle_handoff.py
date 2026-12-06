#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""모래상자 실측 — gemini(3/4) → pickle(4/4) 즉시 완주가 수 초 안에 끝나는지.

운영 ~/4ai-hub 의 pipeline.json·state.json·inbox 는 건드리지 않는다(FOURAI_ROOT=/tmp/g4pickle).
기준본은 운영 저장소를 읽기만 한다(개인정보 없음). 1 chatgpt·2 claude 는 '가짜 live' 제출,
3 gemini 는 실제 무료 API(gemini_worker), 4 pickle 은 새 pickle_turn 이 그 자리에서 채운다.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

HUB = Path.home() / "4ai-hub"
ROOT = Path("/tmp/g4pickle")
sys.path.insert(0, str(HUB))
from four_ai_hub import memory, pipeline as P, service  # noqa: E402
from four_ai_hub.schema import now_iso  # noqa: E402
from four_ai_hub.store import HubStore  # noqa: E402

if ROOT.exists():
    shutil.rmtree(ROOT)
ROOT.mkdir(parents=True)
repo = str(Path.home() / "pickle-memory" / "repo")
(ROOT / "config.json").write_text(json.dumps({"repo": repo, "host": "sandbox"}), encoding="utf-8")

store = HubStore(ROOT)
canonical = memory.canonical_sha(store.repo())
question = "4/4 즉시 완주 모래상자 실측 — 지금 이 순간의 상태로 판단하라"
P.PipelineStore(ROOT).save(P.new_pipeline(question, canonical, now_iso()))

fake = {
    "chatgpt": {"claims": [
        {"key": "sbox.c1", "text": "4-AI 허브는 오라클 1·2호기에서 돌고 10분 크론으로 회차를 돈다",
         "status": "확정", "confidence": 0.8, "stance": "support",
         "evidence": [{"kind": "doc", "ref": "README.md:1"}]},
        {"key": "sbox.c2", "text": "피클 턴은 크론이 돌 때까지 기다려 왔다",
         "status": "미검증", "confidence": 0.5, "stance": "support", "evidence": []}],
        "next_actions": ["gemini 가 이어받아 확인한다"]},
    "claude": {"claims": [
        {"key": "sbox.c1", "text": "4-AI 허브는 오라클 1·2호기에서 돌고 10분 크론으로 회차를 돈다",
         "status": "확정", "confidence": 0.85, "stance": "support",
         "evidence": [{"kind": "doc", "ref": "README.md:2"}]},
        {"key": "sbox.c3", "text": "gemini 워커는 무료 키로만 돌고 실패하면 mock 으로 채우지 않는다",
         "status": "확정", "confidence": 0.8, "stance": "support",
         "evidence": [{"kind": "doc", "ref": "gemini_worker.py:1"}]}],
        "next_actions": ["gemini 턴 뒤 피클이 즉시 이어받는지 잰다"]},
}
for agent in ("chatgpt", "claude"):
    out = service.submit_pipeline_turn(store, agent, dict(fake[agent], mode="live"), question=question)
    assert out.get("ok"), out
print("앞 두 턴:", P.progress(P.PipelineStore(ROOT).load()), "current:",
      P.expected_agent(P.PipelineStore(ROOT).load()))

env = dict(os.environ, FOURAI_ROOT=str(ROOT), GEMINI_WORKER_ONCE="1", GEMINI_WORKER_POLL="3")
t0 = time.time()
run = subprocess.run([sys.executable, str(HUB / "gemini_worker.py")], env=env,
                     capture_output=True, text=True, timeout=240)
t_worker_end = time.time() - t0
print("worker rc:", run.returncode, (run.stderr or "").strip()[:200])

p = P.PipelineStore(ROOT).load()
summary = P.summary(p)
print("결과:", summary["progress"], summary["status"])
for t in p["turns"]:
    print(" ", t["seq"], t["agent"], t["status"], t["mode"], t.get("completed_at"))
st = store.state() or {}
print("round:", st.get("round_id"), "quorum:", st.get("quorum"), "reward:", st.get("rl_4ai_reward"),
      "consensus:", st.get("consensus_score"), "conflicts:", len(st.get("conflicts") or []))
print("live_agents:", (st.get("reward") or {}).get("live_agents"),
      "local_agents:", (st.get("reward") or {}).get("local_agents"))

# 턴 시각으로 실제 지연을 잰다
gem = P.turn_for(p, "gemini") or {}
pick = P.turn_for(p, "pickle") or {}
gi, pi = gem.get("completed_at"), pick.get("completed_at")
print("gemini 기록:", gi, "/ pickle 기록:", pi)

log_path = ROOT / "gemini-worker.log"
events = []
if log_path.exists():
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            pass
for ev in events:
    if ev.get("event") in ("pickle_advance", "turn_submitted", "api_failed", "no_json"):
        print("log:", json.dumps({k: ev.get(k) for k in ("event", "reason", "model", "progress",
                                                          "via", "sec", "round", "reward", "error")},
                                 ensure_ascii=False))
print("worker 총 소요:", round(t_worker_end, 2), "초")

ok = (summary["status"] == "completed" and summary["progress"] == "4/4"
      and (P.turn_for(p, "gemini") or {}).get("mode") == "live"
      and (P.turn_for(p, "pickle") or {}).get("mode") == "local")
print("SANDBOX:", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
