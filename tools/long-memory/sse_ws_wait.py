#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""🔔 10초 감시 슬롯용 WebSocket 대기 헬퍼 (stdlib 전용 · RFC6455 최소 구현 · 2026-12-25)

목적 — `🔔-ai-보고-10초-감시-02~15` check.sh 의 8초 실시간 문을 Worker SSE(/ai/events?slot=NN)
에서 WebSocket Hibernation 경로(/ai/events/ws?slot=NN)로 옮긴다.
  · WS 연결은 Durable Object 가 잠들어(hibernation) duration 과금이 멈춘다(SSE 스트림은 DO 를 깨워 둔다).
  · 창(8초)이 끝나면 클라이언트가 즉시 Close(1000) 프레임을 보내 서버가 ping(10초) 주기를 기다리지 않고
    소켓을 닫는다 → DO 점유가 창 길이 그대로 끝난다(SSE 는 클라이언트가 끊어도 다음 ping 에야 감지돼 ~10초 더 머묾).

check.sh 의 sse_wait() 와 같은 계약 — 반환 (kind, payload, last_id):
  'event'       : etag 와 뜻이 다른 hello/update 가 왔다 → payload {"type","rev","data"} (즉시 종료)
  'quiet'       : 창 안에 아무것도 없었다 → Close(1000) 보내고 정상 종료
  'unavailable' : WS 문이 없다 · 핸드셰이크 실패 → 호출자가 SSE → 304 폴링으로 자동 폴백
  'reconnect'   : 마감 전에 서버가 bye/close 로 닫았다 → 남은 시간에 다시 연다

서버 프레임은 SSE 한 덩이와 같은 글(`id: …\nevent: …\ndata: …\n\n`)이고, hello 는
`{ok, rev, ts, level, why, alerts, hub}` — compare 규칙은 기존 sse_wait 과 100% 같다.
(last_id 는 되감기 방지를 위해 접속 쿼리로 보내지 않는다 — 기존 SSE 와 동일.)

단독 시험:
  python3 sse_ws_wait.py --slot 02 --etag 'W/"…"' --window 8      # 실제 허브 라이브
  python3 sse_ws_wait.py --selftest                                # 로컬 가짜 WS 서버 단위 시험
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import sys
import time
import threading

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
UA_DEFAULT = "pickle-10s-watch/4.3"   # 4.3: 8초 실시간 문 WS 히버네이션(/ai/events/ws) 우선 · 실패 시 SSE → 304 폴백
HUB_HOST = "pickle-fleet-hub.watersun79.workers.dev"


def rev_of(s):
    return str(s or "").replace("W/", "").strip('"')


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")


