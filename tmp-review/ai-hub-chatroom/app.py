# -*- coding: utf-8 -*-
"""💬 AI 단톡방 — 피클·뮤즈(2 에이전트) + 4 AI 실시간 단톡방 미니앱 백엔드.

하는 일
  · AI-hub Worker(/ai/board · /ai/brief · /ai/says)를 대신 읽어
    '최근 메시지 · 태스크 · 답글 · 합의 노트'를 시간순 단톡방 피드로 만든다.
  · 6명 상태(피클·뮤즈·ChatGPT·Gemini·Claude·Grok)의 가동/일시중단과 사용량%를 만든다.
  · 하단 입력창에서 받은 @호출을 허브 보드에 [즉시] 태스크로 올린다(피클 슬롯 토큰).
    · 뮤즈는 owner=muse + [즉시] 면 바로 깨어난다(2026-12-18 규칙).
    · 3-AI 일시중단(# PAUSED_20261217) 크론/예약은 절대 자동으로 풀지 않는다.
      (보드의 열린 '일시중단' 공지 T83 을 읽어 일시중단 중인 AI 를 판별하고 안내만 한다.)
      Grok 도 3-AI 일시중단 공지가 열려 있는 동안 함께 일시중단으로 표시한다
      (2026-12-19 대표님 "그록도 일시 정지야").

지키는 선
  · 하단 전송 외의 쓰기 없음. GET 은 허브 공개 읽기만.
  · 토큰은 recovery/4ai-tokens.md 의 pickle 슬롯만 읽어 Authorization 헤더에만 쓴다.
  · /api/load 응답에는 매번 바뀌는 시각(now 등)을 넣지 않는다.
"""
import json
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, request

