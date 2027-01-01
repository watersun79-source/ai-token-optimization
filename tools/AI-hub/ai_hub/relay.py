# -*- coding: utf-8 -*-
"""오라클 ↔ Worker(Durable Object BrowserRelay) 중계 — 원격 브라우저 · 캐글 · 공용 기억 메모를 오라클이 처리한다.

구조
  AI 앱(피클 · ChatGPT · Claude · Gemini) ──MCP browse / kaggle / remember──▶ Worker ──▶ Durable Object
       ▲                                                                                  │ WebSocket(오라클이 밖으로 연 연결)
       └──────────────── 글 · 링크만(작게) ◀── relay_worker.py(1·2호기 상주) ◀─────────┘

  · 오라클은 인바운드 포트를 열지 않는다 — relay_worker 가 wss://<허브>/relay/connect 로 붙는다(FOURAI_ORACLE_TOKEN).
  · KV 를 쓰지 않는다(무료 쓰기 1,000/일 보호). 쉬는 동안 DO 는 잠들고(hibernation) ping 은 자동 응답이라 요청으로 세지 않는다.
  · 한 호기는 한 번에 일 하나(마이크로 인스턴스 1GB). 두 호기가 붙어 있으면 DO 가 메모리가 넉넉한 쪽으로 보낸다.
  · 메모(remember)는 받는 즉시 피클 인수인계 큐(handoff, kind=memory)에 넣고 DO 에 받았다고 알린다.
  · GitHub 웹훅 큐(type=gh, 2026-12-23): Worker 가 서명을 확인한 요약을 gh-inbox.jsonl 에 적고 gh_ack 한다.
    이 저장소(ai-token-optimization) main push 면 저장소 사본 동기화(git pull --ff-only) + selfupdate 를 바로 띄운다
    (5분에 한 번까지 · FOURAI_GH_WAKE=0 이면 안 띄움 · FOURAI_GH=0 이면 caps 에서 뺌). 크론(:05·:35 동기화 ·
    :20·:50 selfupdate)은 그대로 — 웹훅이 빠지면 크론이 폴링 백업이다.
  · 판 이벤트 주제 큐(type=evt, topic=board, 2026-12-23 PR-B · fleet-hub docs/DO_WS_EXTENSION.md):
    AI 가 받을 todo 일이 판에 오면 evt-inbox.jsonl 에 적고 evt_ack 한다. owner=pickle 이면 피클 인수인계 큐에 넣는다
    ([즉시]=warn). owner=gemini 면 solo.wake 로 Gemini 단독 일(조사 · 요약 · 교차검증)을 10분 간격 없이 곧 돌게 한다(PR-C).
    owner=chatgpt 도 solo.wake 로 깨운다 — ChatGPT 단독 일은 허브 크론(회차 뒤 chatgpt_tick · gpt-oss 브리지)이 맡으므로
    다음 회차가 10분 간격(GAP_S)을 한 번 건너뛰어 곧 돈다(T17 · 2026-12-26 피클 대리).
    owner=claude 는 h1 claude_fire_watcher 가 evt-inbox.jsonl(claude · [즉시] · todo)을 읽어 BOARD_TASK 로 깨운다(PR-C).
    끄기 FOURAI_EVT=0(caps 에서 뺌). 5분 판 감시는 그대로 — 폴링 백업.

지키미(ensure) — 회차마다(1호기 10분 · 2호기 30분) 부른다
  disabled   FOURAI_RELAY=0
  no_bridge  ~/.4ai-keys.env 에 FOURAI_BRIDGE_URL · FOURAI_ORACLE_TOKEN 이 없다
  dead       잠금(relay-worker.lock)을 아무도 쥐지 않았다 → 띄운다
  hung       박동(relay-worker-state.json last_heartbeat)이 HUNG_S 넘게 없다 → 끝내고 띄운다
  stale      돌고 있는 코드 지문이 설치본과 다르고 설치본이 STALE_GRACE_S 넘게 그대로다 → 끝내고 띄운다
  ok
  Chromium 이 없으면 browser_install.sh 를 하루 한 번까지 분리 실행한다(FOURAI_BROWSER_INSTALL=0 이면 안 한다).
  Chromium 은 있고 Lightpanda 만 없으면 browser_install.sh lightpanda 로 그것만 하루 한 번까지 깐다(FOURAI_LIGHTPANDA=0 이면 안 쓴다).
  Chromium 이 준비되면 문서 → 마크다운(MarkItDown)도 browser_install.sh markitdown 으로 하루 한 번까지 깐다
  (브라우저 venv 안의 별도 venv md/ · FOURAI_MARKITDOWN=0 이면 안 깔고 안 쓴다 · 2026-12-24).
"""
from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adapters.base import load_keys  # noqa: E402

from . import browse as B  # noqa: E402
from . import handoff as HO  # noqa: E402
from . import kaggle_run as K  # noqa: E402
from .wsclient import WebSocket, WSClosed, WSError  # noqa: E402

