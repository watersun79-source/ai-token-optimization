#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pickle_wake.py — 피클 앱 사용량이 초기화되는 04:00 KST 직후 피클을 깨운다(이슈 #33 에 글 1건).

왜: 사용자 지시(2026-12-09) — "피클 4시에 사용량 초기화 돼서 깨워나. 왜 사용량을 체크하라고 한 이유야."
피클은 이슈 #33 을 10분마다 감시한다(PICKLE_MEMORY §5 · §6). 그래서 새 몫이 생긴 직후 새 글이 하나 있으면
다음 감시 회차에 깨어나 준비된 일을 한다. 매일 04:05 KST 에 Claude 예약 작업(전용 세션 '피클 깨우기')이 `--gh` 로 부른다.
GitHub Actions 는 쓰지 않는다 — 워크플로 파일은 App 권한으로 올릴 수 없고, 저장소 감사가 워크플로 쓰기 권한을 막는다.

할 일이 있을 때만 쓴다(깨워 놓고 할 일이 없으면 피클 몫만 쓴다):
  · 준비된 한 장 — 첫 줄에 `[피클 04:00]` 이 있는 댓글(Claude · 다른 AI 가 그 전에 쓴다, W-0160). 7일 넘었거나
    그 뒤 피클이 `[피클 04:00] 완료` 답글을 남겼으면 끝난 것으로 본다. `완료 1,2` 처럼 일부만 적으면 나머지를 알린다.
  · 허브 브리핑(Worker /4ai/brief)이 critical 이거나, 피클 인수인계에 위급(critical) 항목이 있을 때.
같은 KST 날짜에 이미 깨웠으면 다시 쓰지 않는다.

  python3 tools/pickle-wake/pickle_wake.py --repo owner/name --issue 33 --gh        # 읽기 · 쓰기 모두 gh CLI(인증은 gh 가)
  python3 tools/pickle-wake/pickle_wake.py --repo owner/name --issue 33 --dry-run   # 판단과 본문만
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
API = "https://api.github.com"
HUB = "https://pickle-fleet-hub.watersun79.workers.dev"
UA = "pickle-wake/1.0 (github-actions)"   # Worker 는 Python-urllib 기본 UA 를 막는다
SHEET_TAG = "[피클 04:00]"
WAKE_TAG = "[피클 깨우기]"
SHEET_MAX_AGE = timedelta(days=7)
LOOKBACK = timedelta(days=8)
STEP_RE = re.compile(r"^#{2,4}\s*(\d+)\.\s*(.+?)\s*$", re.M)


def _first_line(body: str) -> str:
    for line in (body or "").splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line
    return ""


def _when(iso: str) -> datetime:
    return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))


def is_wake(c: dict) -> bool:
    return WAKE_TAG in _first_line(c.get("body", ""))


def is_sheet(c: dict) -> bool:
    """준비된 한 장 — 깨우는 글 · 피클의 완료 답글(첫 줄에 같은 꼬리표가 있다)은 빼고."""
    first = _first_line(c.get("body", ""))
    return SHEET_TAG in first and WAKE_TAG not in first and not first.startswith("피클 AI")


def is_pickle(c: dict) -> bool:
    return _first_line(c.get("body", "")).startswith("피클 AI")


def steps(body: str) -> list[tuple[int, str]]:
    """한 장의 `### 1. 제목` 줄들 — (번호, 제목)."""
    return [(int(n), t) for n, t in STEP_RE.findall(body or "")]


def done_steps(comments: list[dict], sheet: dict) -> tuple[bool, set[int]]:
    """한 장 뒤 피클 답글의 `[피클 04:00] 완료` — (전부 끝났나, 끝난 번호)."""
    after = _when(sheet["created_at"])
    nums: set[int] = set()
    for c in comments:
        if not is_pickle(c) or _when(c["created_at"]) <= after:
            continue
        body = c.get("body", "")
        if SHEET_TAG not in body:
            continue
        m = re.search(r"(?<!미)완료\s*([\d,\s]*)", body)
        if not m:
            continue
        got = {int(x) for x in re.findall(r"\d+", m.group(1))}
        if not got:
            return True, nums
        nums |= got
    return False, nums


