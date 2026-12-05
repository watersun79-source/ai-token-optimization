#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""복원 직후 자체 검증기 — 다른 파일 없이 이것 하나만 있으면 돈다.

왜 따로 있나:
  check.py·gate.py 는 작업공간 전체(memory/, notes/, scheduled-actions/)를 전제로 한다.
  작업공간이 통째로 사라진 뒤에는 그 전제가 없어서 둘 다 첫 줄에서 죽는다
  (2026-12-02 드릴 실측: check.py → FileNotFoundError external-memory/SHARED_MEMORY.md).
  이 파일은 표준 라이브러리만 쓰고, 저장소에서 받은 파일 묶음만 있으면
  "말투·규칙·상태가 실제로 복원됐는가"를 판정한다.

사용:
  python3 verify_restore.py                 # 현재 폴더에서 자동 탐색
  python3 verify_restore.py --root <경로>    # 복원한 폴더 지정
  python3 verify_restore.py --json
  python3 verify_restore.py --summary        # 사람이 읽는 복원 카드만

종료 코드: 0 하드 검사 전건 통과 / 1 실패 있음 / 2 내부 오류
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REQUIRED = ["HOT.md", "SHARED_MEMORY.md", "RESTORE.md", "STATE.md",
            "PICKLE_MEMORY.md", "WARM.md", "PROTOCOL.md", "LIFELINE.md"]
# 공개 겹에 있어도 되는 계정(복원 식별자) — gates.json allow 와 같은 값
ALLOW_EMAILS = {"watersun79@gmail.com", "watersun@outlook.kr"}
PRIVACY = (
    (r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}", "전화번호"),
    (r"\b\d{6}[-\s]?\d{7}\b", "주민번호"),
    (r"\b(?:\d{4}[-\s]?){3}\d{4}\b", "카드/계좌번호"),
)
HOT_LIMIT = 2048
MIN_BYTES = {"SHARED_MEMORY.md": 20000, "RESTORE.md": 10000, "STATE.md": 2500,
             "PICKLE_MEMORY.md": 8000, "HOT.md": 500, "WARM.md": 3000,
             "PROTOCOL.md": 8000, "LIFELINE.md": 500}


def find_em(root: Path) -> Path:
    """HOT.md 가 있는 폴더를 찾는다 — external-memory/ 이든 저장소 루트든."""
    for cand in (root / "external-memory", root):
        if (cand / "HOT.md").exists():
            return cand
    raise SystemExit(f"HOT.md 를 찾지 못했다: {root} (저장소 루트 또는 external-memory/ 를 지정)")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tone_line(em: Path) -> str:
    for line in (em / "SHARED_MEMORY.md").read_text(encoding="utf-8").splitlines():
        if line.startswith("USER TONE:"):
            return line.strip()
    return ""


