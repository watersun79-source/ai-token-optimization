# -*- coding: utf-8 -*-
"""작은 WebSocket 클라이언트(ai_hub/wsclient.py) — 이 시험 안의 진짜 로컬 WS 서버와 주고받는다(밖으로 나가지 않는다)."""
import base64
import hashlib
import socket
import struct
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401
from ai_hub import wsclient as WS  # noqa: E402


def _recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError
        buf += chunk
    return buf


def _read_frame(conn):
    b1, b2 = _recv_exact(conn, 2)
    op, n = b1 & 0x0F, b2 & 0x7F
    assert b2 & 0x80, "client frames must be masked"
    if n == 126:
        n = struct.unpack("!H", _recv_exact(conn, 2))[0]
    elif n == 127:
        n = struct.unpack("!Q", _recv_exact(conn, 8))[0]
    key = _recv_exact(conn, 4)
    data = bytes(b ^ key[i % 4] for i, b in enumerate(_recv_exact(conn, n)))
    return op, data


def _frame(op, data, fin=True):
    n = len(data)
    head = bytes([(0x80 if fin else 0) | op])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += bytes([126]) + struct.pack("!H", n)
    else:
        head += bytes([127]) + struct.pack("!Q", n)
    return head + data


class Server:
    """한 연결만 받는 WS 서버. mode: echo · status404 · badaccept · fragments · ping_then_close."""

    def __init__(self, mode="echo"):
        self.mode = mode
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.headers = {}
        self.got = []
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        conn, _ = self.sock.accept()
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(4096)
            lines = data.split(b"\r\n\r\n")[0].decode().split("\r\n")
            for line in lines[1:]:
                k, _, v = line.partition(":")
                self.headers[k.strip().lower()] = v.strip()
            if self.mode == "status404":
                conn.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            key = self.headers["sec-websocket-key"]
            acc = base64.b64encode(hashlib.sha1((key + WS.GUID).encode()).digest()).decode()
            if self.mode == "badaccept":
                acc = "nope"
            conn.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
            if self.mode == "fragments":
                conn.sendall(_frame(0x1, b"hel", fin=False) + _frame(0x9, b"pp") + _frame(0x0, "lo 한".encode()))
                op, data = _read_frame(conn)  # 클라이언트의 pong
                self.got.append((op, data))
                return
            if self.mode == "control_ping_only":
                conn.sendall(_frame(0x9, b"alive"))
                self.got.append(_read_frame(conn))
                return
            if self.mode == "ping_then_close":
                conn.sendall(_frame(0x9, b"x"))
                self.got.append(_read_frame(conn))
                conn.sendall(_frame(0x8, struct.pack("!H", 1012) + b"bye"))
                return
            while True:
                op, data = _read_frame(conn)
                self.got.append((op, data))
                if op == 0x8:
                    conn.sendall(_frame(0x8, data[:2]))
                    return
                if op == 0x1 and data == b"ping":
                    conn.sendall(_frame(0x1, b"pong"))
                elif op in (0x1, 0x2):
                    conn.sendall(_frame(op, data))
        except (EOFError, OSError, AssertionError):
            pass
        finally:
            conn.close()
            self.sock.close()

    @property
    def url(self):
        return f"ws://127.0.0.1:{self.port}/relay/connect?node=h1"


class TestWebSocket(unittest.TestCase):
    def test_handshake_headers_and_echo_of_all_length_forms(self):
        srv = Server()
        ws = WS.WebSocket.connect(srv.url, headers={"Authorization": "Bearer t0k"}, timeout=5)
        self.assertEqual(srv.headers.get("authorization"), "Bearer t0k")
        for n in (5, 125, 126, 300, 70000):  # 7비트 · 16비트 · 64비트 길이
            text = "가" * n if n < 1000 else "x" * n
            ws.send_text(text)
            self.assertEqual(ws.recv(timeout=5), text)
        ws.send_binary(b"\x00\x01")
        self.assertEqual(ws.recv(timeout=5), b"\x00\x01")
        ws.send_text("ping")
        self.assertEqual(ws.recv(timeout=5), "pong")
        ws.close()
        srv.thread.join(5)
        self.assertEqual(srv.got[-1][0], 0x8)

    def test_recv_times_out_with_none(self):
        srv = Server()
        ws = WS.WebSocket.connect(srv.url, timeout=5)
        self.assertIsNone(ws.recv(timeout=0.2))
        ws.close()

    def test_fragmented_message_with_interleaved_ping(self):
        srv = Server("fragments")
        ws = WS.WebSocket.connect(srv.url, timeout=5)
        self.assertEqual(ws.recv(timeout=5), "hello 한")
        self.assertEqual(ws.activity_seq, 3)  # text fragment + ping + continuation 모두 수신 활동
        srv.thread.join(5)
        self.assertEqual(srv.got, [(0xA, b"pp")])  # 조각 사이 ping 에 pong

    def test_control_ping_only_counts_as_receive_activity(self):
        srv = Server("control_ping_only")
        ws = WS.WebSocket.connect(srv.url, timeout=5)
        self.assertIsNone(ws.recv(timeout=5))  # 애플리케이션 메시지는 없지만 Ping은 소비됨
        self.assertEqual(ws.activity_seq, 1)
        srv.thread.join(5)
        self.assertEqual(srv.got, [(0xA, b"alive")])

    def test_server_close_raises_closed_with_code(self):
        srv = Server("ping_then_close")
        ws = WS.WebSocket.connect(srv.url, timeout=5)
        with self.assertRaises(WS.WSClosed) as cm:
            for _ in range(5):
                ws.recv(timeout=5)
        self.assertIn("1012", str(cm.exception))
        self.assertEqual(srv.got[0][0], 0xA)

    def test_http_error_keeps_status(self):
        srv = Server("status404")
        with self.assertRaises(WS.WSError) as cm:
            WS.WebSocket.connect(srv.url, timeout=5)
        self.assertEqual(cm.exception.status, 404)

    def test_bad_accept_is_rejected(self):
        srv = Server("badaccept")
        with self.assertRaises(WS.WSError):
            WS.WebSocket.connect(srv.url, timeout=5)

    def test_bad_scheme_and_header_injection(self):
        with self.assertRaises(WS.WSError):
            WS.WebSocket.connect("https://example.invalid/x")
        srv = Server()
        with self.assertRaises(WS.WSError):
            WS.WebSocket.connect(srv.url, headers={"X": "a\r\nInjected: 1"}, timeout=5)

    def test_mask_roundtrip(self):
        key = b"\x01\x02\x03\x04"
        data = "공용 기억".encode() * 3
        self.assertEqual(WS._mask(WS._mask(data, key), key), data)
        self.assertEqual(WS._mask(b"", key), b"")


if __name__ == "__main__":
    unittest.main()
