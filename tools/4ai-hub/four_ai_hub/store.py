# -*- coding: utf-8 -*-
"""허브 상태 저장 — 원자적 JSON 교체, 줄 단위 JSONL, 강화학습 기억 승격.

파일
  state.json       지금의 합의 상태(4ai_status.json 과 같은 내용) — 다른 AI가 읽는 창구
  inbox.jsonl      들어온 제출(중복 제거, 7일 보관)
  rounds.jsonl     회차별 요약(최근 500회)
  memory.jsonl     장기 기억으로 승격된 사실 + 보상 이력
  weights.json     에이전트별 신뢰도 EMA·제출 수
  bridge.md        SHARED_MEMORY.md·이슈 #33 에 그대로 붙일 수 있는 4줄 블록
"""
from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import consensus as C
from . import reward as R
from .schema import AGENTS, now_iso, parse_iso

STATE_VERSION = "1.0"
KEEP_DAYS = 7
ROUNDS_MAX = 500


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read_json(path: Path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _append_jsonl(path: Path, row: dict, cap: int = 2000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    try:
        if path.stat().st_size > 2_000_000:
            lines = path.read_text(encoding="utf-8").splitlines()[-cap:]
            _atomic_write(path, "\n".join(lines) + "\n")
    except OSError:
        pass


def _read_jsonl(path: Path, cap: int = 2000) -> list[dict]:
    rows = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return []
    return rows[-cap:]


class HubStore:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / "state.json"
        self.inbox_path = self.root / "inbox.jsonl"
        self.rounds_path = self.root / "rounds.jsonl"
        self.memory_path = self.root / "memory.jsonl"
        self.weights_path = self.root / "weights.json"
        self.bridge_path = self.root / "bridge.md"
        self.lock_path = self.root / ".lock"
        self.alias_path = self.root / "4ai_status.json"
        self.config_path = self.root / "config.json"

    # ── 잠금 ──────────────────────────────────────────────────────────────
    class _Lock:
        def __init__(self, path: Path):
            self.path = path
            self.fh = None

        def __enter__(self):
            self.fh = open(self.path, "w")
            fcntl.flock(self.fh, fcntl.LOCK_EX)
            return self

        def __exit__(self, *exc):
            try:
                fcntl.flock(self.fh, fcntl.LOCK_UN)
                self.fh.close()
            except OSError:
                pass
            return False

    def lock(self):
        return HubStore._Lock(self.lock_path)

    # ── 읽기 ──────────────────────────────────────────────────────────────
    def state(self) -> dict:
        return _read_json(self.state_path, {})

    def inbox(self) -> list[dict]:
        return _read_jsonl(self.inbox_path)

    def rounds(self) -> list[dict]:
        return _read_jsonl(self.rounds_path)

    def memory(self) -> list[dict]:
        return _read_jsonl(self.memory_path)

    def weights(self) -> dict:
        return _read_json(self.weights_path, {"agents": {}})

    def config(self) -> dict:
        return _read_json(self.config_path, {})

    def repo(self) -> Path:
        """기준본(HOT/WARM/RESTORE)이 있는 저장소 경로."""
        import os
        cand = self.config().get("repo") or os.environ.get("FOURAI_REPO") or ""
        if cand:
            p = Path(cand).expanduser().resolve()
            if (p / "HOT.md").exists():
                return p
        for p in (self.root, self.root.parent, self.root.parent.parent,
                  Path.home() / "pickle-memory" / "repo"):
            if (p / "HOT.md").exists():
                return p
        return self.root

    # ── 제출 보관 ────────────────────────────────────────────────────────
    def add_submissions(self, subs: list[dict]) -> dict:
        """중복 submission_id 는 버린다. 추가·중복·만료 정리 건수를 돌려준다."""
        added, dup = 0, 0
        with self.lock():
            rows = self.inbox()
            seen = {r.get("submission_id") for r in rows}
            cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
            kept = []
            for r in rows:
                dt = parse_iso(str(r.get("created_at") or ""))
                if dt and dt.astimezone(timezone.utc) < cutoff:
                    continue
                kept.append(r)
            for sub in subs:
                sid = sub.get("submission_id")
                if sid in seen:
                    dup += 1
                    continue
                kept.append(sub)
                seen.add(sid)
                added += 1
            if added or len(kept) != len(rows):
                _atomic_write(self.inbox_path, "".join(
                    json.dumps(r, ensure_ascii=False) + "\n" for r in kept))
        return {"added": added, "duplicate": dup}

    # ── 회차 ──────────────────────────────────────────────────────────────
    def latest_round_submissions(self, max_age_h: int = 24, limit: int = 40) -> list[dict]:
        rows = self.inbox()
        cutoff = datetime.now(timezone.utc) - timedelta(hours=max_age_h)
        fresh = []
        for r in rows:
            dt = parse_iso(str(r.get("created_at") or ""))
            if dt is None or dt.astimezone(timezone.utc) >= cutoff:
                fresh.append(r)
        return fresh[-limit:]

    def update_weights(self, consensus: dict, submissions: list[dict], reward: dict) -> dict:
        """에이전트 신뢰도 EMA — 합의에 살아남은 확정 주장은 올리고, 반박·충돌은 내린다."""
        weights = self.weights()
        table = weights.setdefault("agents", {})
        for agent in AGENTS:
            row = table.setdefault(agent, {"ema": 0.5, "submissions": 0, "confirmed": 0,
                                           "refuted": 0, "last_seen": None})
            subs = [s for s in submissions if s.get("agent") == agent]
            if not subs:
                continue
            confirmed = 0
            refuted = 0
            for c in consensus.get("clusters", []):
                for cl in c["claims"]:
                    if cl["agent"] != agent:
                        continue
                    if cl["stance"] == "refute" and c["conflict"]:
                        refuted += 1
                    elif c["status"] == "확정":
                        confirmed += 1
            total = confirmed + refuted
            sample = (confirmed + 0.25 * len(subs)) / (total + len(subs)) if (total + len(subs)) else 0.5
            row["ema"] = round(0.8 * float(row.get("ema", 0.5)) + 0.2 * sample, 4)
            row["submissions"] = int(row.get("submissions", 0)) + len(subs)
            row["confirmed"] = int(row.get("confirmed", 0)) + confirmed
            row["refuted"] = int(row.get("refuted", 0)) + refuted
            row["last_seen"] = now_iso()
        weights["updated_at"] = now_iso()
        weights["reward_ema"] = round(0.8 * float(weights.get("reward_ema", 0.0))
                                      + 0.2 * float(reward.get("rl_4ai_reward", 0.0)), 4)
        _atomic_write(self.weights_path, json.dumps(weights, ensure_ascii=False, indent=2) + "\n")
        return weights

    def promote_memory(self, consensus: dict, round_id: str) -> list[dict]:
        """2명 이상이 지지하고 점수 0.75 이상, 충돌 없음 → 장기 기억 후보로 승격."""
        existing = {m.get("key") for m in self.memory()}
        promoted = []
        for c in C.corroborated(consensus):
            if c["key"] in existing:
                continue
            row = {
                "key": c["key"],
                "text": c["text"],
                "agents": c["agents"],
                "consensus": c["consensus"],
                "confirmed": c["confirmed"],
                "promoted_at": now_iso(),
                "round": round_id,
                "hits": 1,
            }
            _append_jsonl(self.memory_path, row)
            promoted.append(row)
        return promoted

    def write_state(self, state: dict) -> None:
        text = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
        _atomic_write(self.state_path, text)
        # 기존 분신·대시보드가 찾는 이름으로도 같은 내용을 둔다.
        _atomic_write(self.alias_path, text)

    def append_round(self, record: dict) -> None:
        _append_jsonl(self.rounds_path, record, cap=ROUNDS_MAX)

    def write_bridge(self, markdown: str) -> None:
        _atomic_write(self.bridge_path, markdown.rstrip() + "\n")

    def stats(self) -> dict:
        st = self.state()
        return {
            "root": str(self.root),
            "rounds": len(self.rounds()),
            "inbox": len(self.inbox()),
            "memory": len(self.memory()),
            "last_round": st.get("round_id"),
            "last_reward": (st.get("reward") or {}).get("rl_4ai_reward"),
            "ok": bool(st.get("ok")),
        }
