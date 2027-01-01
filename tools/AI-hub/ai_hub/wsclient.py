# -*- coding: utf-8 -*-
"""표준 라이브러리만 쓰는 작은 WebSocket 클라이언트(RFC 6455).

오라클 호기가 Worker 의 Durable Object(BrowserRelay)에 밖을 향해 붙는 데 쓴다 — 인바운드 포트를 열지 않고,
pip 설치 없이 돈다. 지원: wss/ws, 텍스트 · 바이너리 메시지, 조각난 메시지 잇기, ping 에 pong, close.
보내기는 스레드 여럿이 불러도 되게 잠근다(작업 스레드가 결과를, 본 루프가 ping 을 보낸다).
"""
from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
import threading
import urllib.parse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 8 * 1024 * 1024
HANDSHAKE_MAX = 65536
READ_TIMEOUT_S = 30.0


class WSError(Exception):
    """연결 · 핸드셰이크 · 형식 오류. status 는 핸드셰이크 HTTP 상태(있으면)."""

    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


class WSClosed(WSError):
    pass


def _mask(data: bytes, key: bytes) -> bytes:
    if not data:
        return b""
    n = len(data)
    k = (key * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(k, "big")).to_bytes(n, "big")


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()


class WebSocket:
    def __init__(self, sock, buf: bytes = b""):
        self.sock = sock
        self._buf = buf
        self._send_lock = threading.Lock()
        self.closed = False
        # recv()가 제어 프레임만 소비해 None을 반환해도 전송 계층 활동을 상위 루프가 감지한다.
        self.activity_seq = 0

    # ------------------------------------------------------------ 연결
    @classmethod
    def connect(cls, url: str, headers: dict | None = None, timeout: float = 20.0,
                ssl_context: ssl.SSLContext | None = None) -> "WebSocket":
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("ws", "wss") or not u.hostname:
            raise WSError(f"bad url scheme: {u.scheme}")
        port = u.port or (443 if u.scheme == "wss" else 80)
        raw = socket.create_connection((u.hostname, port), timeout=timeout)
        try:
            if u.scheme == "wss":
                ctx = ssl_context or ssl.create_default_context()
                raw = ctx.wrap_socket(raw, server_hostname=u.hostname)
            key = base64.b64encode(os.urandom(16)).decode()
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            host = u.hostname if port in (80, 443) else f"{u.hostname}:{port}"
            lines = [f"GET {path} HTTP/1.1", f"Host: {host}", "Upgrade: websocket", "Connection: Upgrade",
                     f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13",
                     "User-Agent: pickle-4ai-relay/1.0"]
            for k, v in (headers or {}).items():
                if "\r" in f"{k}{v}" or "\n" in f"{k}{v}":
                    raise WSError("bad header")
                lines.append(f"{k}: {v}")
            raw.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = raw.recv(4096)
                if not chunk:
                    raise WSError("handshake: closed")
                data += chunk
                if len(data) > HANDSHAKE_MAX:
                    raise WSError("handshake: too large")
            head, rest = data.split(b"\r\n\r\n", 1)
            status_line, *hdr_lines = head.decode("latin-1").split("\r\n")
            parts = status_line.split(" ", 2)
            status = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
            if status != 101:
                raise WSError(f"handshake: http {status}", status=status)
            hdrs = {}
            for line in hdr_lines:
                k, _, v = line.partition(":")
                hdrs[k.strip().lower()] = v.strip()
            if hdrs.get("sec-websocket-accept") != accept_key(key):
                raise WSError("handshake: bad accept", status=status)
        except BaseException:
            raw.close()
            raise
        raw.settimeout(READ_TIMEOUT_S)
        return cls(raw, rest)

    # ------------------------------------------------------------ 보내기
    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self.closed:
            raise WSClosed("closed")
        n = len(payload)
        head = bytearray([0x80 | opcode])
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += struct.pack("!H", n)
        else:
            head.append(0x80 | 127)
            head += struct.pack("!Q", n)
        key = os.urandom(4)
        frame = bytes(head) + key + _mask(payload, key)
        with self._send_lock:
            try:
                self.sock.sendall(frame)
            except OSError as exc:
                self.closed = True
                raise WSClosed(f"send: {type(exc).__name__}") from exc

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def send_binary(self, data: bytes) -> None:
        self._send_frame(0x2, bytes(data))

    def ping(self, data: bytes = b"") -> None:
        self._send_frame(0x9, data[:125])

    def close(self, code: int = 1000, reason: str = "") -> None:
        if self.closed:
            return
        try:
            self._send_frame(0x8, struct.pack("!H", code) + reason.encode("utf-8")[:120])
        except WSError:
            pass
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass

    # ------------------------------------------------------------ 받기
    def _read(self, n: int) -> bytes:
        while len(self._buf) < n:
            try:
                chunk = self.sock.recv(max(65536, n - len(self._buf)))
            except (socket.timeout, ssl.SSLError, OSError) as exc:
                self.closed = True
                raise WSClosed(f"read: {type(exc).__name__}") from exc
            if not chunk:
                self.closed = True
                raise WSClosed("eof")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _wait_readable(self, timeout: float | None) -> bool:
        """버퍼에 바이트가 있거나 timeout 안에 소켓에서 읽혔으면 True. 아무것도 없으면 False."""
        if self._buf:
            return True
        pending = getattr(self.sock, "pending", None)
        if callable(pending) and pending():
            return True
        self.sock.settimeout(timeout)
        try:
            chunk = self.sock.recv(65536)
        except socket.timeout:
            return False
        except ssl.SSLWantReadError:
            return False
        except OSError as exc:
            self.closed = True
            raise WSClosed(f"read: {type(exc).__name__}") from exc
        finally:
            try:
                self.sock.settimeout(READ_TIMEOUT_S)
            except OSError:
                pass
        if not chunk:
            self.closed = True
            raise WSClosed("eof")
        self._buf += chunk
        return True

    def recv(self, timeout: float | None = None):
        """메시지 하나(str 또는 bytes). timeout 안에 아무것도 안 오거나 제어 프레임만 왔으면 None.

        서버가 닫으면 WSClosed(코드 · 까닭은 메시지에)."""
        if self.closed:
            raise WSClosed("closed")
        if not self._wait_readable(timeout):
            return None
        parts: list[bytes] = []
        op_msg = None
        total = 0
        while True:
            b1, b2 = self._read(2)
            fin, op = b1 & 0x80, b1 & 0x0F
            masked, n = b2 & 0x80, b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            if n > MAX_MESSAGE:
                self.close(1009, "too big")
                raise WSError("message too large")
            key = self._read(4) if masked else b""
            data = self._read(n)
            self.activity_seq += 1  # 데이터/제어 프레임 모두 수신 활동으로 기록
            if key:
                data = _mask(data, key)
            if op == 0x8:
                code = struct.unpack("!H", data[:2])[0] if len(data) >= 2 else 1005
                reason = data[2:].decode("utf-8", "replace")
                try:
                    self._send_frame(0x8, data[:2])
                except WSError:
                    pass
                self.closed = True
                try:
                    self.sock.close()
                except OSError:
                    pass
                raise WSClosed(f"closed {code} {reason}".strip())
            if op == 0x9:
                self._send_frame(0xA, data)
            elif op == 0xA:
                pass
            elif op in (0x1, 0x2):
                op_msg, parts, total = op, [data], len(data)
            elif op == 0x0 and op_msg is not None:
                parts.append(data)
                total += len(data)
                if total > MAX_MESSAGE:
                    self.close(1009, "too big")
                    raise WSError("message too large")
            if op_msg is not None and fin and op in (0x0, 0x1, 0x2):
                payload = b"".join(parts)
                return payload.decode("utf-8", "replace") if op_msg == 0x1 else payload
            if op_msg is None and not self._buf:
                return None  # 제어 프레임만 왔다