CODE_FILES = ("relay_worker.py", "browser_render.py", "ai_hub/*.py", "adapters/base.py")
STATE = "relay-worker-state.json"
LOCK = "relay-worker.lock"
LOG = "relay-worker.log"
MARK = "relay-watch.json"
INSTALL_MARK = "browser-install.json"
INSTALL_LOCK = "browser-install.lock"
INSTALL_LOG = "browser-install.log"
LP_INSTALL_MARK = "lightpanda-install.json"
MD_INSTALL_MARK = "markitdown-install.json"
GH_INBOX = "gh-inbox.jsonl"
GH_WAKE = "gh-wake.json"
GH_INBOX_MAX = 256 * 1024   # 넘으면 뒤쪽 절반만 남긴다
GH_WAKE_MIN_S = 300         # 웹훅이 몰려도 selfupdate 는 5분에 한 번까지
GH_SELF_REPO = "watersun79-source/ai-token-optimization"
EVT_INBOX = "evt-inbox.jsonl"
EVT_BOARD_OWNERS = ("claude", "gemini", "chatgpt", "pickle")
GH_FIELDS = ("id", "delivery", "event", "repo", "ref", "after", "before", "commits", "forced", "deleted",
             "default_branch", "action", "number", "merged", "draft", "head", "head_ref", "base_ref", "title", "ts")
_OFF = ("0", "false", "no", "off")
PING_S = 40            # DO 의 자동 응답(ping→pong)은 요청으로 세지 않는다
SILENT_RX_S = 150      # 이만큼 아무것도 못 받으면 연결이 죽은 것으로 보고 다시 붙는다
BEAT_S = 10
HUNG_S = 180
STALE_GRACE_S = 600
RELOAD_EVERY_S = 60
RELOAD_SETTLE_S = 60
COOLDOWN_S = 900
INSTALL_COOLDOWN_S = 24 * 3600
INSTALL_MIN_DISK_MB = 1200
LP_INSTALL_MIN_DISK_MB = 400
MD_INSTALL_MIN_DISK_MB = 900   # 2026-12-24 실측: markitdown[pdf,docx,xlsx,pptx] 0.1.10 venv 319MB
BACKOFF_MIN_S, BACKOFF_MAX_S = 5, 300
BACKOFF_HARD_S = 900   # 401 · 403 · 404 — 토큰이 틀렸거나 Worker 가 아직 중계를 배포하지 않았다
NAP_S = 30             # 긴 쉼도 이 조각마다 심장박동을 남긴다(HUNG_S 보다 한참 짧게)
LOG_CAP = 2000
_OFF = ("0", "false", "no", "off")


def _now_iso(t: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).isoformat(timespec="seconds")


def _ts(iso) -> float | None:
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return t.timestamp()


def _read(path: Path) -> dict:
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def code_fingerprint(here) -> str:
    h = hashlib.sha256()
    here = Path(here)
    for pattern in CODE_FILES:
        for path in sorted(here.glob(pattern)):
            try:
                h.update(str(path.relative_to(here)).encode() + b"\0" + path.read_bytes() + b"\0")
            except OSError:
                continue
    return h.hexdigest()[:16]


def code_settled_for(here, now: float) -> float:
    newest = 0.0
    for pattern in CODE_FILES:
        for path in Path(here).glob(pattern):
            try:
                newest = max(newest, path.stat().st_mtime)
            except OSError:
                continue
    return now - newest if newest else 0.0


