import io
import tempfile
import unittest
from pathlib import Path
from threading import Event, Lock

from native_mailbox import Mailbox
from pair_bridge import PairBridge
from test_pair_bridge import ACTOR, PR, REPO, SECRET, frame, signed
from oracle_push import OraclePush, WakePump


class OraclePushTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.box = Mailbox(Path(tmp.name) / "mail.sqlite")
        self.b = PairBridge(self.box, repo_id=REPO, pr=PR, actor_id=ACTOR, secret=SECRET)
        self.called, self.observed = Event(), Event()
        self.latched = False
        self.calls = []
        self.samples = 0
        self.lock = Lock()

    def capacity(self):
        with self.lock:
            self.samples += 1
            self.observed.set()
        return {"claude"} if self.latched else set()

    def wake(self, msg):
        self.calls.append(msg.id)
        self.called.set()
        return "session_demo"

    def start(self):
        p = WakePump(self.box, {"claude": self.wake}, self.capacity)
        self.addCleanup(p.close)
        return p

    def post(self, app, raw, **changes):
        env = {"PATH_INFO": "/github/t17", "REQUEST_METHOD": "POST",
               "CONTENT_LENGTH": str(len(raw)), "wsgi.input": io.BytesIO(raw),
               "HTTP_X_GITHUB_EVENT": "issue_comment", "HTTP_X_HUB_SIGNATURE_256": signed(raw)}
        env.update(changes)
        state = []
        app(env, lambda s,h: state.append(s))
        return state[0].split()[0]

    def test_new_signed_event_wakes_once_without_polling(self):
        self.latched = True
        p = self.start()
        app = OraclePush(self.b, p, lambda comment_id: comment_id == 101)
        self.assertEqual(self.post(app, frame()), "202")
        self.assertTrue(self.called.wait(1))
        self.assertEqual(self.post(app, frame()), "204")
        self.assertEqual(self.post(app, frame(), HTTP_X_HUB_SIGNATURE_256="bad"), "204")
        self.assertEqual(self.calls, ["gh:23:118:101"])

    def test_quota_recovery_requires_event_and_keeps_pending(self):
        p = self.start()
        app = OraclePush(self.b, p, lambda _: True)
        self.assertEqual(self.post(app, frame()), "202")
        self.assertEqual(self.box.status("gh:23:118:101"), "pending")
        self.assertFalse(self.called.is_set())
        self.latched = True
        p.notify()
        self.assertTrue(self.called.wait(1))

    def test_startup_recovers_accepted_before_restart(self):
        self.latched = True
        raw = frame()
        self.assertTrue(self.b.ingest("issue_comment",signed(raw),raw,lambda _:True))
        self.start()
        self.assertTrue(self.called.wait(1))

    def test_wrong_scope_and_oversize_do_not_wake(self):
        p = self.start()
        app = OraclePush(self.b, p, lambda _: True)
        self.assertEqual(self.post(app, frame(), PATH_INFO="/other"), "404")
        self.assertEqual(self.post(app, frame(), CONTENT_LENGTH="2000000"), "413")
        self.assertEqual(self.post(app, frame(action="edited")), "204")
        self.assertIsNone(self.box.status("gh:23:118:101"))
        self.assertFalse(self.called.is_set())
