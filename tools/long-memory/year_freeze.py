#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""연말 동결 스냅샷 — 그 해의 HOT·WARM·COLD 색인을 `COLD/.snapshots/YEAR-YYYY/` 로 동결한다.

목적(보존 최소 50년·최대 100년): 100년 뒤에도 그 폴더 하나만 열면 그 해 상태가 그대로 복원된다.
  - 평문(UTF-8 Markdown/TSV)만 복사한다. 도구가 사라져도 눈으로 읽힌다.
  - 동결 폴더마다 `README.txt`(읽는 법 한 장)를 함께 둔다.
  - md5를 `COLD/YEARS.tsv`에 남긴다 → 100년 뒤 무결성 확인이 도구 없이 가능하다.

사용:
  python3 external-memory/tools/year_freeze.py                 # 올해 동결
  python3 external-memory/tools/year_freeze.py --year 2026
  python3 external-memory/tools/year_freeze.py --dry-run       # 무엇을 복사할지만 출력
  python3 external-memory/tools/year_freeze.py --out /tmp/x --year 2026   # 시험용 경로

동결 폴더 구조(예):
  COLD/.snapshots/YEAR-2026/HOT.md
  COLD/.snapshots/YEAR-2026/WARM.md
  COLD/.snapshots/YEAR-2026/WARM-2026.tsv        (그 해 연 단위 색인 shard, 있으면)
  COLD/.snapshots/YEAR-2026/COLD-2026-11.md …    (그 해 월별 압축분)
  COLD/.snapshots/YEAR-2026/EPISODES.tsv         (일지 파일명 색인)
  COLD/.snapshots/YEAR-2026/README.txt           (읽는 법·해시)
되돌리기: 만든 폴더를 지우면 동결 이전과 같다. 원본 파일은 건드리지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

YEARS_TSV_HEADER = "year\tfrozen_at\tfiles\tbytes\tmd5_hot\tmd5_warm\tpath"


def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(year: int) -> list[tuple[Path, str]]:
    """(원본경로, 동결폴더 안 이름) 목록."""
    items: list[tuple[Path, str]] = []
    for name in ("HOT.md", "WARM.md"):
        p = C.EM / name
        if p.exists():
            items.append((p, name))
    # 연 단위 색인 shard: warm/<10년대>s/WARM-<연>.tsv (예전 월 단위 파일도 함께)
    for p in sorted(C.WARM_DIR.rglob(f"*WARM-{year}*.tsv")) if C.WARM_DIR.exists() else []:
        items.append((p, f"WARM-{year}.tsv" if p.name == f"WARM-{year}.tsv" else p.name))
    for p in sorted(C.COLD_DIR.glob(f"COLD-{year}-*.md")):
        items.append((p, p.name))
    ep = C.COLD_DIR / "EPISODES.tsv"
    if ep.exists():
        items.append((ep, "EPISODES.tsv"))
    return items


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=C.now_kst().year)
    ap.add_argument("--out", default="", help="동결 폴더 상위 경로(기본 COLD/.snapshots)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv[1:])

    year = args.year
    base = Path(args.out) if args.out else (C.COLD_DIR / ".snapshots")
    dest = base / f"YEAR-{year}"
    items = collect(year)

    if args.dry_run:
        print(f"[dry-run] YEAR-{year} → {dest}")
        for src, name in items:
            print(f"  {src.relative_to(C.ROOT)} → {name} ({src.stat().st_size:,}B)")
        print(f"총 {len(items)}개 · YEARS.tsv 기록 · 쓰지 않음")
        return 0
    if not items:
        print(f"동결할 파일 없음: YEAR-{year}", file=sys.stderr)
        return 2

    dest.mkdir(parents=True, exist_ok=True)
    rows, total = [], 0
    for src, name in items:
        target = dest / name
        shutil.copy2(src, target)
        size = target.stat().st_size
        total += size
        rows.append(f"{name}\t{size}\t{md5(target)}")
    entries, _ = C.parse_warm()
    hot_size = (dest / "HOT.md").stat().st_size if (dest / "HOT.md").exists() else 0
    readme = "\n".join([
        f"YEAR-{year} — 연말 동결 스냅샷 (평문 전용)",
        "=" * 48,
        "",
        f"동결 시각: {C.ts_iso()} KST",
        f"만든 도구: external-memory/tools/year_freeze.py",
        f"이 해 색인: WARM {len(entries)}줄(동결 시점) · HOT {hot_size:,}B",
        "",
        "무엇이 들었나 (파일 / 바이트 / md5)",
        "-" * 48,
        *rows,
        "",
        f"합계 {total:,}B · {len(items)}개",
        "",
        "읽는 법 (도구 없이 눈으로)",
        "-" * 48,
        "1. HOT.md   — 그 해 마지막 세션 첫 읽기 한 장. 맨 윗줄이 말투 정본 문장이다.",
        "2. WARM.md  — 색인. 한 줄 = `ID|시각|종류|한 줄 요지|원문 위치` 5필드. '|'로 나눠 읽는다.",
        "3. WARM-<연>.tsv — 그 해에 색인에서 밀려난 항목. 형식은 WARM.md와 같다.",
        "4. COLD-<연>-<월>.md — 그 달에 압축으로 내려온 항목. 같은 5필드 + 위치.",
        "5. EPISODES.tsv — 일지 파일명 색인. 원문 일지는 memory/episodes/ 에 있다(삭제하지 않는다).",
        "",
        "복원 방법",
        "-" * 48,
        "1. 색인만 되돌리려면 이 폴더의 HOT.md·WARM.md를 external-memory/ 로 복사한다.",
        "2. 원문은 COLD(memory/episodes/, memory/history/, notes/)에 그대로 남아 있다.",
        "   이 폴더는 색인의 사본이지 원문의 사본이 아니다. 원문은 지우지 않는다.",
        "3. 이 폴더는 동결본이다. 손으로 고치지 않는다. 고칠 것이 있으면 현재 색인에서 고친다.",
        "4. 무결성: `md5sum *` 결과를 위 표와 비교한다(도구는 계산기·OS 기본 명령이면 충분).",
    ]) + "\n"
    (dest / "README.txt").write_text(readme, encoding="utf-8")

    def rel(p: Path) -> str:
        try:
            return str(p.relative_to(C.ROOT))
        except ValueError:
            return str(p)

    years_tsv = base.parent / "YEARS.tsv"
    md5_hot = md5(dest / "HOT.md") if (dest / "HOT.md").exists() else "-"
    md5_warm = md5(dest / "WARM.md") if (dest / "WARM.md").exists() else "-"
    keep = []
    if years_tsv.exists():
        keep = [ln for ln in years_tsv.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.startswith(f"{year}\t")]
    row = "\t".join([str(year), C.ts_iso(), str(len(items)), str(total), md5_hot, md5_warm,
                     rel(dest)])
    years_tsv.write_text("\n".join([YEARS_TSV_HEADER, *keep, row]) + "\n", encoding="utf-8")
    print(f"연말 동결: {rel(dest)} · {len(items)}개 · {total:,}B · YEARS.tsv 갱신")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
