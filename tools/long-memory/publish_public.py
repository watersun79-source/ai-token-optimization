#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""공개 저장소로 복원용 사본을 내보내는 도구 — 손으로 cp·commit 하던 것을 한 번에.

왜 있나:
  2026-12-02 드릴에서 원격 저장소가 12시간 뒤진 것을 확인했다(HOT 07:03 판 vs 작업공간 19:48 판).
  원인은 "권위본이 바뀐 회차에만 손으로 push" 였다. 그래서 지금 상태를 그대로 올리는
  실행기를 두고, 공개로 나가면 안 되는 파일은 화이트리스트로 아예 막는다.

공개로 나가는 것(이 목록 밖은 절대 복사하지 않는다):
  HOT.md · WARM.md · STATE.md · SHARED_MEMORY.md · RESTORE.md · PICKLE_MEMORY.md
  · PROTOCOL.md · LIFELINE.md · RECOVERY.md · MANIFEST.json · tools/*.py · tools/*.json
공개로 나가지 않는 것: ALL_MEMORY.md(개인정보) · COLD/(에피소드 색인, 지역명) · memory/ · notes/

사용:
  python3 external-memory/tools/publish_public.py --dry-run          # 뭐가 바뀌는지만
  python3 external-memory/tools/publish_public.py --repo <clone경로>
  python3 external-memory/tools/publish_public.py --repo <clone경로> --push
종료 코드: 0 성공(또는 올릴 것 없음) / 1 개인정보 검사 실패·오류
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C
import manifest_verify as MV

PUBLIC = ["HOT.md", "WARM.md", "STATE.md", "SHARED_MEMORY.md", "RESTORE.md",
          "PICKLE_MEMORY.md", "PROTOCOL.md", "LIFELINE.md", "RECOVERY.md",
          "MANIFEST.json"]
ALLOW_EMAILS = {"watersun79@gmail.com", "watersun@outlook.kr"}
# 실명·지역은 이 파일 자체가 공개되므로 유니코드 이스케이프로 둔다(2026-12-06 사용자 선택).
HIDDEN_TERMS = ("\ud3b8\ub4dd\uc8fc", "\ub4dd\uc8fc", "\ub098\uc8fc", "\uacf5\uc0b0\uba74")
PRIVACY = (
    (r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}", "전화번호"),
    (r"\b\d{6}[-\s]?\d{7}\b", "주민번호"),
    (r"\b(?:\d{4}[-\s]?){3}\d{4}\b", "카드/계좌번호"),
)


def public_ipv4(text: str) -> list[str]:
    """공인으로 보이는 IPv4(첫 옥텟 ≥100) — 런타임 버전(17.0.21.1)은 통과."""
    out = []
    for m in re.finditer(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])", text):
        octets = [int(x) for x in m.groups()]
        if octets[0] >= 100 and octets[0] != 127 and all(o <= 255 for o in octets):
            out.append(m.group(0))
    return out


def privacy_scan(paths: list[Path]) -> list[str]:
    hits: list[str] = []
    for p in paths:
        text = p.read_text(encoding="utf-8", errors="replace")
        for pat, label in PRIVACY:
            if re.search(pat, text):
                hits.append(f"{p.name}:{label}")
        for term in HIDDEN_TERMS:
            if term in text:
                hits.append(f"{p.name}:이름·지역 표기")
                break
        if public_ipv4(text):
            hits.append(f"{p.name}:공인 IP")
        for e in set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)):
            if e not in ALLOW_EMAILS:
                hits.append(f"{p.name}:허용 밖 이메일 {e}")
    return hits


def run(cmd: list[str], cwd: Path) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", help="공개 저장소 clone 경로")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--message", default="")
    args = ap.parse_args(argv[1:])

    repo = Path(args.repo).expanduser().resolve() if args.repo else None
    if repo and not (repo / ".git").exists():
        print(f"[publish] 저장소 clone 이 아니다: {repo}")
        return 1

    # 1 매니페스트 먼저 갱신(작업공간 기준)
    MV.MANIFEST.write_text(json.dumps(MV.build_manifest(), ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")

    files = [C.EM / n for n in PUBLIC if (C.EM / n).exists()]
    tool_files = sorted(p for p in (C.EM / "tools").glob("*.py")) + \
                 sorted(p for p in (C.EM / "tools").glob("*.json"))
    tool_files = [p for p in tool_files if "__pycache__" not in str(p)]

    # 2 개인정보 검사 — 하나라도 걸리면 아무것도 복사하지 않는다
    hits = privacy_scan(files + tool_files)
    if hits:
        print("[publish] 개인정보 패턴 발견 — 중단(아무것도 복사하지 않음)")
        for h in hits:
            print(f"  - {h}")
        return 1

    # 3 계획
    plan = [(p, Path(p.name)) for p in files] + \
           [(p, Path("tools/long-memory") / p.name) for p in tool_files]
    changed = []
    for src, rel in plan:
        dst = (repo / rel) if repo else None
        if dst is None or not dst.exists() or dst.read_bytes() != src.read_bytes():
            changed.append(rel)

    print(f"[publish] 대상 {len(plan)}개 · 바뀐 것 {len(changed)}개")
    for rel in changed:
        print(f"  ~ {rel}")
    if args.dry_run or repo is None:
        print("[publish] dry-run (복사·커밋 안 함)")
        return 0
    if not changed:
        print("[publish] 올릴 것 없음")
        return 0

    for src, rel in plan:
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

    code, out = run(["git", "add", "-A"], repo)
    msg = args.message or f"chore: 복원용 사본 동기화 ({len(changed)}개 갱신)"
    code, out = run(["git", "-c", "user.name=watersun79-source",
                     "-c", "user.email=watersun79@gmail.com", "commit", "-m", msg], repo)
    print(f"[publish] commit: {out.splitlines()[-1] if out else ''}")
    if code != 0:
        return 1 if "nothing to commit" not in out else 0
    if not args.push:
        print("[publish] 커밋만 함 (--push 없음)")
        return 0
    # 2026-12-12: 공개 저장소에 다른 커밋(Claude PR 등)이 먼저 올라가 있으면 push 가 non-fast-forward 로
    # 죽던 문제 — push 전에 fetch 후 behind 면 rebase 한다(충돌 시 rebase --abort 로 원상 유지).
    run(["git", "fetch", "origin", "main"], repo)
    code, out = run(["git", "rev-list", "--count", "HEAD..origin/main"], repo)
    try:
        behind = int((out or "0").strip().splitlines()[-1])
    except Exception:
        behind = 0
    if behind > 0:
        code, out = run(["git", "pull", "--rebase", "origin", "main"], repo)
        if code != 0:
            run(["git", "rebase", "--abort"], repo)
            print("[publish] rebase 실패 — push 중단: " + (out.splitlines()[-1] if out else ""))
            return 1
        print(f"[publish] rebase origin/main ({behind} behind)")
    code, out = run(["git", "push", "origin", "HEAD"], repo)
    print(("[publish] push OK: " if code == 0 else "[publish] push 실패: ") + out.splitlines()[-1])
    return 0 if code == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
