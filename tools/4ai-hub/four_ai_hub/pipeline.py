# -*- coding: utf-8 -*-
"""순서형 4-AI 협업 파이프라인 — 1 ChatGPT → 2 Claude → 3 Gemini → 4 피클.

각 단계는 앞 단계의 산출물(`[확정]`·`[미검증]`·`[다음 할 일]`·열린 질문)을 이어받아
검증·보완하고, 다음 단계로 `handoff` 를 넘긴다. 마지막 피클 턴이 공용 기억과 대조해
최종 합의·강화학습 보상을 확정한다.

상태 기계
  waiting → submitted(턴 기록) → handed_off
  · 차례가 아닌 AI 의 제출은 거절한다(순서 보장).
  · 중간에 끊기면 `pipeline.json` 이 남아 다음 회차에 그 차례부터 이어간다.
"""
from __future__ import annotations

import json
from pathlib import Path

from .store import _atomic_write

ORDER = ("chatgpt", "claude", "gemini", "pickle")
ROLES = {
    "chatgpt": "초안·가설 제시 — 질문을 쪼개고 확인해야 할 것을 먼저 올린다",
    "claude": "검증·반박 — 1단계의 확정을 근거로 확인하고, 틀린 것은 refute 로 남긴다",
    "gemini": "보완·연결 — 남은 미검증을 채우고 증거를 붙인다",
    "pickle": "최종 합의·강화학습 — 공용 기억과 대조해 확정/미검증을 가르고 보상을 확정한다",
}


def new_pipeline(question: str, canonical: str, at: str, round_id: str = "") -> dict:
    return {
        "id": round_id or f"p-{at}",
        "question": question,
        "canonical_sha": canonical,
        "created_at": at,
        "status": "running",
        "turns": [{"seq": i + 1, "agent": a, "role": ROLES[a], "status": "waiting",
                   "mode": None, "submission_id": None, "started_at": None,
                   "completed_at": None, "handoff_out": None}
                  for i, a in enumerate(ORDER)],
        "used": [],
        "submissions": [],
    }


def expected_agent(pipeline: dict) -> str | None:
    for turn in pipeline.get("turns", []):
        if turn["status"] == "waiting":
            return turn["agent"]
    return None


def progress(pipeline: dict) -> str:
    done = sum(1 for t in pipeline["turns"] if t["status"] in ("submitted", "handed_off", "skipped"))
    return f"{done}/{len(pipeline['turns'])}"


def turn_for(pipeline: dict, agent: str) -> dict | None:
    for t in pipeline.get("turns", []):
        if t["agent"] == agent:
            return t
    return None


def build_handoff(consensus: dict, submissions: list[dict], from_agent: str,
                  canonical: str, question: str) -> dict:
    """앞 단계 산출물을 다음 AI 가 바로 쓸 수 있는 한 장으로 접는다."""
    confirmed, unverified, open_q = [], [], []
    for c in consensus.get("clusters", []):
        item = {"key": c["key"], "text": c["text"], "agents": c["agents"],
                "consensus": c["consensus"]}
        if c["status"] == "확정":
            confirmed.append(item)
        else:
            unverified.append(item)
        if len(c["agents"]) < 2:
            open_q.append(c["key"])
    actions = []
    for s in submissions:
        if s.get("agent") in (from_agent, "") or from_agent == "all":
            actions.extend(s.get("next_actions") or [])
    return {
        "from": from_agent,
        "to": next_agent(from_agent),
        "question": question,
        "canonical_sha": canonical,
        "confirmed": confirmed[:6],
        "unverified": unverified[:6],
        "conflicts": consensus.get("conflicts", [])[:4],
        "open_questions": open_q[:6],
        "next_actions": list(dict.fromkeys(actions))[:6],
        "instruction": (
            "앞 단계의 [확정]만 전제로 삼는다. [미검증]은 근거를 붙여 확정하거나 refute 로 반박한다. "
            "없는 근거를 만들지 않고, 개인정보를 쓰지 않는다."
        ),
    }


def next_agent(agent: str) -> str | None:
    try:
        idx = ORDER.index(agent)
    except ValueError:
        return ORDER[0]
    return ORDER[idx + 1] if idx + 1 < len(ORDER) else None


def handoff_text(handoff: dict) -> str:
    def rows(items, label):
        if not items:
            return f"- {label}: 없음"
        return "\n".join(f"- {label}: {i['text'][:160]} ({i['key']})" for i in items[:3])

    return (
        f"[앞 단계: {handoff['from']}] 질문: {handoff['question']}\n"
        + rows(handoff.get("confirmed"), "[확정]") + "\n"
        + rows(handoff.get("unverified"), "[미검증]") + "\n"
        + ("- [충돌] " + "; ".join(c["key"] for c in handoff.get("conflicts") or []) + "\n"
           if handoff.get("conflicts") else "")
        + ("- [다음 할 일] " + "; ".join(handoff.get("next_actions") or [])[:400] + "\n"
           if handoff.get("next_actions") else "")
        + handoff.get("instruction", "")
    )


def record_turn(pipeline: dict, agent: str, submission: dict, mode: str,
                handoff_out: dict | None) -> dict:
    want = expected_agent(pipeline)
    if want != agent:
        raise ValueError(f"turn_order: expected={want} got={agent}")
    turn = turn_for(pipeline, agent)
    turn["status"] = "handed_off" if handoff_out else "submitted"
    turn["mode"] = mode
    turn["submission_id"] = submission.get("submission_id")
    turn["completed_at"] = submission.get("created_at")
    turn["handoff_out"] = handoff_out
    pipeline["used"].append(submission.get("submission_id"))
    pipeline["submissions"].append(submission)
    if expected_agent(pipeline) is None:
        pipeline["status"] = "completed"
        pipeline["completed_at"] = submission.get("created_at")
    return pipeline


def summary(pipeline: dict | None) -> dict | None:
    if not pipeline:
        return None
    cur = expected_agent(pipeline)
    return {
        "order": list(ORDER),
        "id": pipeline.get("id"),
        "question": pipeline.get("question"),
        "status": pipeline.get("status"),
        "progress": progress(pipeline) if pipeline.get("turns") else "0/4",
        "current": cur,
        "current_role": ROLES.get(cur) if cur else None,
        "turns": [{k: t.get(k) for k in ("seq", "agent", "status", "mode", "submission_id",
                                         "completed_at")} for t in pipeline.get("turns", [])],
    }


class PipelineStore:
    """pipeline.json 하나를 원자적으로 읽고 쓴다."""

    def __init__(self, root: str | Path):
        self.path = Path(root).expanduser().resolve() / "pipeline.json"

    def load(self) -> dict | None:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, pipeline: dict) -> None:
        _atomic_write(self.path, json.dumps(pipeline, ensure_ascii=False, indent=2) + "\n")

    def clear(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass
