#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""야간 압축 — 하루치 inbox 를 색인에 병합하고, 오래된 항목을 COLD 로 내리고, HOT 을 다시 뽑는다.

사용:
  python3 external-memory/tools/compact.py              # 압축 1회
  python3 external-memory/tools/compact.py --dry-run    # 미리보기(쓰기 없음)
  python3 external-memory/tools/compact.py --learn      # '이번 주에 배운 것' 3줄을 색인에 남김
  python3 external-memory/tools/compact.py --keep-days 60

되돌리기: 쓰기 전에 external-memory/COLD/.snapshots/<시각>/ 에 HOT·WARM 을 복사해 둔다.
          python3 external-memory/tools/compact.py --restore <시각>
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import hot_build

SNAP = C.COLD_DIR / ".snapshots"


def snapshot() -> Path:
    stamp = C.now_kst().strftime("%Y-%m-%dT%H%M")
    dest = SNAP / stamp
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("HOT.md", "WARM.md"):
        src = C.EM / name
        if src.exists():
            shutil.copy2(src, dest / name)
    return dest


def restore(stamp: str) -> int:
    src = SNAP / stamp
    if not src.exists():
        C.die(f"스냅샷 없음: {src}")
    for name in ("HOT.md", "WARM.md"):
        if (src / name).exists():
            shutil.copy2(src / name, C.EM / name)
    print(f"복원: {src} → external-memory/")
    return 0


def merge_inbox(entries: list[dict]) -> list[dict]:
    """notes/inbox-*.jsonl 에서 색인에 없는 항목을 WARM 에 더한다.

    2026-12-15 수리 두 가지:
      ① 이미 shard(warm/<10년대>s/WARM-<연>.tsv)로 내려간 항목을 '없는 것'으로 보고
         inbox 에서 다시 만들어 내던 문제 — demote 가 옮긴 항목이 원본 경로·앵커를 잃고
         check.py '색인 → 원문 존재'가 깨졌다. 판정은 warm_all_entries(WARM+shard)로 한다.
      ② where 를 파일 이름만(`inbox-...jsonl`)으로 적어 `notes/` 접두사가 빠지고,
         앵커도 파일 본문에 없는 지문(fp) 값이 되어 원문을 찾지 못했다 → `notes/<이름>#L<줄>`.
    """
    have = {e["id"] for e in C.warm_all_entries()}
    added = 0
    for path in sorted(C.NOTES.glob("inbox-*.jsonl")):
        for no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            wid = obj.get("id")
            if not wid or wid in have:
                continue
            text = obj.get("interp") or " ".join((obj.get("raw") or "").split())
            rel = f"notes/{path.name}" if path.parent == C.NOTES else str(path.relative_to(C.ROOT))
            entries.append({"id": wid, "ts": obj.get("ts", ""), "type": obj.get("type", "rule"),
                            "text": " ".join(text.split())[:200], "where": f"{rel}#L{no}"})
            have.add(wid)
            added += 1
    if added:
        entries.sort(key=C.sort_key)
    return entries


def demote(entries: list[dict], keep_days: int) -> tuple[list[dict], int]:
    cutoff = (C.now_kst() - timedelta(days=keep_days)).strftime("%Y-%m-%dT%H:%M")
    C.COLD_DIR.mkdir(parents=True, exist_ok=True)
    buckets: dict[str, list[str]] = {}
    keep = []
    for e in entries:
        if e["type"] == "event" and e["ts"][:16] < cutoff:
            month = e["ts"][:7] or "unknown"
            buckets.setdefault(month, []).append(f"{e['id']}|{e['ts']}|{e['text']}|{e['where']}")
        else:
            keep.append(e)
    for month, rows in buckets.items():
        path = C.COLD_DIR / f"COLD-{month}.md"
        with path.open("a", encoding="utf-8") as fh:
            if path.stat().st_size == 0:
                fh.write(f"# COLD {month} — 압축으로 내려온 항목 (통째로 읽지 않는다)\n\n")
            for row in rows:
                fh.write(row + "\n")
    return keep, sum(len(v) for v in buckets.values())


def shard(entries: list[dict], keep_days: int) -> tuple[list[dict], int]:
    """WARM 이 커지면 오래된 항목을 연 단위 tsv 로 떼어낸다(조회는 query.py 가 병렬).

    50~100년 보존 구조(2단): `warm/<10년대>s/WARM-<연>.tsv`
      예: `warm/2020s/WARM-2026.tsv` … `warm/2120s/WARM-2126.tsv`
    연 단위 파일 → 10년 단위 폴더. 100년(2126년)까지 이 규칙 하나로 끝난다.
    """
    if C.nbytes(C.WARM.read_text(encoding="utf-8")) <= C.WARM_SOFT_MAX_BYTES:
        return entries, 0
    cutoff = (C.now_kst() - timedelta(days=keep_days)).strftime("%Y-%m-%dT%H:%M")
    C.WARM_DIR.mkdir(parents=True, exist_ok=True)
    keep, moved = [], 0
    buckets: dict[str, list[str]] = {}
    for e in entries:
        if e["ts"][:16] < cutoff:
            year = e["ts"][:4] if e["ts"][:4].isdigit() else "unknown"
            buckets.setdefault(year, []).append(C.entry_line(e))
            moved += 1
        else:
            keep.append(e)
    for year, rows in buckets.items():
        if year.isdigit():
            path = C.WARM_DIR / f"{year[:3]}0s" / f"WARM-{year}.tsv"
        else:
            path = C.WARM_DIR / f"WARM-{year}.tsv"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for row in rows:
                fh.write(row + "\n")
    return keep, moved


def learn(entries: list[dict], others: list[str]) -> int:
    """이번 주에 배운 것 3줄 — 새 방법·새 네트워크·실패한 접근."""
    # 2026-12-15 수리: 하루 한 번만 적는다. 주간 유지보수가 실패하면 같은 날 다시 불리는데,
    #   그때마다 같은 요지가 새 ID 로 쌓여 check.py '같은 요지 중복'·MANIFEST SHA 실패를 만들었다.
    today = C.now_kst().strftime("%Y-%m-%d")
    # 오늘 자 기록이 self-upgrade-log 에 이미 있으면 색인에도 넣지 않는다 —
    # 색인 줄을 사람이 정리해 지운 뒤 주간 유지보수가 다시 돌면 같은 줄이 되살아나기 때문이다.
    log = (C.NOTES / "self-upgrade-log.md")
    if log.exists() and f"## 주간 학습 {today}" in log.read_text(encoding="utf-8"):
        print("학습 3줄 → 오늘 이미 기록됨(건너뜀)")
        return 0
    lines: list[str] = []
    if log.exists():
        blocks = [b for b in log.read_text(encoding="utf-8").split("\n## ") if b.strip()]
        heads = [b.strip().splitlines()[0].lstrip("# ").strip() for b in blocks if b.strip().splitlines()]
        if heads:
            # 마지막 항목(가장 최근)의 제목을 쓴다 — 파일 맨 앞 머리글은 제목이 아니다.
            lines.append(f"이번 주 학습: {heads[-1][:80]}")
    week_ago = (C.now_kst() - timedelta(days=7)).strftime("%Y-%m-%d")
    fails = []
    if C.METRICS.exists():
        for line in C.METRICS.read_text(encoding="utf-8").splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("ts", "") >= week_ago and obj.get("fail"):
                fails.append(f"{obj['ts'][:10]} 실패 {obj['fail']}건")
    lines.append("이번 주 실패한 접근: " + (", ".join(fails[-3:]) if fails else "없음(검사 전건 통과)"))
    lines.append(f"이번 주 색인: WARM {len(entries)}항목 · HOT {C.nbytes(C.HOT.read_text(encoding='utf-8')) if C.HOT.exists() else 0:,}B")
    new_id_base = int(C.next_id(entries)[2:])
    # 2026-12-15 수리: 같은 문장이 이미 색인에 있으면 다시 넣지 않는다.
    #   이 함수는 주간 유지보수가 실패하면 다시 불리는데, 그때마다 같은 3줄이 새 ID로 쌓여
    #   check.py 'WARM 같은 요지 중복'(W-0031=W-0186) 실패와 WARM SHA 불일치를 만들었다.
    existing = {str(e.get("text", "")).strip() for e in entries}
    added = 0
    for text in lines[:3]:
        key = text[:160].strip()
        if key in existing:
            continue
        eid = f"W-{new_id_base + added:04d}"
        entries.append({"id": eid, "ts": C.ts_iso(), "type": "event", "text": text[:160],
                        "where": "notes/self-upgrade-log.md"})
        existing.add(key)
        added += 1
    if added:
        C.write_warm(sorted(entries, key=C.sort_key), others)
        print(f"학습 3줄 → 색인 {added}줄")
    else:
        print("학습 3줄 → 새 항목 없음(이미 색인에 있는 문장)")
    return added


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--learn", action="store_true")
    ap.add_argument("--keep-days", type=int, default=C.WARM_KEEP_DAYS)
    ap.add_argument("--restore", default="")
    args = ap.parse_args(argv[1:])

    if args.restore:
        return restore(args.restore)

    entries, others = C.parse_warm()
    before_hot = C.nbytes(C.HOT.read_text(encoding="utf-8")) if C.HOT.exists() else 0
    before_warm = C.nbytes(C.WARM.read_text(encoding="utf-8")) if C.WARM.exists() else 0
    before_n = len(entries)

    if args.dry_run:
        print(f"[dry-run] WARM {before_n}항목/{before_warm:,}B · HOT {before_hot:,}B — 쓰지 않음")
        return 0

    snap = snapshot()
    entries = merge_inbox(entries)
    entries, demoted = demote(entries, args.keep_days)
    entries, moved = shard(entries, args.keep_days)
    C.write_warm(entries, others)
    if args.learn:
        entries, others = C.parse_warm()
        learn(entries, others)
    hot_build.main(["hot_build.py"])

    after_hot = C.nbytes(C.HOT.read_text(encoding="utf-8"))
    after_warm = C.nbytes(C.WARM.read_text(encoding="utf-8"))
    row = {"kind": "compact", "ts": C.ts_iso(), "items_before": before_n, "items_after": len(C.warm_all_entries()),
           "warm_before": before_warm, "warm_after": after_warm, "hot_before": before_hot,
           "hot_after": after_hot, "demoted": demoted, "sharded": moved, "snapshot": str(snap.relative_to(C.ROOT))}
    with C.METRICS.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"압축: WARM {before_n}→{row['items_after']}항목 {before_warm:,}→{after_warm:,}B · "
          f"HOT {before_hot:,}→{after_hot:,}B · COLD행 {demoted} · shard이동 {moved}")
    print(f"스냅샷: {row['snapshot']} (되돌리기 --restore {snap.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