HUB = "https://hub.example.workers.dev"
DATA_DIR = os.environ.get("DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(DATA_DIR, "chatroom.db")
KST = timezone(timedelta(hours=9))
UA = "Mozilla/5.0 (compatible; PickleChatroom/1.0)"

app = Flask(__name__)
app.json.ensure_ascii = False

# 6명 — 피클(메인) · 뮤즈(서브) · ChatGPT · Gemini · Claude · Grok
PEOPLE = [
    {"key": "pickle", "name": "피클", "role": "메인", "color": "#0B7A3E"},
    {"key": "muse", "name": "뮤즈", "role": "서브", "color": "#7436A8"},
    {"key": "chatgpt", "name": "ChatGPT", "role": "AI", "color": "#0B6E78"},
    {"key": "gemini", "name": "Gemini", "role": "AI", "color": "#1A56C4"},
    {"key": "claude", "name": "Claude", "role": "AI", "color": "#A84A12"},
    {"key": "grok", "name": "Grok", "role": "AI", "color": "#4A4F57"},
]
PEOPLE_BY = {p["key"]: p for p in PEOPLE}
NAME_COLOR = {
    "pickle": "#0B7A3E", "muse": "#7436A8", "chatgpt": "#0B6E78", "gemini": "#1A56C4",
    "claude": "#A84A12", "grok": "#4A4F57", "oracle": "#7A4B00", "4ai": "#333333",
    "user": "#0057CC",
}
NAME_KO = {
    "pickle": "피클", "muse": "뮤즈", "chatgpt": "ChatGPT", "gemini": "Gemini",
    "claude": "Claude", "grok": "Grok", "oracle": "오라클", "4ai": "4-AI", "user": "대표님",
}
OWNER_LABEL = {"pickle": "피클", "muse": "뮤즈", "chatgpt": "ChatGPT", "gemini": "Gemini",
               "claude": "Claude", "grok": "Grok", "4ai": "전체", "user": "대표님",
               "oracle": "오라클"}
TARGETS = ("muse", "pickle", "chatgpt", "gemini", "claude", "grok", "all")
MENTION_RE = re.compile(r"^\s*@(전체|뮤즈|피클|ChatGPT|Gemini|Claude|Grok)\b", re.I)
MENTION_MAP = {"전체": "all", "뮤즈": "muse", "피클": "pickle", "chatgpt": "chatgpt",
               "gemini": "gemini", "claude": "claude", "grok": "grok"}
STATE_KO = {"todo": "대기", "doing": "진행 중", "blocked": "막힘", "done": "완료"}
KIND_TAG = {"says": "상태", "task": "지시", "reply": "답글", "consensus": "합의", "chat": ""}

# ── 뮤즈·그록 사용량 채우기 ─────────────────────────────────────────────────
# 뮤즈: 허브 ais.muse.pct 가 비면 보드(done·tasks·notes·상태줄)에서 [뮤즈]가 보고한
#       '사용량 NN%' 중 가장 최근 것을 읽고, 그것도 없으면 마지막 화면 실측을 쓴다.
#       2026-12-19 07:51 KST muse.ai 설정 화면 실측: 무료 요금제 · 31% 사용함 ·
#       "12월 20일 주간 한도 재설정" (notes/muse-usage-2026-12-19/ 스크린샷).
MUSE_USAGE_RE = re.compile(r"사용량\s*[:：]?\s*\*{0,2}\s*(?:약\s*)?(\d{1,3})\s*\*{0,2}\s*%")
MUSE_MEASURED = {"pct": 31, "at": "2026-12-19T07:51:00+09:00", "reset": "12/20 20:10"}
MUSE_MEASURED_TS = datetime.fromisoformat(MUSE_MEASURED["at"]).timestamp()
# 그록: 허브 슬롯 미연동 — 2026-12-19 대표님 "그록도 일시 정지야".
# ChatGPT·Gemini·Claude 와 똑같이 일시중단(pause)으로 통일하고, '한도 미제공'·'무료 · 로그인 유지'
# 같은 따로 노는 보조 문구는 쓰지 않는다. ais.grok 에 사용량이 생기면 위 계산이 우선한다.
GROK_FREE_STATE = "일시중단"
GROK_FREE_TONE = "pause"
GROK_FREE_PCT = "사용량 모름"
GROK_FREE_NOTE = ""


# ── DB (보내기 기록 · 실패 시 캐시) ─────────────────────────────────────────
def conn():
    c = sqlite3.connect(DB, timeout=8)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    with conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY, ts REAL, body TEXT);
        CREATE TABLE IF NOT EXISTS sent(
          id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, target TEXT NOT NULL,
          text TEXT NOT NULL, task_id TEXT, warning TEXT);
        CREATE INDEX IF NOT EXISTS sent_ts ON sent(ts);
        """)


def cache_set(k, obj):
    with conn() as c:
        c.execute("INSERT INTO cache(k,ts,body) VALUES(?,?,?) "
                  "ON CONFLICT(k) DO UPDATE SET ts=excluded.ts, body=excluded.body",
                  (k, time.time(), json.dumps(obj, ensure_ascii=False)))


def cache_get(k):
    with conn() as c:
        r = c.execute("SELECT body FROM cache WHERE k=?", (k,)).fetchone()
    if not r:
        return None
    try:
        return json.loads(r["body"])
    except Exception:
        return None


def sent_rows(limit=40):
    with conn() as c:
        rows = c.execute("SELECT id,ts,target,text,task_id,warning FROM sent "
                         "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in reversed(rows)]


# ── 허브 읽기 ───────────────────────────────────────────────────────────────
def _get(path, timeout=4.5):
    req = urllib.request.Request(HUB + path, headers={"User-Agent": UA,
                                                      "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(500000).decode("utf-8"))


# 1초 폴링 보호: 허브 읽기는 HUB_CACHE_TTL 마다 최대 1회만 새로 하고,
# 먼저 들어온 요청이 허브를 읽는 동안 뒤 요청은 잠금으로 기다렸다가 같은 결과를 쓴다.
HUB_CACHE_TTL = 1.0
_hub_lock = threading.Lock()
_hub_memo = {"ts": 0.0, "res": None}


def load_hub():
    """허브 세 주소를 함께 읽고, 실패하면 마지막 성공 값을 쓴다."""
    res, errs = {}, []
    paths = ("/ai/board", "/ai/brief", "/ai/says")
    with ThreadPoolExecutor(max_workers=3) as ex:
        fs = {p: ex.submit(_get, p) for p in paths}
        for p, f in fs.items():
            try:
                res[p] = f.result()
            except urllib.error.HTTPError as e:
                if e.code == 404:      # /ai/says 는 허브에 없음 → 보드 ais.says 로 대신
                    continue
                errs.append("%s HTTP %s" % (p, e.code))
            except Exception as e:
                errs.append("%s %s" % (p, (type(e).__name__ + ": " + str(e))[:80]))
    board = res.get("/ai/board")
    brief = res.get("/ai/brief")
    says = res.get("/ai/says")
    if board:
        cache_set("board", board)
    if brief:
        cache_set("brief", brief)
    if says:
        cache_set("says", says)
    stale = False
    if not board:
        board = cache_get("board")
        stale = True
    if not brief:
        brief = cache_get("brief")
        stale = True
    if not says:
        says = cache_get("says")
    return board or {}, brief or {}, says or {}, stale, errs


def load_hub_cached():
    now = time.monotonic()
    memo = _hub_memo
    if memo["res"] is not None and now - memo["ts"] < HUB_CACHE_TTL:
        return memo["res"]
    with _hub_lock:
        now = time.monotonic()
        if memo["res"] is not None and now - memo["ts"] < HUB_CACHE_TTL:
            return memo["res"]
        res = load_hub()
        memo["res"] = res
        memo["ts"] = time.monotonic()
        return res


def _pickle_token():
    for p in ("/workspace/recovery/4ai-tokens.md",
              os.path.join(DATA_DIR, "../../recovery/4ai-tokens.md"),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../recovery/4ai-tokens.md")):
        try:
            with open(p, encoding="utf-8") as f:
                m = re.search(r'"pickle"\s*:\s*"([a-f0-9]+)"', f.read())
                if m:
                    return m.group(1)
        except Exception:
            pass
    return ""


def post_board(body):
    """허브 /ai/board 에 [즉시] 태스크를 올린다 — pickle 슬롯 토큰."""
    tok = _pickle_token()
    if not tok:
        return False, "no_token", {}
    try:
        req = urllib.request.Request(
            HUB + "/ai/board",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json",
                     "Accept": "application/json", "User-Agent": UA},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            res = json.loads(r.read(200000).decode("utf-8"))
        ok = bool(res.get("ok"))
        msg = "" if ok else str(res.get("error") or res.get("message") or "hub_rejected")[:120]
        return ok, msg, res
    except urllib.error.HTTPError as e:
        try:
            msg = str(json.loads(e.read().decode("utf-8")).get("error") or e.code)
        except Exception:
            msg = "HTTP %s" % e.code
        return False, msg[:120], {}
    except Exception as e:
        return False, (type(e).__name__ + ": " + str(e))[:120], {}


# ── 뷰 만들기 ───────────────────────────────────────────────────────────────
def parse_at(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(KST)
    except Exception:
        return datetime.now(KST)


def _iso(dt):
    return dt.astimezone(KST).replace(microsecond=0).isoformat()


PAUSE_RE = re.compile(r"일시\s*중단")


def detect_paused(tasks):
    """보드의 열린 '일시중단' 공지(예: T83)에서 일시중단 중인 AI 를 읽는다.

    공지 글(제목에 '일시중단'/'일시 중단' 또는 '[공지]'가 있는 열린 작업)만 본다.
    일반 작업 note 에 스쳐 지나가는 '일시중단' 언급(예: T184 '일시중단 해제 없음')을
    공지로 잘못 읽어 뮤즈·피클까지 일시중단으로 표시하던 오탐을 막는다(2026-12-19).
    """
    paused = set()
    for t in tasks or []:
        if t.get("state") not in ("todo", "doing"):
            continue
        title = t.get("title") or ""
        blob = (title + " " + (t.get("note") or "")).lower()
        if not PAUSE_RE.search(blob):
            continue
        if not (PAUSE_RE.search(title.lower()) or "[공지]" in title):
            continue
        for p in PEOPLE:
            if p["name"].lower() in blob:
                paused.add(p["key"])
    return paused


def detect_paused_all(tasks):
    """detect_paused + Grok 은 3-AI 일시중단 공지가 열려 있는 동안 함께 일시중단(2026-12-19 대표님 "그록도 일시 정지야")."""
    paused = detect_paused(tasks)
    if paused & {"chatgpt", "gemini", "claude"}:
        paused.add("grok")
    return paused


CHATROOM_DETAIL_RE = re.compile(r"^\s*\[미니앱\s*단톡방")


def chatroom_pickle_todos(board):
    """미니앱 단톡방에서 대표님이 @피클 로 보낸 아직 대기(todo) 중인 지시 목록."""
    out = []
    for t in (board.get("tasks") or []):
        if (t.get("owner") or "") != "pickle" or t.get("state") != "todo":
            continue
        if not CHATROOM_DETAIL_RE.match(str(t.get("detail") or "")):
            continue
        out.append(t)
    out.sort(key=lambda t: float(t.get("ago_s") or 0))
    return out


def _muse_board_usage(board):
    """보드 done·tasks·notes·상태줄에서 [뮤즈]가 보고한 '사용량 NN%' 중 가장 최근 것 → (epoch, pct) 또는 None."""
    at_epoch = parse_at(board.get("at")).timestamp()
    cands = []

    def eat(text, epoch, ok):
        if not ok or not text:
            return
        for m in MUSE_USAGE_RE.finditer(str(text)):
            try:
                v = int(m.group(1))
            except Exception:
                continue
            if 0 <= v <= 100:
                cands.append((epoch, v))

    for t in list(board.get("tasks") or []) + list(board.get("done") or []):
        note = str(t.get("note") or "")
        if _note_who(t.get("owner") or "", note) != "muse":
            continue
        try:
            ago = float(t.get("ago_s") or 0)
        except Exception:
            ago = 0
        eat(note, at_epoch - ago, True)

    for n in (board.get("notes") or []):
        if str(n.get("agent") or "").lower() != "muse":
            continue
        try:
            eat(str(n.get("text") or ""), float(n.get("ts")), True)
        except Exception:
            pass

    s = ((board.get("ais") or {}).get("muse") or {}).get("says") or {}
    if s.get("doing"):
        try:
            eat(str(s.get("doing")), at_epoch - float(s.get("ago_s") or 0), True)
        except Exception:
            pass

    if not cands:
        return None
    cands.sort(key=lambda x: x[0])
    return cands[-1]


def build_people(board, paused):
    ais = board.get("ais") or {}
    out = []
    for p in PEOPLE:
        k = p["key"]
        a = ais.get(k) or {}
        qt = a.get("quota_top") or {}
        pct = qt.get("pct")
        if pct is None:
            for q in (a.get("quota") or []):
                m = re.search(r"(\d+)\s*%", str(q))
                if m:
                    pct = int(m.group(1))
                    break
        if isinstance(pct, bool) or not isinstance(pct, (int, float)):
            pct = None
        else:
            pct = int(pct)
        if k in paused:
            state, tone = "일시중단", "pause"
        elif a:
            state, tone = "가동", "on"
        else:
            state, tone = "미연결", "off"
        reset = ""
        ra = qt.get("resets_at")
        if ra:
            m = re.match(r"\d{4}-\d{2}-\d{2}[T ](\d{2}):(\d{2})", str(ra))
            if m:
                reset = "~%s:%s" % (m.group(1), m.group(2))
        pct_text, pct_note = "", ""
        # 뮤즈: 허브 사용량이 비었으면 보드 보고 → 마지막 화면 실측 순서로 채운다.
        if k == "muse" and pct is None:
            got = _muse_board_usage(board)
            if got and got[0] >= MUSE_MEASURED_TS:
                pct, src = int(got[1]), "보드보고"
            else:
                pct, src = int(MUSE_MEASURED["pct"]), "실측"
            if not reset:
                reset = MUSE_MEASURED["reset"]
            pct_note = "%s · 12/20 리셋" % src
        # 그록: 허브 슬롯(ais.grok)이 없어도 ChatGPT·Gemini·Claude 와 같은 일시중단으로 통일.
        # ais.grok.pct 가 생기면 위 계산이 우선한다.
        if k == "grok" and pct is None:
            if k in paused:
                pct_text, pct_note = GROK_FREE_PCT, GROK_FREE_NOTE
            elif a:
                pct_text, pct_note = GROK_FREE_PCT, "허브 연결"
            else:
                state, tone = GROK_FREE_STATE, GROK_FREE_TONE
                pct_text, pct_note = GROK_FREE_PCT, GROK_FREE_NOTE
        says = a.get("says") or {}
        doing = str(says.get("doing") or "")[:120]
        stale = bool(says.get("stale"))
        if k == "pickle":
            # 12-17 T70 같은 묵은 '말' 대신 지금 열린 피클 일(진행 중 우선)을 카드 상태로 보여 준다.
            if stale or not doing:
                mine = [t for t in (board.get("tasks") or [])
                        if (t.get("owner") or "") == "pickle" and t.get("state") in ("doing", "todo")]
                if mine:
                    mine.sort(key=lambda t: float(t.get("ago_s") or 0))
                    t0 = mine[0]
                    doing = ("%s %s" % (t0.get("id") or "", t0.get("title") or "")).strip()[:120]
                    stale = (t0.get("state") == "todo")
            # 대표님이 미니앱 단톡방에서 보낸 @피클 지시가 아직 대기 중이면 카드 넷째 줄에 표시
            chat_todos = chatroom_pickle_todos(board)
            if chat_todos:
                pct_note = "지시 대기 %d건" % len(chat_todos)
        out.append({
            "key": k, "name": p["name"], "role": p["role"], "color": p["color"],
            "state": state, "tone": tone,
            "pct": pct, "pct_text": pct_text, "pct_note": pct_note,
            "reset": reset, "quota": qt.get("id") or "",
            "doing": doing,
            "stale": stale,
        })
    return out


def _note_who(owner, note):
    m = re.match(r"^\s*\[([^\]]{1,20})\]", note or "")
    if m:
        tag = m.group(1).lower()
        for k in ("pickle", "muse", "chatgpt", "gemini", "claude", "grok", "oracle", "4ai"):
            if k in tag or NAME_KO[k].lower() in tag:
                return k
    return owner if owner in NAME_COLOR else "pickle"


def build_feed(board, says_extra, sent):
    ais = board.get("ais") or {}
    at = parse_at(board.get("at"))
    msgs = []

    # 1) 각 AI 의 마지막 상태 한마디(ais.says) — 판(ais)과 /ai/says 를 합친다.
    #    예전엔 says_extra 가 있으면 판의 ais 를 통째로 대신해 뮤즈·피클 '말'이 빠질 수 있었다.
    #    2026-12-19: 뮤즈가 무엇을 하는지(says)가 피드에서 빠지지 않게 판 ais 를 기본으로 깔고
    #    says_extra 의 같은 AI 값을 덮어쓴다(값이 바뀌면 ts=ago_s 기준 최신 자리로 올라간다).
    says_map = {}
    for src in (ais, (says_extra or {}).get("ais") if isinstance(says_extra, dict) else None):
        if not isinstance(src, dict):
            continue
        for k, a in src.items():
            s = (a or {}).get("says") if isinstance(a, dict) else None
            if isinstance(s, dict) and (s.get("doing") or "").strip():
                says_map[k] = s
    for k, s in says_map.items():
        doing = (s.get("doing") or "").strip()
        try:
            ago = float(s.get("ago_s") or 0)
        except Exception:
            ago = 0
        msgs.append({"key": "says:" + k, "who": k, "kind": "says",
                     "ts": _iso(at - timedelta(seconds=ago)), "text": doing,
                     "stale": bool(s.get("stale"))})

    # 2) 태스크(지시)와 답글(note)
    for t in list(board.get("tasks") or []) + list(board.get("done") or []):
        tid = str(t.get("id") or "")
        try:
            ago = float(t.get("ago_s") or 0)
        except Exception:
            ago = 0
        tsk = at - timedelta(seconds=ago)
        by = t.get("by") if t.get("by") in NAME_COLOR else "pickle"
        owner = t.get("owner") or ""
        msgs.append({"key": "task:" + tid, "who": by, "kind": "task", "ts": _iso(tsk),
                     "id": tid, "text": t.get("title") or "", "to": owner,
                     "state": t.get("state") or "",
                     "sub": str(t.get("detail") or "")[:260]})
        note = (t.get("note") or "").strip()
        if note:
            msgs.append({"key": "note:" + tid, "who": _note_who(owner, note), "kind": "reply",
                         "ts": _iso(tsk + timedelta(seconds=1)), "id": tid, "text": note})

    # 3) 합의 노트
    for n in (board.get("notes") or []):
        try:
            ts = datetime.fromtimestamp(float(n.get("ts")), KST)
        except Exception:
            continue
        agent = n.get("agent") if n.get("agent") in NAME_COLOR else "4ai"
        msgs.append({"key": "consensus:%s" % n.get("ts"), "who": agent, "kind": "consensus",
                     "ts": _iso(ts), "text": n.get("text") or ""})

    # 4) 미니앱에서 대표님이 보낸 말
    for r in sent:
        msgs.append({"key": "sent:%d" % r["id"], "who": "user", "kind": "chat", "ts": r["ts"],
                     "text": r["text"], "to": r.get("target") or "", "task_id": r.get("task_id") or ""})

    seen, out = set(), []
    for m in sorted(msgs, key=lambda x: x["ts"]):
        if m["key"] in seen:
            continue
        seen.add(m["key"])
        m["who_name"] = NAME_KO.get(m["who"], m["who"])
        m["who_color"] = NAME_COLOR.get(m["who"], "#333333")
        m["tag"] = KIND_TAG.get(m["kind"], "")
        if m.get("to"):
            m["to_name"] = OWNER_LABEL.get(m["to"], m.get("to") or "")
        if m.get("state"):
            m["state_ko"] = STATE_KO.get(m["state"], m.get("state") or "")
        out.append(m)
    return out[-90:]


def payload():
    board, brief, says_extra, stale, errs = load_hub_cached()
    tasks = board.get("tasks") or []
    paused_set = detect_paused_all(tasks)
    paused = [p["key"] for p in PEOPLE if p["key"] in paused_set]
    people = build_people(board, paused_set)
    feed = build_feed(board, says_extra, sent_rows())
    banner = ""
    if paused:
        names = " · ".join(PEOPLE_BY[k]["name"] for k in paused if k in PEOPLE_BY)
        banner = (f"{names} 일시중단 중 — 보낸 지시는 대기로 남고, "
                  "일시중단 크론은 자동 해제 안 함")
    chat_todos = chatroom_pickle_todos(board)
    if chat_todos:
        ids = " · ".join(str(t.get("id") or "") for t in chat_todos[:3])
        pnote = f"피클에 대표님 지시 {ids} 접수 — 10초 감시가 피클을 깨워 처리"
        banner = (banner + " · " + pnote) if banner else pnote
    hub = {"level": brief.get("level") or board.get("level") or "",
           "doctor": (brief.get("doctor") or board.get("doctor") or {}).get("codes") or [],
           "stale": stale, "errors": errs}
    return {"ok": bool(board), "people": people, "feed": feed, "paused": paused,
            "banner": banner, "hub": hub,
            "pickle_pending": [str(t.get("id") or "") for t in chat_todos]}


# ── 라우트 ──────────────────────────────────────────────────────────────────
@app.get("/api/load")
def api_load():
    init_db()
    return jsonify(payload())


@app.get("/api/feed")
def api_feed():
    init_db()
    return jsonify(payload())


@app.post("/api/send")
def api_send():
    init_db()
    j = request.get_json(silent=True) or {}
    dry = bool(j.get("dry_run"))
    text = str(j.get("text") or "").strip()
    target = str(j.get("target") or "").strip().lower()

    m = MENTION_RE.match(text)
    if m:
        target = MENTION_MAP.get(m.group(1), target)
        rest = text[m.end():].lstrip(" ,:·-").strip()
        if rest:
            text = rest
    if target not in TARGETS:
        return jsonify({"ok": False, "error": "대상이 올바르지 않아(%s)" % target}), 400
    if not text:
        return jsonify({"ok": False, "error": "보낼 내용이 비어 있어."}), 400
    if len(text) > 500:
        text = text[:500]

    owner = "4ai" if target == "all" else target
    to_name = OWNER_LABEL.get(target, target)
    title = ("[즉시] " + text)[:160]
    detail = "[미니앱 단톡방 · 대표님 → %s] %s" % (to_name, text)
    notice = ""
    if target in ("pickle", "all"):
        # 피클은 서버 상시 데몬이 없다 — 10초 감시가 owner=pickle 새 todo 를 보고 피클을 깨운다.
        detail += " · 10초 감시가 피클을 깨워 처리"
        notice = "피클은 10초 감시가 깨우면 바로 답해"
    body = {"action": "add", "agent": "pickle", "kind": "task", "owner": owner,
            "title": title, "detail": detail, "state": "todo"}

    board, brief, says_extra, stale, errs = load_hub()
    paused = detect_paused_all(board.get("tasks") or [])
    warn = ""
    if paused:
        if target == "all":
            hit = [p["key"] for p in PEOPLE if p["key"] in paused]
        else:
            hit = [target] if target in paused else []
        if hit:
            names = " · ".join(PEOPLE_BY[k]["name"] for k in hit if k in PEOPLE_BY)
            warn = ("%s 은(는) 일시중단 중이라 보드에 대기로만 남아. 재연결 전까지 실행되지 않고, "
                    "일시중단 크론은 자동으로 풀지 않아." % names)
    if target == "grok" and "grok" not in paused and not (board.get("ais") or {}).get("grok"):
        warn = "Grok 은 아직 허브에 연결돼 있지 않아. 보드에 대기로만 남아."

    if dry:
        return jsonify({"ok": True, "dry_run": True, "target": target, "owner": owner,
                        "board_payload": body, "warning": warn, "notice": notice})

    # 중복 전송 방지(같은 대상·같은 글이 8초 안)
    for r in reversed(sent_rows(10)):
        try:
            age = (datetime.now(KST) - datetime.fromisoformat(r["ts"])).total_seconds()
        except Exception:
            age = 999
        if age < 8 and r["target"] == target and r["text"] == text:
            return jsonify({"ok": False, "error": "방금 보낸 것과 같은 내용이야."}), 409

    ok, msg, res = post_board(body)
    if not ok:
        return jsonify({"ok": False, "error": "허브 등록 실패: " + (msg or "unknown")}), 502

    task = res.get("task") if isinstance(res.get("task"), dict) else {}
    task_id = str(res.get("id") or task.get("id") or "")
    ts = _iso(datetime.now(KST))
    with conn() as c:
        cur = c.execute("INSERT INTO sent(ts,target,text,task_id,warning) VALUES(?,?,?,?,?)",
                        (ts, target, text, task_id, warn))
        sid = cur.lastrowid
    return jsonify({"ok": True, "id": sid, "task_id": task_id, "target": target,
                    "owner": owner, "warning": warn, "notice": notice})


if __name__ == "__main__":
    app.run(port=8000, debug=False)