def decide(comments: list[dict], brief: dict | None, now: datetime) -> dict:
    """깨울지와 무엇을 알릴지. comments 는 이슈 댓글(오래된 것부터)."""
    today = now.astimezone(KST).date()
    if any(is_wake(c) and _when(c["created_at"]).astimezone(KST).date() == today for c in comments):
        return {"wake": False, "why": "already_woken_today"}
    out: dict = {"wake": False, "reasons": []}
    sheets = [c for c in comments if is_sheet(c)]
    sheet = sheets[-1] if sheets else None
    if sheet and now - _when(sheet.get("updated_at") or sheet["created_at"]) <= SHEET_MAX_AGE:
        all_done, nums = done_steps(comments, sheet)
        todo = [(n, t) for n, t in steps(sheet.get("body", "")) if n not in nums]
        if not all_done and (todo or not steps(sheet.get("body", ""))):
            out["sheet"] = {"url": sheet.get("html_url", ""), "todo": todo,
                            "at": _when(sheet["created_at"]).astimezone(KST).strftime("%m-%d %H:%M")}
            out["reasons"].append("sheet")
    b = brief if isinstance(brief, dict) else {}
    inbox = b.get("pickle_inbox") if isinstance(b.get("pickle_inbox"), dict) else {}
    critical_items = int(((inbox.get("by_level") or {}).get("critical")) or 0)
    if b.get("level") == "critical":
        out["reasons"].append("hub_critical")
    if critical_items:
        out["reasons"].append("inbox_critical")
    out["wake"] = bool(out["reasons"])
    out["why"] = ",".join(out["reasons"]) or "nothing_to_do"
    out["hub"] = {"level": b.get("level"), "why": (b.get("why") or [])[:4],
                  "codes": ((b.get("doctor") or {}).get("codes") or [])[:4],
                  "usage_hot": b["usage_hot"][:4] if isinstance(b.get("usage_hot"), list) else None,
                  "inbox_pending": inbox.get("pending"), "ack_upto": inbox.get("ack_upto"),
                  "inbox_node": inbox.get("node"), "critical_items": critical_items} if b else None
    return out


def render(d: dict, now: datetime) -> str:
    t = now.astimezone(KST)
    todo = (d.get("sheet") or {}).get("todo") or []
    head = f"## {WAKE_TAG} 허브 → 피클 AI · {t:%Y-%m-%d %H:%M} KST · 사용량 초기화(04:00) — "
    head += f"할 일 {len(todo)}개" if todo else "확인할 것 있음"
    lines = [head, "",
             "피클 AI 에게: 오늘 몫이 새로 생겼다. 아래만 하고, 끝나면 답글 첫 줄에 `피클 AI → … · [피클 04:00] 완료`"
             "(일부면 `완료 1,2`). 앞 댓글들은 다시 읽지 않아도 된다."]
    sh = d.get("sheet")
    if sh:
        lines.append(f"- 할 일 한 장({sh['at']} 준비): {sh['url']}")
        for n, title in todo[:8]:
            lines.append(f"  - {n}. {title}")
    h = d.get("hub")
    if h:
        bits = [f"level {h.get('level')}"]
        if h.get("codes"):
            bits.append("의사 " + " · ".join(h["codes"]))
        if h.get("usage_hot") is not None:   # 배포 전 Worker 는 usage_hot 이 없다 — '없음'으로 지어내지 않는다
            bits.append("70%↑ " + (" · ".join(h["usage_hot"]) or "없음"))
        if h.get("inbox_pending"):
            bits.append(f"인수인계 {h['inbox_pending']}건(위급 {h.get('critical_items') or 0}) — 읽고 "
                        f"`ack_pickle_inbox {{node: \"{h.get('inbox_node')}\", seq: {h.get('ack_upto')}}}`")
        lines.append("- 허브: " + " · ".join(bits))
    else:
        lines.append(f"- 허브 브리핑을 못 읽었다 — MCP `get_4ai_brief` 로 직접 본다({HUB}/4ai/brief).")
    lines += ["", "_매일 04:05 KST 예약 작업(`tools/pickle-wake/pickle_wake.py`)이 할 일이 있을 때만 올린다(W-0161)._"]
    return "\n".join(lines) + "\n"


