#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ChatGPT 데이터 내보내기(zip 또는 conversations*.json)에서 4-AI 관련 *사용자 문장*만 골라낸다.

왜
  ChatGPT Plus 가 2026-12-19 에 끝난다. 그 전에 받은 내보내기에서 사용자 지시 · 결정만 공용 기억으로
  옮긴다. 전체를 읽으면 토큰이 크니, 키워드에 걸린 대화의 사용자 문장만 짧게(대화당 15줄, 줄당 200자) 낸다.

사용(피클 PC · Python 3.10+, 압축은 풀지 않는다)
  python3 -I tools/long-memory/chatgpt_pick.py ~/Downloads/chatgpt-export.zip > picked.txt
  python3 -I tools/long-memory/chatgpt_pick.py conversations.json --jsonl > picked.jsonl

출력
  text(기본): "## 2026-11-30 21:04 KST · 대화 제목" 아래 " - [ts] 문장  #지문" 줄들.
              이미 WARM 에 있는 문장은 "(이미 기억)" 이 붙는다.
  --jsonl   : {"ts": KST ISO, "title", "text", "fp", "in_warm", "pii": [종류…]} 한 줄씩.
  다음 단계: 사람 지시 · 결정인 것만 골라 inbox_append.py --raw "<문장>" --ts "<ts>" --type rule|decision
            --applied chatgpt-export-2026-12 로 넣는다. "(이미 기억)" 줄은 넣지 않는다.

개인정보
  전화 · 주민번호/계좌 · 카드 · 이메일 · @아이디 는 출력 전에 [PII:종류] 로 가린다(원문은 내보내지 않는다).
  가린 문장은 pii 에 종류가 남는다 — 기억에 넣지 않는 것이 원칙이다. 이름 · 주소는 패턴으로 못 잡으니 사람이 본다.
  원본 zip 은 드라이브에만 두고, 뽑은 파일은 일이 끝나면 지운다.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

KST = _dt.timezone(_dt.timedelta(hours=9))
KEYWORDS = (r"4-?AI|피클|pickle|오라클|oracle|허브|hub|규칙|결정|기억|memory|claude|클로드|gemini|제미나이"
            r"|chatgpt|캐글|kaggle|코랩|colab|워커|worker|슬롯|차례|합의|토큰|한도|자동|무료")
