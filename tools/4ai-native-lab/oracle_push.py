"""Event-driven Oracle ingress; no scheduled external polling and no default network client."""
import logging
from threading import Event, Thread

LOG = logging.getLogger(__name__)
MAX_BODY = 1_000_000


class WakePump:
    """One explicitly started consumer, normally one per fenced Oracle owner."""
    def __init__(self, mailbox, native_wakers, capacity):
        self.box, self.wakers, self.capacity = mailbox, native_wakers, capacity
        self.signal, self.stop = Event(), Event()
        self.thread = Thread(target=self._run, name="t17-oracle-push", daemon=True)
        self.signal.set()  # Recover durable work committed before an earlier process stopped.
        self.thread.start()

    def notify(self):
        if not self.stop.is_set():
            self.signal.set()

    def close(self):
        self.stop.set()
        self.signal.set()
        self.thread.join(timeout=2)

    def _run(self):
        while not self.stop.is_set():
            self.signal.wait()
            self.signal.clear()
            while not self.stop.is_set():
                try:
                    # Capacity must be checked afresh for each attempted wake, with no paid overflow.
                    if not self.box.tick(self.wakers, self.capacity(), limit=1):
                        break
                except Exception:
                    LOG.error("T17 dispatch unavailable; await explicit wake or restart")
                    break


class OraclePush:
    """WSGI ingress for a dedicated, signed repository PR event."""
    def __init__(self, bridge, pump, verify_chatgpt_origin):
        self.bridge, self.pump, self.verify = bridge, pump, verify_chatgpt_origin

    def __call__(self, env, start_response):
        def respond(status):
            start_response(status, [("Content-Length", "0"), ("Cache-Control", "no-store")])
            return [b""]

        if env.get("PATH_INFO") != "/github/t17":
            return respond("404 Not Found")
        if env.get("REQUEST_METHOD") != "POST":
            return respond("405 Method Not Allowed")
        try:
            length = int(env.get("CONTENT_LENGTH", ""))
        except (TypeError, ValueError):
            return respond("411 Length Required")
        if length <= 0:
            return respond("400 Bad Request")
        if length > MAX_BODY:
            return respond("413 Payload Too Large")
        raw = env["wsgi.input"].read(length)
        if len(raw) != length:
            return respond("400 Bad Request")
        try:
            accepted = self.bridge.ingest(env.get("HTTP_X_GITHUB_EVENT"),
                env.get("HTTP_X_HUB_SIGNATURE_256"), raw, self.verify)
        except ValueError:
            return respond("409 Conflict")
        if not accepted:
            return respond("204 No Content")
        self.pump.notify()
        return respond("202 Accepted")