def lock_held(path: Path) -> bool:
    if not Path(path).exists():
        return False
    try:
        import fcntl
        with open(path, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except (OSError, ImportError):
        return False


def bridge(keys: dict | None = None) -> tuple[str, str]:
    """(wss 주소, 오라클 토큰). 없으면 ("", "")."""
    keys = load_keys() if keys is None else keys
    url = (keys.get("FOURAI_BRIDGE_URL") or "").rstrip("/")
    token = keys.get("FOURAI_ORACLE_TOKEN", "")
    if not url.startswith("https://") or not token:
        return "", ""
    return "wss://" + url[len("https://"):] + "/relay/connect", token


def _env(environ=None) -> dict:
    return os.environ if environ is None else environ


def caps(environ=None) -> list[str]:
    out = ["fetch", "memory"]
    if str(_env(environ).get("FOURAI_GH", "1")).strip().lower() not in _OFF:
        out.append("gh")   # GitHub 웹훅 큐를 받는다(2026-12-23)
    if str(_env(environ).get("FOURAI_EVT", "1")).strip().lower() not in _OFF:
        out.append("evt:board")   # 판 이벤트 주제 큐(2026-12-23 PR-B)
    if B.browser_python(environ):
        out.append("render")
    if K._creds()["configured"] and K.cli(environ):
        out.append("kaggle")
    return out


def _host(url) -> str:
    try:
        from urllib.parse import urlsplit
        return (urlsplit(str(url)).hostname or "")[:80]
    except ValueError:
        return ""


# ------------------------------------------------------------------ 일 처리

class Relay:
    """메시지 한 통 → 할 일. 보내기(send)는 밖에서 꽂는다 — 시험은 가짜 send 로 돈다."""

    def __init__(self, root, node: str, send, environ=None, clock=time.time, threaded: bool = True, spawn=None):
        self.root, self.node, self.send, self.env, self.clock = Path(root), node, send, environ, clock
        self.threaded = threaded
        self.spawn = spawn or _spawn_detached
        self.busy = False
        self.last_rx = clock()
        self.last_job: dict | None = None
        self.jobs = 0
        self._lock = threading.Lock()

    def hello(self) -> dict:
        return {"type": "hello", "node": self.node, "caps": caps(self.env), "mem_mb": B.mem_available_mb(),
                "code": code_fingerprint(Path(__file__).resolve().parents[1])}

    def handle(self, raw) -> None:
        if raw is None:  # 받기 시한 — 받은 것이 없다(살았다는 표시가 아니다)
            return
        self.last_rx = self.clock()
        if not isinstance(raw, str) or raw in ("pong", "ping"):
            return
        try:
            msg = json.loads(raw)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        kind = msg.get("type")
        if kind == "job":
            self._job(msg)
        elif kind == "memory":
            self._memory(msg.get("notes"))
        elif kind == "gh":
            self._gh(msg.get("items"))
        elif kind == "evt":
            self._evt(msg.get("items"))

    def _job(self, msg: dict) -> None:
        jid = str(msg.get("id") or "")[:64]
        with self._lock:
            if self.busy:
                self.send({"type": "result", "id": jid, "ok": False, "error": "busy", "node": self.node})
                return
            self.busy = True
        if self.threaded:
            threading.Thread(target=self._run_job, args=(jid, msg), daemon=True).start()
        else:
            self._run_job(jid, msg)

    def _run_job(self, jid: str, msg: dict) -> None:
        t0 = self.clock()
        kind, args = str(msg.get("job") or ""), msg.get("args") if isinstance(msg.get("args"), dict) else {}
        try:
            if kind == "browse":
                res = B.run_browse(args, environ=self.env)
            elif kind == "kaggle_run":
                res = K.run(self.root, args, environ=self.env)
            elif kind == "kaggle_status":
                res = K.status(self.root, args, environ=self.env)
            else:
                res = {"ok": False, "error": f"unknown_job:{kind[:20]}"}
        except Exception as exc:  # noqa: BLE001 - 일 하나가 중계를 죽이지 않는다
            res = {"ok": False, "error": f"exception:{type(exc).__name__}"}
        ms = int((self.clock() - t0) * 1000)
        acts = args.get("actions") if kind == "browse" else None
        self.last_job = {"type": kind, "ok": bool(res.get("ok")), "ms": ms, "at": _now_iso(self.clock()),
                         "error": res.get("error"), "via": res.get("via"), "host": _host(args.get("url")),
                         "actions": len(acts) if isinstance(acts, list) else 0}
        self.jobs += 1
        log(self.root, {"event": "job", **self.last_job})
        try:
            self.send({"type": "result", "id": jid, "ok": bool(res.get("ok")), "result": res, "node": self.node,
                       "mem_mb": B.mem_available_mb(), "ms": ms})
        except WSError:
            pass
        finally:
            with self._lock:
                self.busy = False

    def _memory(self, notes) -> None:
        ids = []
        for n in notes if isinstance(notes, list) else []:
            if not isinstance(n, dict) or not n.get("id") or not n.get("text"):
                continue
            nid = str(n["id"])[:40]
            agent = str(n.get("agent") or "?")[:12]
            kind = str(n.get("type") or "note")[:10]
            text = " ".join(str(n["text"]).split())
            HO.push(self.root, "memory", f"memory:{nid}",
                    f"[{agent}·{kind}] {text} (전문: get_shared_memory)", level="warn", node=self.node)
            ids.append(nid)
        if ids:
            log(self.root, {"event": "memory", "n": len(ids)})
            self.send({"type": "memory_ack", "ids": ids, "node": self.node})


    def _gh(self, items) -> None:
        """GitHub 웹훅 요약 → gh-inbox.jsonl · gh_ack. 이 저장소 main push 면 selfupdate 를 바로 깨운다."""
        ids, wake = [], False
        self_repo = str(_env(self.env).get("FOURAI_GH_SELF_REPO") or GH_SELF_REPO)
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("id"):
                continue
            rec = {k: it[k] for k in GH_FIELDS if k in it}
            rec["id"] = str(it["id"])[:40]
            if isinstance(rec.get("title"), str):
                rec["title"] = " ".join(rec["title"].split())[:120]
            rec["rx_at"] = _now_iso(self.clock())
            _append_capped(self.root / GH_INBOX, rec)
            ids.append(rec["id"])
            if (it.get("event") == "push" and it.get("repo") == self_repo and it.get("ref") == "refs/heads/main"
                    and not it.get("deleted")):
                wake = True
        if ids:
            log(self.root, {"event": "gh", "n": len(ids)})
            self.send({"type": "gh_ack", "ids": ids, "node": self.node})
        if wake:
            self._wake_selfupdate()

    def _evt(self, items) -> None:
        """판 이벤트(topic=board) → evt-inbox.jsonl · evt_ack. owner=pickle 은 피클 인수인계 큐로."""
        ids, n_pickle, n_gemini, n_chatgpt = [], 0, 0, 0
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("id") or it.get("topic") != "board":
                continue
            d = it.get("data") if isinstance(it.get("data"), dict) else {}
            owner = d.get("owner") if d.get("owner") in EVT_BOARD_OWNERS else None
            bid = "".join(ch for ch in str(d.get("board_id") or "") if ch.isalnum() or ch == "-")[:12]
            title = " ".join(str(d.get("title") or "").split())[:80]
            rec = {"id": str(it["id"])[:40], "topic": "board", "board_id": bid or None, "owner": owner,
                   "state": str(d.get("state") or "")[:12] or None, "urgent": d.get("urgent") is True,
                   "title": title or None, "rx_at": _now_iso(self.clock())}
            _append_capped(self.root / EVT_INBOX, rec)
            ids.append(rec["id"])
            if owner in ("gemini", "chatgpt") and bid:
                try:
                    from . import solo as SO
                    if SO.wake(self.root, owner, now=self.clock()):
                        if owner == "gemini":
                            n_gemini += 1
                        else:
                            n_chatgpt += 1
                except Exception:  # noqa: BLE001 - 깨우기 실패는 10분 간격이 메운다
                    pass
            if owner == "pickle" and bid:
                HO.push(self.root, "board", f"board:{bid}",
                        f"[판 {bid}{' · 즉시' if rec['urgent'] else ''}] {title or '(제목 없음)'} (get_board 로 확인)",
                        level="warn" if rec["urgent"] else "info", node=self.node)
                n_pickle += 1
        if ids:
            log(self.root, {"event": "evt", "topic": "board", "n": len(ids), "pickle": n_pickle,
                            "gemini_wake": n_gemini, "chatgpt_wake": n_chatgpt})
            self.send({"type": "evt_ack", "ids": ids, "node": self.node})

    def _wake_selfupdate(self) -> None:
        if str(_env(self.env).get("FOURAI_GH_WAKE", "1")).strip().lower() in _OFF:
            log(self.root, {"event": "gh_wake", "ok": False, "skip": "disabled"})
            return
        now = self.clock()
        mark = self.root / GH_WAKE
        try:
            last = float(json.loads(mark.read_text(encoding="utf-8")).get("at") or 0)
        except (OSError, ValueError, AttributeError):
            last = 0.0
        if now - last < GH_WAKE_MIN_S:
            log(self.root, {"event": "gh_wake", "ok": False, "skip": "recent", "age_s": int(now - last)})
            return
        try:
            mark.write_text(json.dumps({"at": now, "iso": _now_iso(now)}), encoding="utf-8")
        except OSError:
            pass
        try:
            self.spawn(wake_command(self.root, self.env))
            log(self.root, {"event": "gh_wake", "ok": True})
        except Exception as e:  # noqa: BLE001 - 깨우기 실패는 크론(폴링 백업)이 메운다
            log(self.root, {"event": "gh_wake", "ok": False, "error": type(e).__name__})


def _append_capped(path: Path, rec: dict) -> None:
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if path.stat().st_size > GH_INBOX_MAX:
            lines = path.read_text(encoding="utf-8").splitlines()
            path.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def gh_repo_dir(root, environ=None) -> Path:
    """selfupdate 원본과 같은 저장소 사본(config.json 의 repo · FOURAI_REPO · 기본 ~/pickle-memory/repo)."""
    repo = ""
    try:
        repo = json.loads((Path(root) / "config.json").read_text(encoding="utf-8")).get("repo") or ""
    except (OSError, ValueError, AttributeError):
        pass
    repo = repo or _env(environ).get("FOURAI_REPO") or "~/pickle-memory/repo"
    return Path(repo).expanduser()


def wake_command(root, environ=None) -> list[str]:
    """저장소 사본을 main 으로 당기고(실패해도 진행) 크론과 같은 selfupdate 를 돌리는 셸 한 줄."""
    root = Path(root)
    cli = Path(__file__).resolve().parents[1] / "ai_hub_cli.py"
    script = (f"cd {shlex.quote(str(gh_repo_dir(root, environ)))} && timeout 60 git pull --ff-only -q >/dev/null 2>&1; "
              f"nice -n 19 timeout 900 {shlex.quote(sys.executable)} {shlex.quote(str(cli))} selfupdate "
              f">> {shlex.quote(str(root / 'selfupdate.log'))} 2>&1")
    return ["/bin/sh", "-c", script]


def _spawn_detached(cmd: list[str]) -> None:
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)


