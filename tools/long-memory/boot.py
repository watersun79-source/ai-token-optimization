#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""경량 회차 부팅 — 한 번의 호출로 HOT·STATE·pending·notes 마지막 블록을 받는다.

왜 있나 (2026-12-05 사용자 지시: "토큰은 최대한 아끼면서 효율은 최대한 진화하는 ai")
  🛡 365일 점검의 경량 회차는 원래 `HOT.md` → `STATE.md` → `state/pending.json` →
  `notes.md` 첫 블록 → `QUOTA_STATE.json` 을 파일마다 따로 열었다. 호출 5회에, `notes.md`는
  "먼저 읽는다"는 §0-B 지시 때문에 51KB 전문을 매번 컨텍스트에 넣는 구조였다.
  이 도구는 그 다섯을 **한 호출**로 모으고, notes 는 마지막 회차 블록만(기본 40줄) 낸다.
  실측(2026-12-05 12:5x KST): notes.md 51,483B → 마지막 40줄 4,3xxB.

SAVER 모드 (2026-12-05 RL 3회차 추가)
  `QUOTA_STATE.json` 의 `tier` 가 SAVER/CRITICAL 이면 호출 한 번에 12.3KB 를 다 넣지 않고
  **STATE 는 색인 헤더 + 최근 [확정] 4줄 + [미검증] 전체 + [다음 할 일] 3줄**, notes 는
  마지막 12줄만 낸다(약 6.4KB, 48% 절감). `--full` 로 예전 동작, `--saver` 로 등급과 무관하게 강제.

사용:
  python3 external-memory/tools/boot.py                 # 오늘 등급 자동(SAVER면 경감)
  python3 external-memory/tools/boot.py --full          # 예전처럼 STATE·notes 전문 블록
  python3 external-memory/tools/boot.py --saver         # 등급 무관 경감 모드
  python3 external-memory/tools/boot.py --json          # 기계용(회차가 파싱할 때)
  python3 external-memory/tools/boot.py --tail 80       # notes 마지막 80줄
  python3 external-memory/tools/boot.py --no-notes      # notes 생략(이슈 #33 단독 회차)

경계: 읽기 전용. 어떤 파일도 고치지 않는다. 개인정보·비밀값은 여기서 새로 만들지 않는다.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EM = ROOT / "external-memory"
ACTION = ROOT / "scheduled-actions" / "🛡-공용-기억-365일-자동-점검"
NOTES = ACTION / "notes.md"
PENDING = ACTION / "state" / "pending.json"
QUOTA = EM / "QUOTA_STATE.json"

SAVER_TIERS = {"SAVER", "CRITICAL"}
SAVER_TAIL = 12
# 섹션 제목 -> (남길 개수, 뒤에서부터?) / None = 전문 유지. 목록 줄(- )만 남긴다.
SAVER_SECTIONS = {"[확정]": (4, True), "[미검증]": None, "[다음 할 일]": (3, False)}


def read_text(path: Path, limit: int | None = None) -> tuple[str, int]:
    try:
        raw = path.read_bytes()
    except OSError:
        return "", 0
    text = raw.decode("utf-8", "replace")
    if limit is not None:
        lines = text.splitlines()[-limit:]
        text = "\n".join(lines) + ("\n" if lines else "")
    return text, len(raw)