PER_CONVERSATION = 15
LINE_MAX = 200
PII = (
    ("phone", re.compile(r"01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}")),
    ("rrc", re.compile(r"\b\d{6}[-\s]?[1-8]\d{6}\b")),
    ("card", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")),
    ("account", re.compile(r"\b\d{3}-\d{3}-\d{6}\b|\b\d{2,3}-\d{2}-\d{5,6}\b")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("handle", re.compile(r"(?<![\w.])@[A-Za-z0-9_]{3,30}")),
    ("secret", re.compile(r"\b(?:github_pat_|gh[opusr]_|sk-|xox[abp]-|AIza)[A-Za-z0-9_\-]{8,}")),
)


def fingerprint(raw: str) -> str:
    """inbox_append.py(common.fingerprint)와 같은 지문 — 이미 기억에 든 문장을 알아본다."""
    return hashlib.sha1(" ".join(raw.split()).encode("utf-8")).hexdigest()[:12]


def scrub(text: str) -> tuple[str, list[str]]:
    kinds = []
    for kind, pat in PII:
        text, n = pat.subn(f"[PII:{kind}]", text)
        if n:
            kinds.append(kind)
    return text, kinds


def load_conversations(path: Path) -> list[dict]:
    """zip(압축을 풀지 않고) · conversations.json · conversations-000.json 같은 나뉜 파일 모두."""
    out: list[dict] = []
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            names = sorted(n for n in zf.namelist()
                           if re.fullmatch(r"(?:.*/)?conversations(?:[-_]\d+)?\.json", n))
            for name in names:
                with zf.open(name) as fh:
                    data = json.load(fh)
                out.extend(data if isinstance(data, list) else [])
        return out
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def user_lines(conv: dict) -> list[tuple[float, str]]:
    said = []
    for node in (conv.get("mapping") or {}).values():
        msg = (node or {}).get("message") or {}
        if (msg.get("author") or {}).get("role") != "user":
            continue
        content = msg.get("content") or {}
        if content.get("content_type") not in (None, "text", "multimodal_text"):
            continue  # 사용자 지침(user_editable_context) 등은 뺀다
        parts = [p for p in content.get("parts") or [] if isinstance(p, str)]
        text = " ".join(" ".join(parts).split())
        if text:
            said.append((float(msg.get("create_time") or 0), text))
    return sorted(said)


def pick(conversations: list[dict], warm_text: str = "", keywords: str = KEYWORDS,
         per_conversation: int = PER_CONVERSATION, line_max: int = LINE_MAX) -> list[dict]:
    key = re.compile(keywords, re.I)
    rows, seen = [], set()
    convs = sorted(conversations, key=lambda c: float(c.get("create_time") or 0))
    for conv in convs:
        title = " ".join(str(conv.get("title") or "").split())
        lines = user_lines(conv)
        hit_title = bool(key.search(title))
        kept = 0
        for t, text in lines:
            if kept >= per_conversation:
                break
            if not (hit_title or key.search(text)):
                continue
            full = fingerprint(text)
            if full in seen:
                continue
            seen.add(full)
            clean, kinds = scrub(text[: line_max * 2])
            clean = clean[:line_max]
            # 지문은 *보여 주는 문장* 으로 — 그 문장을 그대로 inbox_append.py --raw 로 넣으면 WARM 에
            # "#지문" 이 남아, 다시 돌렸을 때 "(이미 기억)" 으로 알아본다.
            fp = fingerprint(clean)
            ts = _dt.datetime.fromtimestamp(t or float(conv.get("create_time") or 0), KST)
            rows.append({"ts": ts.isoformat(timespec="seconds"), "title": scrub(title)[0][:60],
                         "text": clean, "fp": fp, "in_warm": bool(warm_text) and f"#{fp}" in warm_text,
                         "pii": kinds})
            kept += 1
    return rows


def render_text(rows: list[dict]) -> str:
    out, last = [], None
    for r in rows:
        head = (r["title"], r["ts"][:10])
        if head != last:
            out.append(f"## {r['ts'][:16].replace('T', ' ')} KST · {r['title']}")
            last = head
        tags = (" (이미 기억)" if r["in_warm"] else "") + (f" (개인정보:{','.join(r['pii'])})" if r["pii"] else "")
        out.append(f" - [{r['ts']}] {r['text']}  #{r['fp']}{tags}")
    total = len(rows)
    new = sum(1 for r in rows if not r["in_warm"] and not r["pii"])
    out.append(f"\n# {total}줄 · 새 후보 {new}줄 (이미 기억 {sum(r['in_warm'] for r in rows)}, "
               f"개인정보 가림 {sum(bool(r['pii']) for r in rows)})")
    return "\n".join(out) + "\n"


def default_warm() -> Path | None:
    root = Path(__file__).resolve().parents[2]
    for p in (root / "external-memory" / "WARM.md", root / "WARM.md"):
        if p.is_file():
            return p
    return None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("export", help="ChatGPT 내보내기 zip 또는 conversations.json")
    ap.add_argument("--jsonl", action="store_true", help="한 줄에 JSON 하나")
    ap.add_argument("--warm", default="", help="이미 기억에 든 문장을 알아볼 WARM.md(기본: 저장소 것)")
    ap.add_argument("--keywords", default=KEYWORDS, help="대화 · 문장을 고를 정규식(대소문자 무시)")
    ap.add_argument("--per-conversation", type=int, default=PER_CONVERSATION)
    ap.add_argument("--since", default="", help="이 날짜(YYYY-MM-DD, KST) 이후 문장만")
    args = ap.parse_args(argv[1:])
    warm = Path(args.warm) if args.warm else default_warm()
    warm_text = warm.read_text(encoding="utf-8") if warm and warm.is_file() else ""
    rows = pick(load_conversations(Path(args.export).expanduser()), warm_text, args.keywords,
                args.per_conversation)
    if args.since:
        rows = [r for r in rows if r["ts"][:10] >= args.since]
    if args.jsonl:
        sys.stdout.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    else:
        sys.stdout.write(render_text(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
