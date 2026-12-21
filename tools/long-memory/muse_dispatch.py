#!/usr/bin/env python3
"""Dispatch an [즉시] task to Muse and wait for ack/done via SSE (/ai/events) with 1s polling fallback.

2026-12-19: 2초 고정 폴링 → GET /ai/events SSE 스트림 직접 구독으로 업그레이드.
- event: update 중 type=board 이고 id가 대상 태스크인 것만 잡는다.
- doing(또는 [뮤즈] note) = received ack, done = applied 완료. 이벤트가 오는 즉시(0.05초 간격 감시) 반환.
- 스트림이 끊기거나(서버 300초 상한·오류) 열려 있지 않으면 1초 폴링으로 자동 폴백(끊김 사이 빈틈은 즉시 폴링 1회로 메움).
"""
import argparse, json, re, sys, threading, time, urllib.request, urllib.error

HUB = "https://pickle-fleet-hub.watersun79.workers.dev"
SLOT = "pickle-dispatch"
UA = "pickle-main/1.0"

def load_token():
    with open("recovery/4ai-tokens.md", "r", encoding="utf-8") as f:
        m = re.search(r'"pickle"\s*:\s*"([a-f0-9]+)"', f.read())
    if not m:
        raise RuntimeError("pickle token not found")
    return m.group(1)

def get_task(tok, tid):
    req = urllib.request.Request(f"{HUB}/ai/board?id={tid}", headers={
        "Authorization": f"Bearer {tok}",
        "User-Agent": UA,
    })
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.loads(r.read().decode())
    return d.get("task") or {}

def _is_ack(state, note):
    return state in ("doing", "done") or "[뮤즈]" in (note or "")

def wait_task(tok, tid, timeout_s=240, t0=None, ack_only=False):
    t0 = t0 or time.time()
    deadline = t0 + timeout_s
    tid_u = str(tid).upper()
    lock = threading.Lock()
    done_ev = threading.Event()
    st = {"state": None, "note": "", "ack_s": None, "done_s": None,
          "ack_src": None, "done_src": None, "sse_connected": False, "events": []}

    def observe(state, note, source):
        now = round(time.time() - t0, 2)
        with lock:
            if state:
                st["state"] = state
            if note:
                st["note"] = note
            st["events"].append({"t": now, "state": state, "note": (note or "")[:160], "src": source})
            if st["ack_s"] is None and _is_ack(state, note):
                st["ack_s"] = now
                st["ack_src"] = source
                if ack_only:
                    done_ev.set()
            if state == "done" and st["done_s"] is None:
                st["done_s"] = now
                st["done_src"] = source
                done_ev.set()

    def handle_update(d, source):
        if not isinstance(d, dict) or d.get("type") != "board":
            return
        if str(d.get("id") or "").upper() != tid_u:
            return
        observe(d.get("state"), d.get("note") or "", source)

    def sse_loop():
        last_id = None
        while not done_ev.is_set() and time.time() < deadline:
            headers = {"Authorization": f"Bearer {tok}", "Accept": "text/event-stream", "User-Agent": UA}
            if last_id:
                headers["Last-Event-ID"] = str(last_id)
            url = f"{HUB}/ai/events?slot={SLOT}"
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=20) as resp:
                    with lock:
                        st["sse_connected"] = True
                    ev = None
                    for raw in resp:
                        if done_ev.is_set() or time.time() >= deadline:
                            break
                        line = raw.decode("utf-8", "replace").rstrip("\r\n")
                        if line.startswith("event: "):
                            ev = line[7:].strip()
                        elif line.startswith("id: "):
                            last_id = line[4:].strip()
                        elif line.startswith("data: "):
                            if ev == "update":
                                try:
                                    handle_update(json.loads(line[6:]), "sse")
                                except Exception:
                                    pass
                            elif ev == "bye":
                                break
                    with lock:
                        st["sse_connected"] = False
            except Exception:
                with lock:
                    st["sse_connected"] = False
                for _ in range(10):
                    if done_ev.is_set() or time.time() >= deadline:
                        break
                    time.sleep(0.1)

    th = threading.Thread(target=sse_loop, daemon=True)
    th.start()

    # 첫 폴링은 즉시(스트림 열기 전에 이미 바뀐 상태 메움), 그 뒤엔 스트림이 끊겼을 때만 1초 폴링.
    next_poll = 0.0
    while not done_ev.is_set() and time.time() < deadline:
        with lock:
            connected = st["sse_connected"]
        if not connected and time.time() >= next_poll:
            try:
                task = get_task(tok, tid)
                observe(task.get("state") or task.get("status"), task.get("note") or "", "poll")
            except Exception:
                pass
            next_poll = time.time() + 1.0
        done_ev.wait(0.05)

    with lock:
        if st["done_s"] is None and ack_only and st["ack_s"] is not None:
            return {"ok": True, "id": tid, "state": "acked", "ack_s": st["ack_s"], "done_s": None,
                    "ack_src": st["ack_src"], "done_src": None, "note": st["note"], "events": st["events"]}
        if st["done_s"] is not None:
            return {"ok": True, "id": tid, "state": "done", "ack_s": st["ack_s"], "done_s": st["done_s"],
                    "ack_src": st["ack_src"], "done_src": st["done_src"], "note": st["note"],
                    "events": st["events"]}
        return {"ok": False, "id": tid, "state": "timeout", "ack_s": st["ack_s"], "done_s": None,
                "ack_src": st["ack_src"], "done_src": None, "note": st["note"], "events": st["events"]}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", help="Task title")
    ap.add_argument("--note", default="", help="Task note")
    ap.add_argument("--wait-id", help="Wait on existing task id")
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--ack-only", action="store_true", help="ack 받는 즉시 반환(완료는 감시 슬롯이 추적)")
    args = ap.parse_args()
    tok = load_token()
    if args.wait_id:
        print(json.dumps(wait_task(tok, args.wait_id, args.timeout, ack_only=args.ack_only), ensure_ascii=False))
        return
    if not args.title:
        raise SystemExit("--title or --wait-id required")
    t0 = time.time()
    payload = json.dumps({
        "action": "add",
        "title": args.title,
        "owner": "muse",
        "state": "todo",
        "note": args.note,
    }).encode()
    req = urllib.request.Request(f"{HUB}/ai/board", data=payload, method="POST", headers={
        "Authorization": f"Bearer {tok}",
        "Content-Type": "application/json",
        "User-Agent": UA,
    })
    with urllib.request.urlopen(req, timeout=10) as r:
        res = json.loads(r.read().decode())
    tid = res.get("id") or (res.get("task") or {}).get("id")
    post_s = round(time.time() - t0, 2)
    if not tid:
        print(json.dumps({"ok": False, "error": "no_id", "post": res}, ensure_ascii=False))
        return
    out = wait_task(tok, tid, args.timeout, t0, ack_only=args.ack_only)
    out["post_s"] = post_s
    out["duplicate"] = res.get("duplicate", False)
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