def encode_frame(payload: bytes = b"", opcode: int = 0x1, mask_key: bytes | None = None) -> bytes:
    """클라이언트→서버 프레임(RFC6455 · 반드시 마스킹)."""
    if mask_key is None:
        mask_key = os.urandom(4)
    n = len(payload)
    b0 = 0x80 | (opcode & 0x0F)
    if n < 126:
        head = bytes([b0, 0x80 | n])
    elif n < 65536:
        head = bytes([b0, 0x80 | 126]) + struct.pack(">H", n)
    else:
        head = bytes([b0, 0x80 | 127]) + struct.pack(">Q", n)
    if n:
        mk = (mask_key * (n // 4 + 1))[:n]
        payload = (int.from_bytes(payload, "big") ^ int.from_bytes(mk, "big")).to_bytes(n, "big")
    return head + mask_key + payload


def parse_blocks(buf: str):
    """텍스트 버퍼에서 빈 줄로 끝난 SSE 덩이 → ([(event, data, id), ...], 남은 buf)."""
    out = []
    norm = buf.replace("\r\n", "\n")
    while "\n\n" in norm:
        block, norm = norm.split("\n\n", 1)
        ev, data, eid = None, None, None
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            if line.startswith("id:"):
                eid = line[3:].strip()
            elif line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                try:
                    data = json.loads(line[5:].strip())
                except ValueError:
                    data = None
        if ev is not None:
            out.append((ev, data, eid))
    return out, norm


class WSConn:
    """RFC6455 최소 WebSocket 클라이언트 — Worker /ai/events/ws 전용."""

    def __init__(self, host: str, port: int, tls: bool, ua: str = UA_DEFAULT, timeout: float = 4.0):
        self.host = host
        self.port = port
        self.tls = tls
        self.ua = ua
        self.timeout = timeout
        self.sock = None
        self.buf = b""

    def connect(self, path: str, deadline: float):
        to = max(0.5, min(self.timeout, deadline - time.time()))
        raw = socket.create_connection((self.host, self.port), timeout=to)
        try:
            if self.tls:
                raw = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)
            raw.settimeout(to)
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            host_hdr = self.host if self.port in (80, 443) else f"{self.host}:{self.port}"
            req = ("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\nUser-Agent: %s\r\n\r\n"
                   % (path, host_hdr, key, self.ua))
            raw.sendall(req.encode("ascii"))
            data = b""
            t_end = time.time() + to
            while b"\r\n\r\n" not in data:
                if time.time() > t_end:
                    raise TimeoutError("ws handshake timeout")
                raw.settimeout(max(0.2, t_end - time.time()))
                chunk = raw.recv(4096)
                if not chunk:
                    raise ConnectionError("ws handshake closed")
                data += chunk
                if len(data) > 65536:
                    raise ConnectionError("ws handshake too large")
        except Exception:
            try:
                raw.close()
            except Exception:
                pass
            raise
        head, rest = data.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        sp = (lines[0] if lines else "").split()
        code = int(sp[1]) if len(sp) >= 2 and sp[1].isdigit() else 0
        if code != 101:
            try:
                raw.close()
            except Exception:
                pass
            raise ConnectionError(f"ws handshake status={code}")
        hdrs = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()
        if hdrs.get("sec-websocket-accept") != accept_key(key):
            try:
                raw.close()
            except Exception:
                pass
            raise ConnectionError("ws handshake accept mismatch")
        self.sock = raw
        self.buf = rest
        return self

    def send_frame(self, payload: bytes = b"", opcode: int = 0x1):
        if self.sock is None:
            raise ConnectionError("ws not connected")
        self.sock.sendall(encode_frame(payload, opcode))

    def _read_exact(self, n: int, deadline: float) -> bytes:
        while len(self.buf) < n:
            remaining = deadline - time.time()
            if remaining <= 0:
                raise socket.timeout("ws read timeout")
            self.sock.settimeout(max(0.02, min(remaining, 5.0)))
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                raise ConnectionError("ws closed by peer")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv_frame(self, deadline: float):
        h = self._read_exact(2, deadline)
        b0, b1 = h[0], h[1]
        fin = bool(b0 & 0x80)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        ln = b1 & 0x7F
        dl = max(deadline, time.time() + 5.0)   # 프레임이 시작됐으면 끝까지 읽는다
        if ln == 126:
            ln = struct.unpack(">H", self._read_exact(2, dl))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", self._read_exact(8, dl))[0]
        if ln > 4 * 1024 * 1024:
            raise ConnectionError(f"ws frame too large ({ln})")
        mask = self._read_exact(4, dl) if masked else None
        payload = self._read_exact(ln, dl) if ln else b""
        if mask and payload:
            mk = (mask * (ln // 4 + 1))[:ln]
            payload = (int.from_bytes(payload, "big") ^ int.from_bytes(mk, "big")).to_bytes(ln, "big")
        return fin, opcode, payload

    def close(self, code: int | None = 1000):
        """Close 프레임(기본 1000 Normal)을 즉시 보내고 소켓을 닫는다."""
        s, self.sock = self.sock, None
        if s is not None:
            if code is not None:
                try:
                    s.sendall(encode_frame(struct.pack(">H", code), 0x8))
                except Exception:
                    pass
            try:
                s.close()
            except Exception:
                pass


def ws_wait(host: str, path: str, etag: str, last_id, window: float,
            ua: str = UA_DEFAULT, connect_timeout: float = 4.0,
            port: int | None = None, tls: bool = True):
    """WS 로 window 초 동안 hello/update 를 기다린다 — (kind, payload, last_id)."""
    deadline = time.time() + float(window)
    got_id = last_id
    cli = WSConn(host, port or (443 if tls else 80), tls, ua, connect_timeout)
    try:
        try:
            cli.connect(path, deadline)
        except Exception as e:
            return "unavailable", f"ws {type(e).__name__}: {str(e)[:60]}", last_id
        sbuf = ""
        frag = None
        while True:
            if deadline - time.time() <= 0:
                return "quiet", None, got_id
            try:
                fin, op, payload = cli.recv_frame(deadline)
            except socket.timeout:
                return "quiet", None, got_id
            except Exception as e:
                if time.time() >= deadline - 0.05:
                    return "quiet", None, got_id
                return "reconnect", f"ws {type(e).__name__}: {str(e)[:40]}", got_id
            if op == 0x9:                       # protocol ping → pong
                try:
                    cli.send_frame(payload, 0xA)
                except Exception:
                    pass
                continue
            if op == 0xA:                       # pong
                continue
            if op == 0x8:                       # close
                if time.time() < deadline - 0.5:
                    return "reconnect", "ws closed by server", got_id
                return "quiet", None, got_id
            if op == 0x2:                       # binary — 쓰지 않음
                frag = None
                continue
            if op == 0x1:
                frag = payload
            elif op == 0x0 and frag is not None:
                frag += payload
            else:
                continue
            if not fin:
                continue
            text = frag.decode("utf-8", "replace")
            frag = None
            sbuf += text
            blocks, sbuf = parse_blocks(sbuf)
            for ev, data, eid in blocks:
                if eid is not None:
                    try:
                        got_id = int(eid)
                    except ValueError:
                        pass
                rev = rev_of((data or {}).get("rev"))
                if ev == "hello":
                    if not etag or (rev and rev != rev_of(etag)):
                        return "event", {"type": "hello", "rev": rev, "data": data}, got_id
                elif ev == "update":
                    if not rev or not etag or rev != rev_of(etag):
                        return "event", {"type": "update", "rev": rev, "data": data}, got_id
                elif ev == "bye":
                    if time.time() < deadline - 0.5:
                        return "reconnect", "bye", got_id
                    return "quiet", None, got_id
    finally:
        cli.close(1000)


# ── 단위 시험: 로컬 가짜 WS 서버 (실제 소켓 · 핸드셰이크 · 마스킹 · Close 프레임 확인) ──
def _fake_server(script, result):
    """script: list of ('send', text) | ('close', code) | ('wait_close', delay)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    result["port"] = srv.getsockname()[1]

    def run():
        try:
            conn, _ = srv.accept()
            conn.settimeout(10)
            req = b""
            while b"\r\n\r\n" not in req:
                c = conn.recv(4096)
                if not c:
                    return
                req += c
            lines = req.decode("latin-1").split("\r\n")
            key = ""
            for ln in lines:
                if ln.lower().startswith("sec-websocket-key:"):
                    key = ln.split(":", 1)[1].strip()
            result["req_line"] = lines[0]
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          "Sec-WebSocket-Accept: %s\r\n\r\n" % accept_key(key)).encode("ascii"))
            for step in script:
                if step[0] == "send":
                    p = step[1].encode("utf-8")
                    n = len(p)
                    if n < 126:
                        h = bytes([0x81, n])
                    else:
                        h = bytes([0x81, 126]) + struct.pack(">H", n)
                    conn.sendall(h + p)
                elif step[0] == "close":
                    conn.sendall(bytes([0x88, 2]) + struct.pack(">H", step[1]))
                elif step[0] == "ping":
                    p = step[1] if isinstance(step[1], bytes) else str(step[1]).encode()
                    conn.sendall(bytes([0x89, len(p)]) + p)
                elif step[0] == "read":
                    conn.settimeout(step[1])
                    try:
                        result.setdefault("reads", []).append(conn.recv(4096))
                    except Exception as e:
                        result.setdefault("reads", []).append(b"ERR:" + str(type(e).__name__).encode())
                elif step[0] == "wait_close":
                    conn.settimeout(step[1])
                    try:
                        d = conn.recv(4096)
                        result["close_frame"] = d
                    except Exception as e:
                        result["close_frame"] = b"ERR:" + str(type(e).__name__).encode()
                elif step[0] == "sleep":
                    time.sleep(step[1])
            try:
                conn.close()
            except Exception:
                pass
        except Exception as e:
            result["server_err"] = repr(e)
        finally:
            try:
                srv.close()
            except Exception:
                pass

    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th


def selftest() -> int:
    ok = 0
    total = 0

    # 1) hello — etag 와 다르면 즉시 event(hello)
    total += 1
    res = {}
    th = _fake_server([("send", 'event: hello\ndata: {"ok":true,"rev":"abc123"}\n\n'),
                       ("wait_close", 2)], res)
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"old999"', 111, 8,
                                 port=res["port"], tls=False)
    th.join(2)
    cf = res.get("close_frame") or b""
    close_ok = len(cf) >= 8 and (cf[0] & 0x0F) == 0x8 and (cf[1] & 0x80) and struct.unpack(">H", bytes([cf[6] ^ cf[2], cf[7] ^ cf[3]]))[0] == 1000
    if kind == "event" and payload["type"] == "hello" and payload["rev"] == "abc123" and close_ok:
        ok += 1
    else:
        print("FAIL hello:", kind, payload, res)

    # 2) hello 가 etag 와 같고 창 안에 아무것도 없으면 quiet + Close(1000)
    total += 1
    res = {}
    th = _fake_server([("send", 'event: hello\ndata: {"ok":true,"rev":"abc123"}\n\n'), ("wait_close", 3)], res)
    t0 = time.time()
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"abc123"', 111, 1.2,
                                 port=res["port"], tls=False)
    el = time.time() - t0
    th.join(2)
    cf = res.get("close_frame") or b""
    close_ok = len(cf) >= 8 and (cf[0] & 0x0F) == 0x8 and (cf[1] & 0x80) and struct.unpack(">H", bytes([cf[6] ^ cf[2], cf[7] ^ cf[3]]))[0] == 1000
    if kind == "quiet" and 1.0 <= el <= 2.2 and close_ok:
        ok += 1
    else:
        print("FAIL quiet:", kind, round(el, 2), res)

    # 3) hello 같은 rev → update 새 rev → 즉시 event(update), last_id 갱신
    total += 1
    res = {}
    th = _fake_server([
        ("send", 'event: hello\ndata: {"ok":true,"rev":"abc123"}\n\n'),
        ("sleep", 0.2),
        ("send", 'id: 1001\nevent: update\ndata: {"type":"board","rev":"def456","id":"T900","owner":"muse","state":"done","note":"x"}\n\n'),
        ("wait_close", 2)], res)
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"abc123"', 111, 8,
                                 port=res["port"], tls=False)
    th.join(2)
    if kind == "event" and payload["type"] == "update" and payload["rev"] == "def456" and lid == 1001:
        ok += 1
    else:
        print("FAIL update:", kind, payload, lid)

    # 4) hello 같은 rev → update 같은 rev → quiet
    total += 1
    res = {}
    th = _fake_server([
        ("send", 'event: hello\ndata: {"ok":true,"rev":"abc123"}\n\n'),
        ("send", 'id: 1002\nevent: update\ndata: {"type":"usage","rev":"abc123","agent":"claude"}\n\n'),
        ("wait_close", 3)], res)
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"abc123"', 111, 1.0,
                                 port=res["port"], tls=False)
    th.join(2)
    if kind == "quiet" and lid == 1002:
        ok += 1
    else:
        print("FAIL same-rev update:", kind, payload, lid)

    # 5) etag 없음 — hello 만 와도 event
    total += 1
    res = {}
    th = _fake_server([("send", 'event: hello\ndata: {"ok":true,"rev":"abc123"}\n\n'), ("wait_close", 2)], res)
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", "", None, 8,
                                 port=res["port"], tls=False)
    th.join(2)
    if kind == "event" and payload["type"] == "hello" and lid is None:
        ok += 1
    else:
        print("FAIL no-etag:", kind, payload, lid)

    # 6) 연결 거부 → unavailable
    total += 1
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    dead = s.getsockname()[1]
    s.close()
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"abc123"', 7, 2,
                                 port=dead, tls=False)
    if kind == "unavailable":
        ok += 1
    else:
        print("FAIL unavailable:", kind, payload)

    # 7) 서버 close → reconnect
    total += 1
    res = {}
    th = _fake_server([("send", 'event: hello\ndata: {"ok":true,"rev":"abc123"}\n\n'), ("close", 1012)], res)
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"abc123"', 111, 3,
                                 port=res["port"], tls=False)
    th.join(2)
    if kind == "reconnect":
        ok += 1
    else:
        print("FAIL reconnect:", kind, payload)

    # 8) bye 프레임 텍스트 → reconnect (창이 남았으면)
    total += 1
    res = {}
    th = _fake_server([("send", 'event: hello\ndata: {"ok":true,"rev":"abc123"}\n\n'),
                       ("send", 'event: bye\ndata: {"reason":"life","max_s":300}\n\n'), ("wait_close", 2)], res)
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"abc123"', 111, 3,
                                 port=res["port"], tls=False)
    th.join(2)
    if kind == "reconnect":
        ok += 1
    else:
        print("FAIL bye:", kind, payload)

    # 9) 프로토콜 ping(0x9) → 클라이언트 pong(0xA) · 이어서 hello 새 rev → event
    total += 1
    res = {}
    th = _fake_server([("ping", b"hi"), ("read", 1.0),
                       ("send", 'event: hello\ndata: {"ok":true,"rev":"zzz"}\n\n'),
                       ("wait_close", 2)], res)
    kind, payload, lid = ws_wait("127.0.0.1", "/ai/events/ws?slot=02", 'W/"abc123"', 111, 3,
                                 port=res["port"], tls=False)
    th.join(2)
    rd = (res.get("reads") or [b""])[0]
    pong_ok = len(rd) >= 6 and (rd[0] & 0x0F) == 0xA and (rd[1] & 0x80) and rd[2:6] != b""
    if kind == "event" and payload["rev"] == "zzz" and pong_ok:
        ok += 1
    else:
        print("FAIL ping/pong:", kind, payload, rd)

    print(f"selftest {ok}/{total} OK")
    return 0 if ok == total else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        return selftest()
    slot, etag, window = "02", "", 8.0
    host = HUB_HOST
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--slot" and i + 1 < len(argv):
            slot = argv[i + 1]; i += 2
        elif a == "--etag" and i + 1 < len(argv):
            etag = argv[i + 1]; i += 2
        elif a == "--window" and i + 1 < len(argv):
            window = float(argv[i + 1]); i += 2
        elif a == "--host" and i + 1 < len(argv):
            host = argv[i + 1]; i += 2
        else:
            i += 1
    path = "/ai/events/ws?slot=" + str(slot)
    t0 = time.time()
    kind, payload, lid = ws_wait(host, path, etag, None, window)
    el = round(time.time() - t0, 2)
    print(json.dumps({"kind": kind, "elapsed_s": el, "type": (payload or {}).get("type") if isinstance(payload, dict) else payload,
                      "rev": (payload or {}).get("rev") if isinstance(payload, dict) else None,
                      "last_id": lid}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
