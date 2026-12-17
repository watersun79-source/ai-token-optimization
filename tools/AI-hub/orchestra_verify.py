#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""지휘 세션이 일꾼 브랜치를 직접 확인한다(ORCHESTRA.md 5단계) — 일꾼의 "다 했다"를 그대로 믿지 않는다.

  1. 바뀐 파일이 모두 그 일꾼의 쓰기 허용(--allow, glob)에 드는가 — 아니면 소유권 침범
  2. 완료 조건 명령(--cmd)이 그 브랜치를 펼친 임시 worktree 에서 모두 0 으로 끝나는가

  python3 orchestra_verify.py --repo . --branch claude/orch-x-w1 --allow 'tools/AI-hub/ai_hub_cli.py' \
      --allow 'tools/AI-hub/tests/test_cli_*.py' --cmd 'python3 -m pytest -q tools/AI-hub/tests'
출력: JSON 한 줄 {branch, sha, changed, outside, cmds:[{cmd, rc, secs, tail}], ok}. 통과면 종료 코드 0.
--no-fetch 는 원격 없이 로컬 브랜치를 그대로 본다(시험용).
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CMD_TIMEOUT_S = 900


def _git(repo, *args, check=True) -> str:
    cp = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and cp.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])}: {(cp.stderr or cp.stdout).strip()[:200]}")
    return cp.stdout.strip()


def owned(path: str, allow: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, pat) for pat in allow)


def verify(repo, branch: str, allow: list[str], cmds: list[str], base: str = "main", fetch: bool = True,
           timeout: float = CMD_TIMEOUT_S) -> dict:
    repo = Path(repo).resolve()
    if fetch:
        for ref in (base, branch):
            _git(repo, "fetch", "-q", "origin", f"+refs/heads/{ref}:refs/remotes/origin/{ref}")
        head, root = f"origin/{branch}", f"origin/{base}"
    else:
        head, root = branch, base
    sha = _git(repo, "rev-parse", head)
    changed = [p for p in _git(repo, "diff", "--name-only", f"{root}...{head}").splitlines() if p]
    outside = [p for p in changed if not owned(p, allow)]
    out = {"branch": branch, "sha": sha[:12], "changed": changed, "outside": outside, "cmds": []}
    tmp = Path(tempfile.mkdtemp(prefix="orch-verify-"))
    wt = tmp / "wt"
    try:
        _git(repo, "worktree", "add", "-q", "--detach", str(wt), sha)
        for cmd in cmds:
            t0 = time.time()
            try:
                cp = subprocess.run(cmd, shell=True, executable=shutil.which("bash"), cwd=str(wt), capture_output=True,
                                    text=True, timeout=timeout)  # bash — 완료 조건에 PIPESTATUS 같은 것을 써도 된다
                rc, text = cp.returncode, (cp.stdout or "") + (cp.stderr or "")
            except subprocess.TimeoutExpired:
                rc, text = 124, "timeout"
            out["cmds"].append({"cmd": cmd, "rc": rc, "secs": round(time.time() - t0, 1),
                                "tail": " | ".join(text.strip().splitlines()[-3:])[:300]})
    finally:
        _git(repo, "worktree", "remove", "--force", str(wt), check=False)
        shutil.rmtree(tmp, ignore_errors=True)
    out["ok"] = bool(changed) and not outside and all(c["rc"] == 0 for c in out["cmds"])
    if not changed:
        out["why"] = "no_changes"
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="일꾼 브랜치 독립 검증")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--branch", required=True)
    ap.add_argument("--base", default="main")
    ap.add_argument("--allow", action="append", default=[], help="쓰기 허용 파일 glob(여러 번)")
    ap.add_argument("--cmd", action="append", default=[], help="완료 조건 명령(여러 번, 모두 0 이어야)")
    ap.add_argument("--no-fetch", action="store_true")
    a = ap.parse_args(argv)
    if not a.allow:
        ap.error("--allow 가 하나는 있어야 한다(소유권 없는 일꾼은 없다)")
    res = verify(a.repo, a.branch, a.allow, a.cmd, base=a.base, fetch=not a.no_fetch)
    print(json.dumps(res, ensure_ascii=False))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