# ── 네트워크(Actions 에서만) ─────────────────────────────────────────────
def _get(url: str, token: str = "", timeout: int = 20):
    headers = {"User-Agent": UA, "Accept": "application/vnd.github+json" if token else "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        link = r.headers.get("Link", "")
        return json.loads(r.read().decode("utf-8")), link


def fetch_comments(repo: str, issue: int, token: str, now: datetime) -> list[dict]:
    since = (now - LOOKBACK).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    url = f"{API}/repos/{repo}/issues/{issue}/comments?per_page=100&since={since}"
    out: list[dict] = []
    for _ in range(10):
        page, link = _get(url, token)
        out += [_slim(c) for c in page]
        m = re.search(r'<([^>]+)>;\s*rel="next"', link or "")
        if not m:
            break
        url = m.group(1)
    out.sort(key=lambda c: c["created_at"])
    return out


def _slim(c: dict) -> dict:
    return {k: c.get(k) for k in ("id", "body", "created_at", "updated_at", "html_url")}


def gh_comments(repo: str, issue: int, now: datetime, run=subprocess.run) -> list[dict]:
    since = (now - LOOKBACK).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    res = run(["gh", "api", f"repos/{repo}/issues/{issue}/comments?per_page=100&since={since}", "--paginate",
               "--jq", ".[] | {id, body, created_at, updated_at, html_url}"],
              capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise ValueError(f"gh_exit_{res.returncode}")
    out = [_slim(json.loads(line)) for line in res.stdout.splitlines() if line.strip()]
    out.sort(key=lambda c: c["created_at"])
    return out


def gh_post(repo: str, issue: int, body: str, run=subprocess.run) -> str:
    res = run(["gh", "api", f"repos/{repo}/issues/{issue}/comments", "-F", "body=@-", "--jq", ".html_url"],
              input=body, capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise ValueError(f"gh_exit_{res.returncode}")
    return res.stdout.strip()


def fetch_brief() -> dict | None:
    try:
        data, _ = _get(f"{HUB}/4ai/brief?daily=0")
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001 - 브리핑 없이도 한 장은 알린다
        return None


def post(repo: str, issue: int, token: str, body: str) -> str:
    req = urllib.request.Request(f"{API}/repos/{repo}/issues/{issue}/comments", method="POST",
                                 data=json.dumps({"body": body}).encode("utf-8"),
                                 headers={"User-Agent": UA, "Accept": "application/vnd.github+json",
                                          "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8")).get("html_url", "")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--issue", type=int, default=33)
    ap.add_argument("--dry-run", action="store_true", help="글을 올리지 않고 판단과 본문만 출력")
    ap.add_argument("--gh", action="store_true", help="읽기 · 쓰기를 gh CLI 로(Claude 세션 · 사람 셸)")
    args = ap.parse_args(argv[1:])
    token = os.environ.get("GH_TOKEN", "")
    now = datetime.now(timezone.utc)
    try:
        comments = gh_comments(args.repo, args.issue, now) if args.gh else fetch_comments(args.repo, args.issue, token, now)
    except (urllib.error.URLError, ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"comments_failed {type(exc).__name__}")
        return 1
    d = decide(comments, fetch_brief(), now)
    print(json.dumps({"wake": d["wake"], "why": d["why"], "comments": len(comments)}, ensure_ascii=False))
    if not d["wake"]:
        return 0
    body = render(d, now)
    if args.dry_run or not (token or args.gh):
        print(body)
        return 0
    try:
        print("posted", gh_post(args.repo, args.issue, body) if args.gh else post(args.repo, args.issue, token, body))
    except urllib.error.HTTPError as exc:
        print(f"post_failed http_{exc.code}")
        return 1
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"post_failed {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