def quota_today() -> dict:
    try:
        blob = json.loads(QUOTA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    pct = blob.get("used_pct", blob.get("pct"))
    return {"date": blob.get("date") or blob.get("today") or "",
            "tier": blob.get("tier", "NORMAL"), "pct": pct,
            "remaining_pct": blob.get("remaining_pct"),
            "note": blob.get("tier_label") or blob.get("note", "")}


def digest_state(text: str) -> str:
    """STATE 색인 헤더 + 섹션별 최근 줄만. 줄 수 계약은 SAVER_SECTIONS."""
    lines = text.splitlines()
    out: list[str] = []
    section: str | None = None
    buf: list[str] = []

    def flush() -> None:
        if section is None:
            out.extend(buf)
            return
        keep = SAVER_SECTIONS.get(section)
        out.append(section)
        body = [ln for ln in buf if ln.lstrip().startswith("- ")]
        if keep is None:
            if body:
                out.extend(body)
            return
        n, from_end = keep
        if from_end:
            picked = body[-n:]
            if len(body) > n:
                out.append(f"... (앞 {len(body) - n}줄 생략 · 전문은 STATE.md)")
        else:
            picked = body[:n]
            if len(body) > n:
                picked = picked + [f"... (뒤 {len(body) - n}줄 생략 · 전문은 STATE.md)"]
        out.extend(picked)

    for ln in lines:
        if re.match(r"^\[[^\]]+\]$", ln.strip()):
            flush()
            section, buf = ln.strip(), []
            continue
        buf.append(ln)
    flush()
    return "\n".join(out) + "\n"


def collect(tail: int, with_notes: bool, saver: bool) -> dict:
    out: dict = {"files": {}, "mode": "saver" if saver else "full"}
    for name in ("HOT.md", "STATE.md"):
        text, size = read_text(EM / name)
        shown = digest_state(text) if (saver and name == "STATE.md") else text
        out[name] = shown
        out["files"][name] = {"raw_bytes": size, "shown_bytes": len(shown.encode())}
    pending_text, psize = read_text(PENDING)
    out["pending"] = pending_text.strip() or "(없음)"
    out["files"]["pending.json"] = {"raw_bytes": psize, "shown_bytes": len(pending_text.encode())}
    if with_notes:
        text, nsize = read_text(NOTES, limit=tail)
        out["notes_tail"] = text
        out["files"]["notes.md"] = {"raw_bytes": nsize, "shown_bytes": len(text.encode()),
                                    "shown_lines": tail}
    out["quota"] = quota_today()
    shown = sum(v["shown_bytes"] for v in out["files"].values())
    out["total_shown_bytes"] = shown
    out["est_tokens"] = round(shown / 2.4)     # 한국어 혼합 대략치(정확한 토크나이저 아님)
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tail", type=int, default=None)
    ap.add_argument("--no-notes", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--saver", action="store_true", help="등급과 무관하게 경감 모드")
    ap.add_argument("--full", action="store_true", help="경감 없이 예전 동작")
    args = ap.parse_args(argv[1:])

    q = quota_today()
    saver = bool(args.saver or (q.get("tier") in SAVER_TIERS and not args.full))
    tail = args.tail if args.tail is not None else (SAVER_TAIL if saver else 40)

    data = collect(tail, not args.no_notes, saver)
    data["quota"] = q
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    print(f"[boot] HOT {data['files']['HOT.md']['raw_bytes']:,}B · "
          f"STATE {data['files']['STATE.md']['raw_bytes']:,}B · "
          f"pending {data['files']['pending.json']['raw_bytes']:,}B · "
          f"notes(mid) {data['files'].get('notes.md', {}).get('raw_bytes', 0):,}B")
    pct = "" if q.get("pct") is None else f" {q['pct']}%"
    print(f"[boot] 오늘 사용량 등급: {q.get('tier', 'NORMAL')}{pct}"
          + (f" · 잔여 {q['remaining_pct']}%" if q.get("remaining_pct") is not None else "")
          + (" · 경감 모드(STATE 색인·notes 12줄)" if saver else ""))
    print(f"[boot] 이번에 보이는 분량 {data['total_shown_bytes']:,}B (대략 {data['est_tokens']:,}토큰)\n")
    print("=== HOT.md ===")
    print(data["HOT.md"])
    print("=== STATE.md" + (" (경감: 최근 확정·미검증·다음 할 일)" if saver else "") + " ===")
    print(data["STATE.md"])
    print("=== pending.json ===")
    print(data["pending"])
    if not args.no_notes:
        print(f"=== notes.md 마지막 {tail}줄 ===")
        print(data["notes_tail"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
