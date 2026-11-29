# -*- coding: utf-8 -*-
"""장기 기억 3층(HOT/WARM/COLD) 공통 모듈 — 물과태양 v1.4.0

층 구조
- HOT   external-memory/HOT.md      세션 첫 읽기. 2,048B 상한. WARM 에서 생성.
- WARM  external-memory/WARM.md     색인. 한 줄 = 한 항목(ID|시각|종류|한 줄|위치).
        커지면 external-memory/warm/<10년대>s/WARM-<연>.tsv 로 연 단위 쪼갬(compact.py) → query.py 가 병렬 조회.
        50년 보존: 연 단위 파일 → 10년대 묶음(warm/2020s/ … warm/2070s/) 두 단계.
- COLD  memory/history/*.jsonl, memory/episodes/*.md, notes/*.md, external-memory/COLD/*.md
        통째로 읽지 않는다. 색인이 가리키는 항목만 꺼낸다.

WARM 한 줄: ID|시각|종류|한 줄|위치
  종류 rule(지시·규칙) decision(결정) event(사건) state(상태)
  위치 file#anchor 예) SHARED_MEMORY.md#§0  notes/inbox-2026-11-30.jsonl#L3  STATE.md#[확정]
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EM = ROOT / "external-memory"
HOT = EM / "HOT.md"
WARM = EM / "WARM.md"
WARM_DIR = EM / "warm"
PROTOCOL = EM / "PROTOCOL.md"
COLD_DIR = EM / "COLD"
NOTES = ROOT / "notes"
METRICS = EM / "metrics.jsonl"

HOT_MAX_BYTES = 2048
HOT_READ_MAX_SECS = 1.0            # 읽기 속도 상한(요구 3)
INDEX_QUERY_MAX_SECS = 2.0
WARM_SOFT_MAX_BYTES = 40960
WARM_KEEP_DAYS = 30
KST = _dt.timezone(_dt.timedelta(hours=9))
TYPES = ("rule", "decision", "event", "state")


def now_kst() -> _dt.datetime:
    return _dt.datetime.now(KST)


def ts_iso(dt: _dt.datetime | None = None) -> str:
    return (dt or now_kst()).isoformat(timespec="seconds")


def nbytes(text: str) -> int:
    return len(text.encode("utf-8"))


def tone_line() -> str:
    """말투의 단일 정본 = 기준본 SHARED_MEMORY.md 첫 USER TONE 줄."""
    for line in (EM / "SHARED_MEMORY.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("USER TONE:"):
            return line.rstrip()
    die("SHARED_MEMORY.md 에 USER TONE 줄이 없다 — 말투 정본 없음")


# ---------------------------------------------------------------- WARM 입출력
def parse_warm(path: Path | None = None) -> tuple[list[dict], list[str]]:
    path = path or WARM
    entries: list[dict] = []
    others: list[str] = []
    if not path.exists():
        return entries, others
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("W-") and line.count("|") >= 4:
            parts = line.split("|")
            entries.append({"id": parts[0].strip(), "ts": parts[1].strip(),
                            "type": parts[2].strip(), "text": parts[3].strip(),
                            "where": parts[4].strip(), "raw": line})
        else:
            others.append(line)
    return entries, others


def entry_line(e: dict) -> str:
    return f"{e['id']}|{e['ts']}|{e['type']}|{e['text']}|{e['where']}"


def write_warm(entries: list[dict], others: list[str]) -> int:
    lines = [ln for ln in others]
    while lines and lines[-1].strip() == "":
        lines.pop()
    lines.append("")
    lines.extend(entry_line(e) for e in entries)
    WARM.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return nbytes(WARM.read_text(encoding="utf-8"))


def next_id(entries: list[dict]) -> str:
    top = 0
    for e in entries:
        body = e["id"][2:]
        if body.isdigit():
            top = max(top, int(body))
    return f"W-{top + 1:04d}"


def sort_key(e: dict) -> tuple[str, int]:
    body = e["id"][2:]
    return (e["ts"], int(body) if body.isdigit() else 0)


def warm_all_entries() -> list[dict]:
    """WARM.md + 쪼갠 shard 까지 전부(중복 ID 는 WARM.md 우선)."""
    entries, _ = parse_warm()
    seen = {e["id"] for e in entries}
    if WARM_DIR.exists():
        for shard in sorted(WARM_DIR.rglob("*.tsv")):
            for line in shard.read_text(encoding="utf-8").splitlines():
                if line.startswith("W-") and line.count("|") >= 4:
                    parts = line.split("|")
                    if parts[0].strip() not in seen:
                        seen.add(parts[0].strip())
                        entries.append({"id": parts[0].strip(), "ts": parts[1].strip(),
                                        "type": parts[2].strip(), "text": parts[3].strip(),
                                        "where": parts[4].strip(), "raw": line})
    return sorted(entries, key=sort_key)


# ---------------------------------------------------------------- inbox
def inbox_path(day: str | None = None) -> Path:
    day = day or now_kst().strftime("%Y-%m-%d")
    return NOTES / f"inbox-{day}.jsonl"


def append_jsonl(path: Path, obj: dict) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(obj, ensure_ascii=False) + "\n")
    return sum(1 for _ in path.open(encoding="utf-8"))


def fingerprint(raw: str) -> str:
    return hashlib.sha1(" ".join(raw.split()).encode("utf-8")).hexdigest()[:12]


def find_personal(text: str) -> list[str]:
    """WARM·HOT 는 공개 저장소로 간다 — 개인정보 패턴이면 막는다(위치만 적는다)."""
    hits = []
    if re.search(r"01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}", text):
        hits.append("전화번호")
    if re.search(r"\b\d{3}-\d{3}-\d{6}\b|\b\d{2,3}-\d{2}-\d{5,6}\b", text):
        hits.append("계좌/주민번호")
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text):
        hits.append("이메일")
    return hits


def anchor_present(text: str, anchor: str) -> tuple[bool, str]:
    """anchor(§3.6 / L12 / [확정] / 그 밖의 문자열)가 문서에 실제로 있는지."""
    if not anchor or anchor == "-":
        return True, "파일만"
    if anchor.startswith("§"):
        num = anchor[1:]
        pat = re.compile(rf"^#{{2,4}}\s*{re.escape(num)}[.\s]", re.M)
        hit = pat.search(text)
        return bool(hit), (f"§{num} 제목 " + ("있음" if hit else "없음"))
    if anchor.startswith("L") and anchor[1:].isdigit():
        need, have = int(anchor[1:]), len(text.splitlines())
        return have >= need, f"{have}줄 / 지목 {need}줄"
    key = anchor.strip("[]")
    return key in text, f"'{key}' " + ("있음" if key in text else "없음")


def die(msg: str, code: int = 2):
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def ok(msg: str):
    print(msg)
