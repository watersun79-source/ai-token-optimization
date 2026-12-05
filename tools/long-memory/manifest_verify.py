#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""장기 공용 기억 기준본 SHA-256 무결성 매니페스트 생성 및 검증기.

사용:
  python3 external-memory/tools/manifest_verify.py --update   # 현재 기준본 해시 저장
  python3 external-memory/tools/manifest_verify.py            # 매니페스트 대비 무결성 검증
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C

MANIFEST = C.EM / "MANIFEST.json"
TARGETS = [
    "SHARED_MEMORY.md",
    "RESTORE.md",
    "STATE.md",
    "PICKLE_MEMORY.md",
    "ALL_MEMORY.md",
    "WARM.md",
    "COLD/EPISODES.tsv",
]


def sha256_of(path: Path) -> tuple[str, int]:
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest(), len(data)


def _hash_one(rel: str) -> tuple[str, dict | None]:
    p = C.EM / rel
    if not p.exists():
        return rel, None
    digest, size = sha256_of(p)
    return rel, {"sha256": digest, "bytes": size}


def build_manifest() -> dict:
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(TARGETS)) as pool:
        pairs = list(pool.map(_hash_one, TARGETS))
    files = {rel: meta for rel, meta in pairs if meta is not None}
    return {"updated": C.ts_iso(), "count": len(files), "files": files}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", action="store_true", help="현재 기준본 해시 매니페스트 갱신")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv[1:])

    if args.update or not MANIFEST.exists():
        m = build_manifest()
        payload = json.dumps(m, ensure_ascii=False, indent=2) + "\n"
        tmp_path = MANIFEST.with_suffix(".json.tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, MANIFEST)
        if args.json:
            print(json.dumps({"ok": True, "action": "updated", **m}, ensure_ascii=False))
        else:
            print(f"[manifest] 갱신 완료 · {m['count']}개 파일 → {MANIFEST.relative_to(C.ROOT)}")
        return 0

    saved = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = list(saved.get("files", {}).items())

    def _verify_one(item: tuple[str, dict]) -> dict | None:
        rel, meta = item
        p = C.EM / rel
        if not p.exists():
            return {"file": rel, "error": "missing"}
        digest, size = sha256_of(p)
        if digest != meta["sha256"] or size != meta["bytes"]:
            return {"file": rel, "error": "mismatch",
                    "expected": meta["sha256"][:12], "actual": digest[:12]}
        return None

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, len(items))) as pool:
        diffs = [d for d in pool.map(_verify_one, items) if d is not None]
    ok = not diffs
    if args.json:
        print(json.dumps({"ok": ok, "checked": len(saved.get("files", {})), "diffs": diffs},
                         ensure_ascii=False))
    else:
        status = f"OK {len(saved.get('files', {}))}개 일치" if ok else f"DIFF {len(diffs)}건"
        print(f"[manifest] {status}")
        for d in diffs:
            print(f"  - {d['file']}: {d}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