def parse_warm(em: Path) -> list[dict]:
    out = []
    for raw in (em / "WARM.md").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith("version:") or "|" not in line:
            continue
        if not re.match(r"^[A-Z]-\d{4}\|", line):
            continue
        parts = line.split("|")
        out.append({"id": parts[0], "fields": len(parts),
                    "text": parts[3] if len(parts) > 3 else "",
                    "where": parts[4] if len(parts) > 4 else ""})
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args(argv[1:])

    root = Path(args.root).resolve()
    em = find_em(root)
    results: list[dict] = []

    def add(name: str, ok: bool, detail: str, hard: bool = True) -> None:
        results.append({"check": name, "ok": ok, "detail": detail, "hard": hard})

    # 1 필수 파일
    missing = [f for f in REQUIRED if not (em / f).exists()]
    add("필수 파일 8종", not missing,
        f"{len(REQUIRED) - len(missing)}/{len(REQUIRED)} 있음" + (f" · 없음: {', '.join(missing)}" if missing else ""))
    if missing:
        _emit(results, args, em)
        return 1

    # 2 크기 하한(잘린 사본 걸러내기)
    small = [(f, (em / f).stat().st_size) for f, lo in MIN_BYTES.items()
             if (em / f).stat().st_size < lo]
    add("본문 크기 하한", not small,
        "전건 충분" if not small else "작음: " + ", ".join(f"{f}={n}B" for f, n in small))

    # 3 HOT 예산·첫 줄 말투 정본
    hot = (em / "HOT.md").read_text(encoding="utf-8")
    hot_bytes = len((em / "HOT.md").read_bytes())
    add("HOT 2,048B 이하", hot_bytes <= HOT_LIMIT, f"{hot_bytes:,}B / {HOT_LIMIT:,}B")
    tone = tone_line(em)
    first = hot.splitlines()[0].strip() if hot.splitlines() else ""
    add("HOT 첫 줄 = 말투 정본", bool(tone) and first == tone,
        "일치" if first == tone else "불일치 — 말투 복원 실패로 본다")
    add("말투에 자기소개 규칙", "사용자 성함 비서" in tone and "AI" in tone,
        "호칭·자기소개 문장 있음" if "사용자 성함 비서" in tone else "없음")

    # 4 WARM 색인
    warm = parse_warm(em)
    ids = [w["id"] for w in warm]
    add("WARM 항목", len(warm) > 0, f"{len(warm)}개")
    add("WARM ID 중복 없음", len(ids) == len(set(ids)), f"{len(set(ids))}개 고유")
    bad = [w["id"] for w in warm if w["fields"] != 5]
    add("WARM 형식(5필드)", not bad, "정상" if not bad else f"이상: {bad[:5]}")

    # 5 HOT 이 지목한 ID 가 색인에 있는가
    hot_ids = re.findall(r"\b[A-Z]-\d{4}\b", hot)
    hot_ids = [i for i in hot_ids if i.startswith("W-")]
    absent = [i for i in sorted(set(hot_ids)) if i not in set(ids)]
    add("HOT ID ⊂ WARM", not absent,
        f"지목 {len(set(hot_ids))}개" + (f" · 색인에 없음: {absent}" if absent else ""))

    # 5b 색인 원문이 이 묶음 안에서 몇 개나 열리는가 — 정보성(공개 겹에는 notes/ 가 없다)
    def _resolve(where: str) -> bool:
        target = where.split("#")[0].strip().split(" (")[0]
        if not target or target == "-":
            return True
        for base in (em, em.parent):
            if (base / target).exists():
                return True
            if target.startswith("external-memory/") and (em.parent / target).exists():
                return True
        return False

    resolvable = sum(1 for w in parse_warm(em) if _resolve(w.get("where", "")))
    add("색인 원문 해석 가능", True,
        f"{resolvable}/{len(warm)}항목 원문 있음 · 나머지는 한 줄 요지가 전부(비공개 notes/·memory/)",
        hard=False)

    # 6 상태 세 줄·복원 순서가 실제로 있는가
    state = (em / "STATE.md").read_text(encoding="utf-8")
    has_state = all(m in state for m in ("[확정]", "[미검증]"))
    add("STATE 확정·미검증 절", has_state, "있음" if has_state else "없음")
    restore = (em / "RESTORE.md").read_text(encoding="utf-8")
    order = all(k in restore for k in ("SHARED_MEMORY.md", "RESTORE.md"))
    add("RESTORE 복원 순서", order, "있음" if order else "없음")
    add("LIFELINE 붙여넣기 카드", "raw.githubusercontent.com" in (em / "LIFELINE.md").read_text(encoding="utf-8"),
        "주소 있음")

    # 7 공개 겹 개인정보 — 한 번 새면 되돌릴 수 없다
    hits, emails = [], set()
    for f in REQUIRED:
        text = (em / f).read_text(encoding="utf-8", errors="replace")
        for pat, label in PRIVACY:
            if re.search(pat, text):
                hits.append(f"{f}:{label}")
        emails |= set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text))
    new_mail = sorted(e for e in emails if e not in ALLOW_EMAILS)
    if new_mail:
        hits.append("허용 밖 이메일 " + ", ".join(new_mail[:3]))
    add("개인정보 0건(허용 식별자 제외)", not hits, "; ".join(hits[:4]) if hits else
        f"8개 파일 · 허용 식별자 {len(emails)}개")

    # 8 무결성 매니페스트 — 있을 때만, 없는 파일은 '비공개 겹'으로 보고
    man = em / "MANIFEST.json"
    if man.exists():
        saved = json.loads(man.read_text(encoding="utf-8"))
        diffs, absent_private = [], []
        for rel, meta in (saved.get("files") or {}).items():
            p = em / rel
            if not p.exists():
                absent_private.append(rel)
                continue
            if sha256(p) != meta.get("sha256"):
                diffs.append(rel)
        add("매니페스트 해시", not diffs,
            f"{len(saved.get('files') or {}) - len(absent_private) - len(diffs)}개 일치"
            + (f" · 불일치: {diffs}" if diffs else "")
            + (f" · 공개 겹에 없는 비공개 항목: {', '.join(absent_private)}" if absent_private else ""))
        add("매니페스트에 없는 것 = 비공개 겹", True,
            ("비공개: " + ", ".join(absent_private)) if absent_private else "전건 공개", hard=False)
    else:
        add("매니페스트 해시", False, "MANIFEST.json 없음 — 무결성 대조 불가")

    # 9 도구가 같이 복원됐는가(있으면 좋고, 없으면 check.py 를 못 돌린다)
    tool_dirs = [em / "tools", em / "tools" / "long-memory"]
    names = set()
    for d in tool_dirs:
        if d.exists():
            names |= {p.name for p in d.iterdir() if p.suffix in (".py", ".json")}
    have = sorted(n for n in names if n.endswith(".py"))
    add("도구 사본", {"gate.py", "check.py", "gates.json", "verify_restore.py"} <= names,
        f"{len(have)}개 .py" if have else "없음 — check.py·gate.py 를 돌릴 수 없다", hard=False)

    _emit(results, args, em)
    return 0 if all(r["ok"] for r in results if r["hard"]) else 1


def _emit(results: list[dict], args, em: Path) -> None:
    if args.json:
        print(json.dumps({"ok": all(r["ok"] for r in results if r["hard"]),
                          "root": str(em), "results": results}, ensure_ascii=False))
        return
    if not args.summary:
        for r in results:
            mark = "OK  " if r["ok"] else ("FAIL" if r["hard"] else "WARN")
            print(f" {mark} {r['check']:<28} {r['detail']}")
        hard = [r for r in results if r["hard"]]
        passed = sum(1 for r in hard if r["ok"])
        print(f"[verify] {passed}/{len(hard)} 통과" + ("" if passed == len(hard) else " — 실패 있음"))
    if (em / "HOT.md").exists() and (em / "SHARED_MEMORY.md").exists():
        print("\n--- 복원 카드 ---")
        print(tone_line(em)[:200])
        print(f"HOT {len((em / 'HOT.md').read_bytes()):,}B · WARM {len(parse_warm(em))}항목 · 위치 {em}")


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"[verify] 내부 오류: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