def log(root, event: dict) -> None:
    path = Path(root) / LOG
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": _now_iso(), **event}, ensure_ascii=False) + "\n")
        if path.stat().st_size > LOG_CAP * 300:
            lines = path.read_text(encoding="utf-8").splitlines()[-LOG_CAP:]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


# ------------------------------------------------------------------ 상주 루프

def acquire_lock(root: Path):
    import fcntl
    fh = open(Path(root) / LOCK, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    fh.write(str(os.getpid()))
    fh.flush()
    return fh


def serve(root, here, node: str, keys=None, connect=WebSocket.connect, clock=time.time, sleep=time.sleep,
          max_loops: int | None = None, execv=os.execv) -> int:
    """연결 → 받기 → 일 → 다시 붙기. max_loops 는 시험용(바깥 연결 시도 횟수)."""
    root, here = Path(root), Path(here)
    url, token = bridge(keys)
    if not url:
        log(root, {"event": "no_bridge"})
        return 2
    url = f"{url}?node={node}"
    boot = code_fingerprint(here)
    state = {"pid": os.getpid(), "node": node, "started_at": _now_iso(clock()), "code": boot,
             "last_heartbeat": _now_iso(clock()), "connected": False}
    _write(root / STATE, state)
    backoff = BACKOFF_MIN_S
    loops = 0
    pending_code, pending_since, last_reload_check = None, 0.0, 0.0

    def reload() -> None:
        execv(sys.executable, [sys.executable, "-B", str(here / "relay_worker.py"), "--node", node])

    def nap(total: float) -> bool:
        """쉼을 NAP_S 조각으로 나눠 심장박동을 남긴다 — 지키미가 'hung' 으로 오해해 되살리지 않게.
        쉬는 사이 코드가 바뀌어 가라앉으면 새 코드로 다시 뜬다(True)."""
        left = float(total)
        while left > 0:
            step = min(NAP_S, left)
            sleep(step)
            left -= step
            t = clock()
            state["last_heartbeat"] = _now_iso(t)
            _write(root / STATE, state)
            cur = code_fingerprint(here)
            if cur != boot and code_settled_for(here, t) >= RELOAD_SETTLE_S \
                    and not lock_held(here / ".selfupdate" / "lock"):
                log(root, {"event": "reload", "from": boot, "to": cur})
                reload()
                return True
        return False

    while max_loops is None or loops < max_loops:
        loops += 1
        try:
            ws = connect(url, headers={"Authorization": f"Bearer {token}"}, timeout=20)
        except WSError as exc:
            hard = exc.status in (401, 403, 404)
            wait = BACKOFF_HARD_S if hard else backoff
            backoff = min(BACKOFF_MAX_S, backoff * 2)
            state.update({"connected": False, "last_error": str(exc)[:80], "last_heartbeat": _now_iso(clock())})
            _write(root / STATE, state)
            log(root, {"event": "connect_failed", "error": str(exc)[:80], "wait_s": wait})
            if nap(wait):
                return 0
            continue
        except OSError as exc:
            state.update({"connected": False, "last_error": type(exc).__name__, "last_heartbeat": _now_iso(clock())})
            _write(root / STATE, state)
            log(root, {"event": "connect_failed", "error": type(exc).__name__, "wait_s": backoff})
            if nap(backoff):
                return 0
            backoff = min(BACKOFF_MAX_S, backoff * 2)
            continue
        backoff = BACKOFF_MIN_S
        relay = Relay(root, node, lambda m: ws.send_text(json.dumps(m, ensure_ascii=False)), clock=clock)
        state.update({"connected": True, "connected_at": _now_iso(clock()), "last_error": None,
                      "last_heartbeat": _now_iso(clock())})
        _write(root / STATE, state)
        log(root, {"event": "connected", "node": node})
        last_ping = last_beat = clock()
        try:
            hello = relay.hello()
            ws.send_text(json.dumps(hello))
            sent_caps = hello["caps"]
            while True:
                activity_before = ws.activity_seq
                raw = ws.recv(timeout=5)
                relay.handle(raw)
                # Ping/Pong/Close 등 제어 프레임만 소비된 경우에도 연결 생존 시각을 갱신한다.
                if ws.activity_seq != activity_before:
                    relay.last_rx = clock()
                t = clock()
                if t - last_ping >= PING_S:
                    ws.send_text("ping")
                    last_ping = t
                if t - relay.last_rx > SILENT_RX_S:
                    raise WSClosed("silent")
                if t - last_beat >= BEAT_S:
                    last_beat = t
                    state.update({"last_heartbeat": _now_iso(t), "busy": relay.busy, "jobs": relay.jobs,
                                  "last_job": relay.last_job})
                    _write(root / STATE, state)
                if t - last_reload_check >= RELOAD_EVERY_S and not relay.busy:
                    last_reload_check = t
                    now_caps = caps(relay.env)
                    if now_caps != sent_caps:  # 예: 피클이 캐글 키를 넣었다 — 다시 붙지 않고 hello 로 알린다
                        hello = relay.hello()
                        ws.send_text(json.dumps(hello))
                        sent_caps = hello["caps"]
                        log(root, {"event": "caps", "caps": sent_caps})
                    cur = code_fingerprint(here)
                    if cur == boot:
                        pending_code = None
                    elif cur != pending_code:
                        pending_code, pending_since = cur, t
                    elif t - pending_since >= RELOAD_SETTLE_S and not lock_held(here / ".selfupdate" / "lock"):
                        log(root, {"event": "reload", "from": boot, "to": cur})
                        ws.close(1012, "reload")
                        reload()
                        return 0
        except WSError as exc:
            log(root, {"event": "disconnected", "why": str(exc)[:80]})
            state.update({"connected": False, "last_error": str(exc)[:80], "last_heartbeat": _now_iso(clock())})
            _write(root / STATE, state)
            try:
                ws.close()
            except WSError:
                pass
            if nap(backoff):
                return 0
    return 0


# ------------------------------------------------------------------ 지키미

def enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return str(env.get("FOURAI_RELAY", "1")).strip().lower() not in _OFF


def check(root, code_dir, now: float | None = None, environ=None, keys=None) -> dict:
    t = time.time() if now is None else float(now)
    root, code_dir = Path(root), Path(code_dir)
    if not enabled(environ):
        return {"verdict": "disabled"}
    if not bridge(keys)[0]:
        return {"verdict": "no_bridge"}
    if not lock_held(root / LOCK):
        return {"verdict": "dead"}
    s = _read(root / STATE)
    beat = _ts(s.get("last_heartbeat"))
    if beat is None or t - beat > HUNG_S:
        return {"verdict": "hung"}
    cur = code_fingerprint(code_dir)
    if s.get("code") != cur and code_settled_for(code_dir, t) > STALE_GRACE_S \
            and not lock_held(code_dir / ".selfupdate" / "lock"):
        return {"verdict": "stale", "running": str(s.get("code") or "?")[:16], "installed": cur}
    return {"verdict": "ok", "connected": bool(s.get("connected"))}


def _pid_is_worker(pid: int) -> bool:
    try:
        return b"relay_worker.py" in Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False


def _stop(root: Path, kill=os.kill, sleep=time.sleep) -> str:
    try:
        pid = int((root / LOCK).read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        pid = 0
    if pid <= 1 or pid == os.getpid() or not _pid_is_worker(pid):
        return "not_worker"
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            kill(pid, sig)
        except OSError:
            pass
        for _ in range(10):
            sleep(0.5)
            if not lock_held(root / LOCK):
                return "stopped" if sig == signal.SIGTERM else "killed"
    return "still_held"


def _start(root: Path, code_dir: Path, node: str, spawn=None) -> bool:
    spawn = spawn or subprocess.Popen
    cmd = [sys.executable, "-B", str(code_dir / "relay_worker.py"), "--node", node]
    if shutil.which("nice"):
        cmd = ["nice", "-n", "5"] + cmd
    try:
        with open(root / LOG, "a", encoding="utf-8") as fh:
            spawn(cmd, cwd=str(code_dir), stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                  start_new_session=True, env={**os.environ, "FOURAI_ROOT": str(root), "FOURAI_NODE": node})
        return True
    except OSError:
        return False


def ensure_browser(root, code_dir, now: float | None = None, environ=None, spawn=None,
                   disk_free_mb=None) -> str:
    """Chromium 이 있으면 ready. 없으면 하루 한 번까지 browser_install.sh 를 분리 실행한다."""
    env = os.environ if environ is None else environ
    t = time.time() if now is None else float(now)
    root, code_dir = Path(root), Path(code_dir)
    ready = bool(B.browser_python(env))
    # Chromium 이 이미 있는 호기에는 Lightpanda 만 더 깐다(가볍다 — 받기 한 번 · 77MB). 못 쓰는 호기는 까닭만 남는다.
    lp_only = ready and B.lightpanda_state(env) == "missing"
    if ready and not lp_only:
        return "ready"
    if str(env.get("FOURAI_BROWSER_INSTALL", "1")).strip().lower() in _OFF:
        return "ready" if ready else "missing"
    if lock_held(root / INSTALL_LOCK):
        return "installing"
    mark_name = LP_INSTALL_MARK if lp_only else INSTALL_MARK
    mark = _read(root / mark_name)
    last = mark.get("at")
    if isinstance(last, (int, float)) and 0 <= t - last < INSTALL_COOLDOWN_S:
        return "ready" if lp_only else "cooldown"
    script = code_dir / "browser_install.sh"
    if not script.is_file():
        return "ready" if lp_only else "no_script"
    free = disk_free_mb() if disk_free_mb else shutil.disk_usage(Path.home()).free // (1024 * 1024)
    if free < (LP_INSTALL_MIN_DISK_MB if lp_only else INSTALL_MIN_DISK_MB):
        return f"low_disk:{free}MB"
    _write(root / mark_name, {"at": t, "at_iso": _now_iso(t)})
    cmd = ["flock", "-n", str(root / INSTALL_LOCK), "bash", str(script)] + (["lightpanda"] if lp_only else [])
    if shutil.which("timeout"):
        cmd = ["timeout", "2400"] + cmd
    if shutil.which("nice"):
        cmd = ["nice", "-n", "19"] + cmd
    spawn = spawn or subprocess.Popen
    try:
        with open(root / INSTALL_LOG, "a", encoding="utf-8") as fh:
            spawn(cmd, cwd=str(code_dir), stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                  start_new_session=True)
    except OSError:
        return "spawn_failed"
    return "lightpanda_install_started" if lp_only else "install_started"


def ensure_markitdown(root, code_dir, now: float | None = None, environ=None, spawn=None,
                      disk_free_mb=None) -> str:
    """문서 → 마크다운(MarkItDown) — 없으면 하루 한 번까지 browser_install.sh markitdown 을 분리 실행한다.
    브라우저 venv 가 있어야 한다(같은 python3-venv 로 그 안에 md/ 를 만든다). 설치 잠금은 브라우저 설치와 같이 쓴다."""
    env = os.environ if environ is None else environ
    t = time.time() if now is None else float(now)
    root, code_dir = Path(root), Path(code_dir)
    state = B.markitdown_state(env)
    if state in ("ready", "off"):
        return state
    if str(env.get("FOURAI_BROWSER_INSTALL", "1")).strip().lower() in _OFF:
        return state
    if not (B._venv(env) / "bin" / "python").exists():
        return "no_venv"
    if lock_held(root / INSTALL_LOCK):
        return "installing"
    mark = _read(root / MD_INSTALL_MARK)
    last = mark.get("at")
    if isinstance(last, (int, float)) and 0 <= t - last < INSTALL_COOLDOWN_S:
        return f"cooldown:{state}"
    script = code_dir / "browser_install.sh"
    if not script.is_file():
        return "no_script"
    free = disk_free_mb() if disk_free_mb else shutil.disk_usage(Path.home()).free // (1024 * 1024)
    if free < MD_INSTALL_MIN_DISK_MB:
        return f"low_disk:{free}MB"
    _write(root / MD_INSTALL_MARK, {"at": t, "at_iso": _now_iso(t), "was": state})
    cmd = ["flock", "-n", str(root / INSTALL_LOCK), "bash", str(script), "markitdown"]
    if shutil.which("timeout"):
        cmd = ["timeout", "1800"] + cmd
    if shutil.which("nice"):
        cmd = ["nice", "-n", "19"] + cmd
    spawn = spawn or subprocess.Popen
    try:
        with open(root / INSTALL_LOG, "a", encoding="utf-8") as fh:
            spawn(cmd, cwd=str(code_dir), stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                  start_new_session=True)
    except OSError:
        return "spawn_failed"
    return "install_started"


def ensure(root, code_dir, node: str = "h1", now: float | None = None, environ=None, keys=None, spawn=None,
           kill=os.kill, sleep=time.sleep, browser=True) -> dict:
    """판정하고 필요하면 다시 띄운다. 실패해도 회차를 막지 않는다."""
    env = os.environ if environ is None else environ
    t = time.time() if now is None else float(now)
    root, code_dir = Path(root), Path(code_dir)
    try:
        out: dict = {}
        if browser and enabled(env):
            out["browser"] = ensure_browser(root, code_dir, now=t, environ=env, spawn=spawn)
            if out["browser"] == "ready":
                out["markitdown"] = ensure_markitdown(root, code_dir, now=t, environ=env, spawn=spawn)
        if not (code_dir / "relay_worker.py").is_file():
            return {"action": "not_installed", **out}
        v = check(root, code_dir, now=t, environ=env, keys=keys)
        if v["verdict"] in ("ok", "disabled", "no_bridge"):
            return {"action": "none", **v, **out}
        mark = _read(root / MARK)
        last = mark.get("at")
        if isinstance(last, (int, float)) and 0 <= t - last < COOLDOWN_S:
            return {"action": "cooldown", **v, **out}
        stopped = _stop(root, kill=kill, sleep=sleep) if v["verdict"] in ("hung", "stale") else "dead"
        started = _start(root, code_dir, node, spawn=spawn)
        _write(root / MARK, {"at": t, "at_iso": _now_iso(t), "verdict": v["verdict"], "stopped": stopped,
                             "started": started})
        return {"action": "restarted" if started else "start_failed", **v, "stopped": stopped, **out}
    except Exception as exc:  # noqa: BLE001 - 지키미가 회차를 막지 않는다
        return {"action": "error", "error": type(exc).__name__}


def public(root) -> dict | None:
    """hub.relay — 연결 · 마지막 일 · Chromium · 스스로 시험. 상태 파일이 없으면 None."""
    s = _read(Path(root) / STATE)
    if not s:
        return None
    lj = s.get("last_job") or {}
    return {"node": s.get("node"), "connected": bool(s.get("connected")), "jobs": s.get("jobs") or 0,
            "last_job": {k: lj.get(k) for k in ("type", "ok", "ms", "at", "via")} if lj else None,
            "browser": "ready" if B.browser_python() else (
                "installing" if lock_held(Path(root) / INSTALL_LOCK) else "missing"),
            "lightpanda": B.lightpanda_state(),
            "markitdown": B.markitdown_state(),
            "selftest": selftest_public(root)}


# ------------------------------------------------------------------ 스스로 시험
# "원격 브라우저 · 캐글이 되는가"를 사람 · 피클이 슬롯 토큰을 들고 매번 불러 보지 않아도 공개 상태(hub.relay.selftest)로
# 보이게 한다. 회차(10분)가 부르고, 때가 된 것만 한다: Chromium 6시간 · 캐글 24시간에 한 번.
# 느림 모드(steal)면 Chromium 은 24시간에 한 번으로 늦춘다 — 상태를 게시하는 1호기가 거의 늘 느림 모드라 아예 미루면
# 결과가 영영 안 보인다. 캐글은 계산이 캐글에서 돌므로(여기서는 CLI 한 번) 미루지 않는다.
SELFTEST = "relay-selftest.json"
SELFTEST_URL = "https://example.com/"
SELFTEST_RENDER_EVERY_S = 6 * 3600
SELFTEST_RENDER_SLOW_EVERY_S = 24 * 3600
SELFTEST_KAGGLE_EVERY_S = 24 * 3600
SELFTEST_KAGGLE_WAIT_S = 45 * 60
SELFTEST_CODE = "print(6 * 7)"
_KAGGLE_DONE_BAD = ("error", "cancelacknowledged", "cancelrequested")
RENDER_VIA = ("lightpanda", "chromium")


def selftest_enabled(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return enabled(env) and str(env.get("FOURAI_RELAY_SELFTEST", "1")).strip().lower() not in _OFF


def selftest(root, now: float | None = None, environ=None, slow: bool | None = None,
             browse=None, kaggle_run=None, kaggle_status=None, kaggle_ready=None) -> dict:
    """때가 된 시험만 한 번. 돌려주는 값은 회차 출력용 한 줄 요약."""
    if not selftest_enabled(environ):
        return {"action": "disabled"}
    root = Path(root)
    t = time.time() if now is None else float(now)
    if slow is None:
        try:
            from . import heal as H
            slow = bool(H.flag(root, "slow_mode", t))
        except Exception:  # noqa: BLE001
            slow = False
    st = _read(root / SELFTEST)
    did = {}

    r = st.get("render") or {}
    age = t - (_ts(r.get("at")) or 0)
    lp_new = B.lightpanda_state(environ) == "ready" and not r.get("lp")  # 새로 깔린 Lightpanda 는 곧바로 한 번
    if age >= SELFTEST_RENDER_EVERY_S or lp_new:
        if slow and age < SELFTEST_RENDER_SLOW_EVERY_S and not lp_new:
            did["render"] = "deferred_slow"
        elif not B.browser_python(environ):
            st["render"] = {"at": _now_iso(t), "ok": False, "error": "browser_missing"}
            did["render"] = "browser_missing"
        else:
            t0 = time.monotonic()
            try:
                res = (browse or B.run_browse)({"url": SELFTEST_URL, "mode": "render"}, environ=environ)
            except Exception as exc:  # noqa: BLE001
                res = {"ok": False, "error": type(exc).__name__}
            ok = bool(res.get("ok")) and res.get("via") in RENDER_VIA and "Example Domain" in (
                str(res.get("title") or "") + str(res.get("text") or ""))
            st["render"] = {"at": _now_iso(t), "ok": ok, "ms": int((time.monotonic() - t0) * 1000),
                            **{k: res[k] for k in ("via", "peak_mb") if res.get(k)}}
            if B.lightpanda_state(environ) == "ready":
                st["render"]["lp"] = True
            if res.get("fallback"):
                st["render"]["fallback"] = str(res["fallback"])[:80]
            if not ok:
                st["render"]["error"] = str(res.get("error") or res.get("via") or "unexpected")[:80]
            did["render"] = "ok" if ok else "fail"

    k = st.get("kaggle") or {}
    ready = kaggle_ready if kaggle_ready is not None else (K._creds()["configured"] and bool(K.cli(environ)))
    if k.get("pending"):
        started = _ts(k.get("started")) or t
        res = (kaggle_status or K.status)(root, {"slug": k["pending"]}, environ=environ)
        status = str(res.get("status") or "")
        if res.get("ok") and status == "complete":
            ok = "42" in str(res.get("output_tail") or "")
            st["kaggle"] = {"at": k.get("started"), "ok": ok, "secs": int(t - started)}
            if not ok:
                st["kaggle"]["error"] = "unexpected_output"
            did["kaggle"] = "ok" if ok else "fail"
        elif (res.get("ok") and status in _KAGGLE_DONE_BAD) or t - started > SELFTEST_KAGGLE_WAIT_S:
            st["kaggle"] = {"at": k.get("started"), "ok": False,
                            "error": status if status in _KAGGLE_DONE_BAD else "timeout"}
            did["kaggle"] = "fail"
        else:
            did["kaggle"] = "pending"
    elif t - (_ts(k.get("at")) or 0) >= SELFTEST_KAGGLE_EVERY_S:
        if not ready:
            did["kaggle"] = "not_configured"
        else:
            res = (kaggle_run or K.run)(root, {"code": SELFTEST_CODE, "internet": False}, environ=environ)
            if res.get("ok"):
                st["kaggle"] = {**{x: k.get(x) for x in ("at", "ok", "secs") if x in k},
                                "pending": res.get("slug"), "started": _now_iso(t)}
                did["kaggle"] = "started"
            else:
                st["kaggle"] = {"at": _now_iso(t), "ok": False, "error": str(res.get("error") or "?")[:80]}
                did["kaggle"] = "fail"
    if did and any(v not in ("deferred_slow", "not_configured", "pending") for v in did.values()):
        _write(root / SELFTEST, st)
    return did or {"action": "none"}


def selftest_public(root) -> dict | None:
    """hub.relay.selftest — {render: {at, ok, ms, via, peak_mb}, kaggle: {at, ok, secs}} 짧게. 시험한 적이 없으면 None."""
    st = _read(Path(root) / SELFTEST)
    out = {}
    for name, keys in (("render", ("at", "ok", "ms", "via", "peak_mb", "fallback", "error")),
                       ("kaggle", ("at", "ok", "secs", "error"))):
        v = st.get(name) or {}
        row = {x: v[x] for x in keys if v.get(x) is not None}
        if v.get("pending"):
            row["pending"] = True
        if row:
            out[name] = row
    return out or None
