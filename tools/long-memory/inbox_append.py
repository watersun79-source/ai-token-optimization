#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""쓰기 경로 ①~④ 를 한 명령으로 밟는다.

사용:
  python3 external-memory/tools/inbox_append.py \
      --raw "사용자 원문 그대로" --interp "내 해석 한 줄" \
      --applied "external-memory/HOT.md,notes/self-upgrade-log.md" \
      --type rule --where "notes/inbox-2026-11-30.jsonl#L9"

① notes/inbox-YYYY-MM-DD.jsonl 에 (시각, 원문, 해석, 적용한 곳) 한 줄 append
② rule/decision/state 면 WARM 색인에 ID 부여해 한 줄 append
③ HOT 이 바뀌는 종류면 HOT.md 재생성(hot_build)
④ git 커밋은 호출자가 한다(저장소 사본이 있는 경우). 이 스크립트는 파일만 다룬다.

개인정보가 들어오면 WARM·HOT 에는 원문을 넣지 않고 "개인정보 포함 — 원문은 inbox" 로만 적는다.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import hot_build
import manifest_verify


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, help="사용자 원문")
    ap.add_argument("--interp", default="", help="해석 한 줄")
    ap.add_argument("--applied", default="", help="적용한 곳(쉼표 구분)")
    ap.add_argument("--type", default="rule", choices=C.TYPES)
    ap.add_argument("--where", default="", help="색인 항목의 위치(기본: 오늘 inbox 줄)")
    ap.add_argument("--ts", default="", help="기록 시각(KST ISO). 과거 지시를 메울 때만 쓴다")
    ap.add_argument("--no-warm", action="store_true", help="inbox 기록만 하고 색인에는 넣지 않는다")
    ap.add_argument("--id", default="", help="이미 색인에 있는 ID에 inbox 줄을 붙일 때(과거 지시 메우기)")
    args = ap.parse_args(argv[1:])
    stamp = args.ts or C.ts_iso()

    path = C.inbox_path(stamp[:10])
    personal = C.find_personal(args.raw + " " + args.interp)
    entries, others = C.parse_warm()

    # 같은 원문이 이미 색인에 있으면 ID 재사용(중복 append 방지)
    fp = C.fingerprint(args.raw)
    dup = None
    for e in entries:
        if e.get("text", "").endswith(f"#{fp}") or fp in e.get("raw", ""):
            dup = e
            break

    new_id = None
    if args.id:
        if args.id not in {e["id"] for e in entries}:
            C.die(f"색인에 없는 ID: {args.id}")
        new_id = None
        handout = args.id
    elif not args.no_warm and dup is None:
        new_id = C.next_id(entries) if entries else C.next_id([])
        summary = args.interp or " ".join(args.raw.split())
        if personal:
            summary = f"개인정보 포함 원문 — 색인에는 요지만 #{fp}"
        else:
            summary = f"{summary} #{fp}"
        where = args.where or f"{path.relative_to(C.ROOT).as_posix()}#L{{LINE}}"
        entries.append({"id": new_id, "ts": stamp, "type": args.type,
                        "text": " ".join(summary.split()), "where": where})
        entries.sort(key=C.sort_key)
        C.write_warm(entries, others)

    lines = C.append_jsonl(path, {
        "ts": stamp,
        "raw": args.raw if not personal else "[개인정보 포함 — 원문 보관 안 함]",
        "interp": args.interp,
        "applied": [a.strip() for a in args.applied.split(",") if a.strip()],
        "type": args.type,
        "id": new_id or args.id or (dup["id"] if dup else None),
        "fp": fp,
        "personal": bool(personal),
        "source": "inbox_append",
    })
    # where 의 {LINE} 자리표시자를 실제 줄 번호로 바꾼다
    if new_id:
        entries, others = C.parse_warm()
        for e in entries:
            if e["id"] == new_id and "{LINE}" in e["where"]:
                e["where"] = e["where"].replace("{LINE}", str(lines))
        C.write_warm(entries, others)

    print(f"inbox {path.relative_to(C.ROOT)} → {lines}줄" + (f" · {new_id}" if new_id else (f" · {args.id}" if args.id else " (색인 미기록)")))
    if dup:
        print(f"이미 색인에 있음: {dup['id']} (중복 append 안 함)")
    if personal:
        print(f"개인정보 패턴 감지({', '.join(personal)}) — WARM/HOT 에 원문 미기재")
    if new_id and args.type in ("rule", "decision", "state"):
        rc = hot_build.main(["hot_build.py"])
        if rc != 0:
            return rc
    if new_id:
        rc = manifest_verify.main(["manifest_verify.py", "--update"])
        if rc != 0:
            return rc
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
